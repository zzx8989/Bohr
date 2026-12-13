#!/usr/bin/env python3
"""Multi-source bibliography parser, normalizer, and explainable deduplication engine.

Corresponds to the "收得净" (Clean & Explainable Consolidation) pillar of Writing 04:
- Natively parses BibTeX (.bib), RIS (.ris), EndNote Tagged (.enw/.ciw),
  CNKI exports (%T/%A/%J, Title-题名 blocks, and formatted [1] ...[J]... lines),
  and CSL-JSON / JSON lists using pure Python 3.9+ standard library.
- Consolidates duplicate exports, arXiv/bioRxiv preprints vs formal publications,
  and bilingual CN/EN counterpart entries with explicit merge criteria.
- Enforces anti-false-merge guards: conflicting formal DOIs, Part I vs Part II series,
  and same-first-author same-year distinct works (logged in near_miss_non_merged).
- Flags incomplete metadata and malformed/placeholder DOIs for author review.
"""

from __future__ import annotations

import sys

sys.dont_write_bytecode = True

import argparse
import difflib
import json
import re
import unicodedata
from pathlib import Path
from typing import Any

from citation_common import (
    CJK_RE,
    CN_SURNAME_PINYIN,
    DOI_EXTRACT_RE,
    DOI_VALID_RE,
    SUSPICIOUS_DOI_RE,
    extract_doi_from_text,
    first_author_surname,
    is_formal_doi,
    is_suspicious_doi,
    normalize_doi,
)

ARXIV_RE = re.compile(r"arxiv[:/\s.]*(\d{4}\.\d{4,5}(?:v\d+)?|[a-z\-]+/\d{7})", re.IGNORECASE)

PREPRINT_VENUES = (
    "arxiv",
    "biorxiv",
    "medrxiv",
    "techrxiv",
    "chemrxiv",
    "ssrn",
    "research square",
    "preprints.org",
    "chinaxiv",
)

BIBTEX_MONTHS = {
    "jan": "1",
    "feb": "2",
    "mar": "3",
    "apr": "4",
    "may": "5",
    "jun": "6",
    "jul": "7",
    "aug": "8",
    "sep": "9",
    "oct": "10",
    "nov": "11",
    "dec": "12",
}

LATEX_ACCENT_MAP = {
    '"': "\u0308",
    "'": "\u0301",
    "`": "\u0300",
    "^": "\u0302",
    "~": "\u0303",
    "=": "\u0304",
    ".": "\u0307",
    "u": "\u0306",
    "v": "\u030c",
    "H": "\u030b",
    "c": "\u0327",
}

LATEX_DIRECT_REPL = {
    r"\&": "&",
    r"\%": "%",
    r"\_": "_",
    r"\#": "#",
    r"\$": "$",
    r"\ss": "ß",
    r"\ae": "æ",
    r"\AE": "Æ",
    r"\oe": "œ",
    r"\OE": "Œ",
    r"\aa": "å",
    r"\AA": "Å",
    r"\o": "ø",
    r"\O": "Ø",
    r"\l": "ł",
    r"\L": "Ł",
    "---": "—",
    "--": "-",
    "~": " ",
}

PART_PATTERNS = [
    re.compile(r"\bpart\s+([ivx]+|\d+|[a-d])\b", re.IGNORECASE),
    re.compile(r"\bvol(?:ume)?\.?\s*([ivx]+|\d+)\b", re.IGNORECASE),
    re.compile(r"[（(]\s*([一二三四五六七八九十ⅠⅡⅢⅣⅤ1-9])\s*[)）]"),
    re.compile(r"(上篇|中篇|下篇|第一部分|第二部分|第三部分)"),
]

STOPWORDS_EN = {"a", "an", "the", "of", "for", "and", "in", "on", "to", "with", "toward", "towards", "via", "by"}

def has_cjk(text: str) -> bool:
    return bool(CJK_RE.search(text or ""))


def clean_latex_text(text: str) -> str:
    """Clean LaTeX accents, escape macros, and protective braces."""
    if not text:
        return ""
    s = text.strip()

    # Handle accent macros like {\"u}, {\'e}, {\c{c}}, \"u, \'e
    def _replace_accent(match: re.Match[str]) -> str:
        cmd = match.group(1)
        ch = match.group(2)
        comb = LATEX_ACCENT_MAP.get(cmd)
        if not comb:
            return ch
        return unicodedata.normalize("NFC", ch + comb)

    s = re.sub(r"\{\\([\"'`^~=.uvHc])\{?([A-Za-z])\}?\}", _replace_accent, s)
    s = re.sub(r"\\([\"'`^~=.])\{([A-Za-z])\}", _replace_accent, s)
    s = re.sub(r"\\([\"'`^~=.])([A-Za-z])", _replace_accent, s)
    s = re.sub(r"\\([uvHc])\{([A-Za-z])\}", _replace_accent, s)

    for k, v in LATEX_DIRECT_REPL.items():
        s = s.replace(k, v)

    # Strip remaining formatting commands such as \emph{...}, \textbf{...}, \textrm{...}
    s = re.sub(r"\\(?:emph|textit|textbf|textrm|textsc|mathrm|mathbf)\{([^{}]*)\}", r"\1", s)
    # Remove remaining protective braces while preserving content
    s = s.replace("{", "").replace("}", "")
    s = re.sub(r"\s+", " ", s).strip()
    return s


def extract_arxiv_id(*fields: str) -> str:
    for f in fields:
        if not f:
            continue
        m = ARXIV_RE.search(f)
        if m:
            aid = m.group(1).lower()
            aid = re.sub(r"v\d+$", "", aid)
            return aid
    return ""


def normalize_pages(pages: str) -> str:
    if not pages:
        return ""
    s = clean_latex_text(pages)
    s = re.sub(r"^(?:pp?\.?|pages?)\s*", "", s, flags=re.IGNORECASE)
    s = re.sub(r"\s*[–—−-]+\s*", "-", s)
    return s.strip().rstrip(".,;")


def parse_year(raw: Any) -> str:
    if raw is None:
        return ""
    s = str(raw).strip()
    m = re.search(r"\b(1[6-9]\d{2}|20\d{2})\b", s)
    return m.group(1) if m else s


def parse_single_author(raw_name: str) -> dict[str, Any]:
    name = clean_latex_text(raw_name).strip().strip(",;")
    if not name:
        return {}
    if name.lower() in {"others", "et al", "et al.", "等"}:
        return {"family": "et al.", "given": "", "full": "et al.", "is_cjk": False, "is_etal": True}

    if has_cjk(name):
        compact = re.sub(r"\s+", "", name)
        # Standard 2-4 char Chinese name: first char (or compound surname) as family
        compound_surnames = ("欧阳", "司马", "上官", "诸葛", "皇甫", "东方", "尉迟", "公孙", "慕容", "长孙", "宇文", "司徒", "轩辕", "令狐")
        if len(compact) >= 3 and compact[:2] in compound_surnames:
            fam, giv = compact[:2], compact[2:]
        else:
            fam, giv = compact[:1], compact[1:]
        return {"family": fam, "given": giv, "full": compact, "is_cjk": True, "is_etal": False}

    # Western name formats:
    # 1. "Guo, Jianliang" or "GUO, J."
    if "," in name:
        parts = [p.strip() for p in name.split(",", 1)]
        fam, giv = parts[0], parts[1]
    else:
        tokens = name.split()
        if len(tokens) == 1:
            fam, giv = tokens[0], ""
        # 2. GB/T 7714 formatted style: "GUO J" or "GUO J L" or "VAN DER WAALS J D"
        elif all(re.fullmatch(r"[A-Z]\.?", t) for t in tokens[1:]) and len(tokens[0]) > 1:
            fam = tokens[0]
            giv = " ".join(tokens[1:])
        else:
            # 3. Natural order: "Jianliang Guo" or "Johannes Diderik van der Waals"
            particles = {"van", "von", "de", "del", "della", "di", "da", "le", "la", "du", "der", "den", "ter", "ten"}
            idx = len(tokens) - 1
            while idx > 1 and tokens[idx - 1].lower() in particles:
                idx -= 1
            fam = " ".join(tokens[idx:])
            giv = " ".join(tokens[:idx])

    fam_clean = fam.title() if fam.isupper() and len(fam) > 2 else fam
    full = f"{giv} {fam_clean}".strip() if giv else fam_clean
    return {
        "family": fam_clean.strip(),
        "given": giv.strip(),
        "full": full,
        "is_cjk": False,
        "is_etal": False,
    }


def split_bibtex_authors(author_field: str) -> list[dict[str, Any]]:
    if not author_field:
        return []
    # Split on top-level ' and '
    parts: list[str] = []
    buf: list[str] = []
    depth = 0
    i = 0
    n = len(author_field)
    while i < n:
        ch = author_field[i]
        if ch == "{":
            depth += 1
            buf.append(ch)
            i += 1
        elif ch == "}":
            depth = max(0, depth - 1)
            buf.append(ch)
            i += 1
        elif depth == 0 and author_field[i : i + 5].lower() == " and ":
            parts.append("".join(buf).strip())
            buf = []
            i += 5
        else:
            buf.append(ch)
            i += 1
    if buf:
        parts.append("".join(buf).strip())

    # If someone used semicolons or Chinese commas without 'and'
    expanded: list[str] = []
    for p in parts:
        if "；" in p or ";" in p:
            expanded.extend(x.strip() for x in re.split(r"[;；]", p) if x.strip())
        elif has_cjk(p) and ("，" in p or "," in p or "、" in p):
            expanded.extend(x.strip() for x in re.split(r"[,，、]", p) if x.strip())
        else:
            expanded.append(p)

    return [a for a in (parse_single_author(x) for x in expanded) if a]


def infer_entry_type(raw_type: str, venue: str = "", doi: str = "", arxiv_id: str = "", url: str = "") -> str:
    rt = (raw_type or "").strip().lower()
    venue_l = (venue or "").lower()
    if arxiv_id or "10.48550/arxiv" in (doi or "").lower() or any(p in venue_l for p in PREPRINT_VENUES):
        # Only mark as preprint if venue itself is a preprint server or type is unpublished/misc/online/preprint
        if any(p in venue_l for p in PREPRINT_VENUES) or rt in {"", "misc", "unpublished", "preprint", "unpb", "online", "electronic", "eb/ol"}:
            return "preprint"

    mapping = {
        "article": "journal",
        "jour": "journal",
        "journal": "journal",
        "journal article": "journal",
        "article-journal": "journal",
        "j": "journal",
        "j/ol": "journal",
        "inproceedings": "conference",
        "conference": "conference",
        "conf": "conference",
        "cpaper": "conference",
        "paper-conference": "conference",
        "conference proceedings": "conference",
        "c": "conference",
        "book": "book",
        "inbook": "book",
        "incollection": "book",
        "chap": "book",
        "chapter": "book",
        "m": "book",
        "phdthesis": "thesis",
        "mastersthesis": "thesis",
        "thesis": "thesis",
        "thes": "thesis",
        "d": "thesis",
        "techreport": "report",
        "report": "report",
        "rprt": "report",
        "r": "report",
        "patent": "patent",
        "pat": "patent",
        "p": "patent",
        "standard": "standard",
        "s": "standard",
        "preprint": "preprint",
        "unpublished": "preprint",
        "unpb": "preprint",
        "online": "online",
        "electronic": "online",
        "electronic article": "online",
        "elec": "online",
        "web": "online",
        "webpage": "online",
        "eb/ol": "online",
    }
    if rt in mapping:
        return mapping[rt]
    if url and not venue:
        return "online"
    return "journal" if venue else "misc"


# ---------------------------------------------------------------------------
# 1. BibTeX Parser
# ---------------------------------------------------------------------------
def _parse_bibtex_fields(body: str, strings: dict[str, str]) -> dict[str, str]:
    fields: dict[str, str] = {}
    i = 0
    n = len(body)
    while i < n:
        while i < n and body[i] in " \t\r\n,":
            i += 1
        if i >= n:
            break
        m_key = re.match(r"([A-Za-z0-9_:\-]+)\s*=\s*", body[i:])
        if not m_key:
            break
        key = m_key.group(1).lower()
        i += m_key.end()

        # Parse concatenated values (e.g. IEEE_J_RO # " vol. 1" or {foo} or "bar" or 2020)
        val_parts: list[str] = []
        while i < n:
            while i < n and body[i] in " \t\r\n":
                i += 1
            if i >= n:
                break
            ch = body[i]
            if ch == "{":
                depth = 0
                start = i + 1
                while i < n:
                    if body[i] == "{":
                        depth += 1
                    elif body[i] == "}":
                        depth -= 1
                        if depth == 0:
                            val_parts.append(body[start:i])
                            i += 1
                            break
                    i += 1
            elif ch == '"':
                i += 1
                start = i
                depth = 0
                while i < n:
                    if body[i] == "{":
                        depth += 1
                    elif body[i] == "}":
                        depth = max(0, depth - 1)
                    elif body[i] == '"' and depth == 0 and body[i - 1] != "\\":
                        val_parts.append(body[start:i])
                        i += 1
                        break
                    i += 1
            else:
                m_bare = re.match(r"([^\s,#{}]+)", body[i:])
                if not m_bare:
                    break
                token = m_bare.group(1)
                tl = token.lower()
                val_parts.append(strings.get(tl, BIBTEX_MONTHS.get(tl, token)))
                i += m_bare.end()

            while i < n and body[i] in " \t\r\n":
                i += 1
            if i < n and body[i] == "#":
                i += 1
                continue
            break

        fields[key] = "".join(val_parts).strip()
        while i < n and body[i] != ",":
            i += 1
        if i < n and body[i] == ",":
            i += 1
    return fields


def parse_bibtex_content(text: str, source_file: str) -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    strings: dict[str, str] = {}
    i = 0
    n = len(text)
    idx_in_file = 0

    while i < n:
        at_pos = text.find("@", i)
        if at_pos == -1:
            break
        m_head = re.match(r"@([A-Za-z]+)\s*([({])", text[at_pos:])
        if not m_head:
            i = at_pos + 1
            continue
        etype_raw = m_head.group(1).lower()
        open_ch = m_head.group(2)
        close_ch = ")" if open_ch == "(" else "}"
        j = at_pos + m_head.end()
        depth = 1
        start_inner = j
        while j < n and depth > 0:
            if text[j] == open_ch:
                depth += 1
            elif text[j] == close_ch:
                depth -= 1
            j += 1
        inner = text[start_inner : j - 1].strip()
        i = j

        if etype_raw in {"comment", "preamble"}:
            continue
        if etype_raw == "string":
            str_fields = _parse_bibtex_fields(inner, strings)
            strings.update(str_fields)
            continue

        comma_pos = inner.find(",")
        if comma_pos == -1:
            continue
        citekey = inner[:comma_pos].strip()
        body = inner[comma_pos + 1 :]
        f = _parse_bibtex_fields(body, strings)
        idx_in_file += 1

        title = clean_latex_text(f.get("title", ""))
        title_alt = clean_latex_text(f.get("title_zh") or f.get("title_en") or f.get("trans_title") or f.get("origtitle") or "")
        venue = clean_latex_text(f.get("journal") or f.get("booktitle") or f.get("school") or f.get("institution") or f.get("howpublished") or "")
        publisher = clean_latex_text(f.get("publisher") or f.get("school") or f.get("institution") or "")
        address = clean_latex_text(f.get("address") or f.get("location") or "")
        doi = normalize_doi(f.get("doi", "")) or extract_doi_from_text(f.get("url", "")) or extract_doi_from_text(f.get("note", ""))
        arxiv_id = extract_arxiv_id(f.get("eprint", ""), f.get("journal", ""), f.get("note", ""), f.get("howpublished", ""), doi, f.get("url", ""))
        if not venue and arxiv_id:
            venue = f"arXiv preprint arXiv:{arxiv_id}"

        authors = split_bibtex_authors(f.get("author", ""))
        year = parse_year(f.get("year") or f.get("date") or "")
        pages = normalize_pages(f.get("pages", ""))
        url = f.get("url", "").strip()
        etype = infer_entry_type(etype_raw, venue=venue, doi=doi, arxiv_id=arxiv_id, url=url)

        kw_raw = clean_latex_text(f.get("keywords", ""))
        keywords = [k.strip() for k in re.split(r"[,;，；]", kw_raw) if k.strip()] if kw_raw else []

        records.append(
            {
                "source_file": source_file,
                "source_format": "bibtex",
                "source_index": idx_in_file,
                "original_key": citekey,
                "entry_type": etype,
                "raw_type": etype_raw,
                "language": "zh" if (has_cjk(title) or any(a.get("is_cjk") for a in authors)) else "en",
                "title": title,
                "title_alt": title_alt,
                "authors": authors,
                "year": year,
                "venue": venue,
                "publisher": publisher,
                "address": address,
                "volume": clean_latex_text(f.get("volume", "")),
                "issue": clean_latex_text(f.get("number") or f.get("issue") or ""),
                "pages": pages,
                "doi": doi,
                "arxiv_id": arxiv_id,
                "url": url,
                "access_date": clean_latex_text(f.get("urldate") or f.get("accessdate") or ""),
                "patent_number": clean_latex_text(f.get("number", "")) if etype == "patent" else "",
                "abstract": clean_latex_text(f.get("abstract", "")),
                "keywords": keywords,
                "note": clean_latex_text(f.get("note", "")),
            }
        )
    return records


# ---------------------------------------------------------------------------
# 2. RIS Parser
# ---------------------------------------------------------------------------
def parse_ris_content(text: str, source_file: str) -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    current: dict[str, list[str]] = {}
    last_tag = ""
    idx_in_file = 0

    def _flush() -> None:
        nonlocal current, idx_in_file
        if not current:
            return
        idx_in_file += 1
        raw_type = (current.get("TY") or ["JOUR"])[0]
        title = " ".join(current.get("TI") or current.get("T1") or [""]).strip()
        title_alt = " ".join(current.get("TT") or current.get("T3") or [""]).strip()
        venue = " ".join(current.get("JO") or current.get("JF") or current.get("T2") or current.get("JA") or [""]).strip()
        publisher = " ".join(current.get("PB") or [""]).strip()
        address = " ".join(current.get("CY") or current.get("PP") or [""]).strip()
        authors = [a for a in (parse_single_author(x) for x in (current.get("AU") or current.get("A1") or [])) if a]
        year = parse_year((current.get("PY") or current.get("Y1") or current.get("DA") or [""])[0])
        volume = (current.get("VL") or [""])[0].strip()
        issue = (current.get("IS") or [""])[0].strip()
        sp = (current.get("SP") or [""])[0].strip()
        ep = (current.get("EP") or [""])[0].strip()
        pages = normalize_pages(f"{sp}-{ep}" if sp and ep and "-" not in sp else sp)
        doi = normalize_doi((current.get("DO") or [""])[0]) or extract_doi_from_text(" ".join(current.get("UR") or current.get("N1") or []))
        url = (current.get("UR") or current.get("L1") or [""])[0].strip()
        arxiv_id = extract_arxiv_id(venue, doi, url, " ".join(current.get("N1") or []))
        etype = infer_entry_type(raw_type, venue=venue, doi=doi, arxiv_id=arxiv_id, url=url)
        orig_key = (current.get("ID") or current.get("AN") or [f"ris_{idx_in_file}"])[0].strip()
        abstract = " ".join(current.get("AB") or current.get("N2") or [""]).strip()
        keywords = [k.strip() for k in (current.get("KW") or []) if k.strip()]

        records.append(
            {
                "source_file": source_file,
                "source_format": "ris",
                "source_index": idx_in_file,
                "original_key": orig_key,
                "entry_type": etype,
                "raw_type": raw_type,
                "language": "zh" if (has_cjk(title) or any(a.get("is_cjk") for a in authors)) else "en",
                "title": title,
                "title_alt": title_alt,
                "authors": authors,
                "year": year,
                "venue": venue,
                "publisher": publisher,
                "address": address,
                "volume": volume,
                "issue": issue,
                "pages": pages,
                "doi": doi,
                "arxiv_id": arxiv_id,
                "url": url,
                "access_date": (current.get("Y2") or [""])[0].strip(),
                "patent_number": (current.get("IS") or [""])[0].strip() if etype == "patent" else "",
                "abstract": abstract,
                "keywords": keywords,
                "note": " ".join(current.get("N1") or [""]).strip(),
            }
        )
        current = {}

    for line in text.splitlines():
        m = re.match(r"^([A-Z0-9]{2})\s*-\s*(.*)$", line.strip())
        if m:
            tag, val = m.group(1), m.group(2).strip()
            if tag == "TY" and current:
                _flush()
            if tag == "ER":
                _flush()
                last_tag = ""
                continue
            current.setdefault(tag, []).append(val)
            last_tag = tag
        elif line.strip() and last_tag and last_tag in current:
            current[last_tag][-1] += " " + line.strip()
    if current:
        _flush()
    return records


# ---------------------------------------------------------------------------
# 3. EndNote Tagged (%0/%T/%A) & CNKI Tagged (%T/%A/%J) Parser
# ---------------------------------------------------------------------------
def parse_percent_tagged_content(text: str, source_file: str, default_format: str = "endnote") -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    idx_in_file = 0

    def _flush_tags(tags: dict[str, list[str]]) -> None:
        nonlocal idx_in_file
        if not tags or "T" not in tags:
            return
        idx_in_file += 1
        raw_type = (tags.get("0") or ["Journal Article"])[0]
        fmt = "cnki_tagged" if ("W" in tags and "CNKI" in " ".join(tags["W"]).upper()) or ("0" not in tags) else default_format

        raw_title = re.sub(r"\s+", " ", " ".join(tags.get("T") or [""])).strip()
        title_alt = re.sub(r"\s+", " ", " ".join(tags.get("!") or tags.get("O") or [""])).strip()
        raw_authors: list[str] = []
        for a_line in tags.get("A") or []:
            if has_cjk(a_line) and any(sep in a_line for sep in (";", "；", ",", "，", "、")):
                raw_authors.extend(x.strip() for x in re.split(r"[;；,，、]", a_line) if x.strip())
            else:
                raw_authors.append(a_line)
        authors = [a for a in (parse_single_author(x) for x in raw_authors) if a]

        venue = re.sub(r"\s+", " ", " ".join(tags.get("J") or tags.get("B") or tags.get("S") or [""])).strip()
        publisher = re.sub(r"\s+", " ", " ".join(tags.get("I") or [""])).strip()
        address = re.sub(r"\s+", " ", " ".join(tags.get("C") or [""])).strip()
        if not venue and raw_type.lower() == "thesis" and publisher:
            venue = publisher
        year = parse_year((tags.get("D") or [""])[0])
        volume = (tags.get("V") or [""])[0].strip()
        issue = (tags.get("N") or [""])[0].strip()
        pages = normalize_pages((tags.get("P") or [""])[0])
        doi = normalize_doi((tags.get("R") or [""])[0]) or extract_doi_from_text(" ".join(tags.get("U") or []))
        url = (tags.get("U") or [""])[0].strip()
        arxiv_id = extract_arxiv_id(venue, doi, url)
        etype = infer_entry_type(raw_type, venue=venue, doi=doi, arxiv_id=arxiv_id, url=url)
        orig_key = (tags.get("F") or tags.get("M") or [f"{fmt}_{idx_in_file}"])[0].strip()
        abstract = re.sub(r"\s+", " ", " ".join(tags.get("X") or [""])).strip()
        kw_lines = tags.get("K") or []
        keywords = [k.strip() for k in re.split(r"[;；,，]", ";".join(kw_lines)) if k.strip()]

        records.append(
            {
                "source_file": source_file,
                "source_format": fmt,
                "source_index": idx_in_file,
                "original_key": orig_key,
                "entry_type": etype,
                "raw_type": raw_type,
                "language": "zh" if (has_cjk(raw_title) or any(a.get("is_cjk") for a in authors)) else "en",
                "title": raw_title,
                "title_alt": title_alt,
                "authors": authors,
                "year": year,
                "venue": venue,
                "publisher": publisher,
                "address": address,
                "volume": volume,
                "issue": issue,
                "pages": pages,
                "doi": doi,
                "arxiv_id": arxiv_id,
                "url": url,
                "access_date": "",
                "patent_number": issue if etype == "patent" else "",
                "abstract": abstract,
                "keywords": keywords,
                "note": " ".join(tags.get("Z") or [""]).strip(),
            }
        )

    tags: dict[str, list[str]] = {}
    last_tag = ""
    for raw_line in text.splitlines():
        s = raw_line.strip()
        if not s:
            if tags:
                _flush_tags(tags)
                tags = {}
                last_tag = ""
            continue
        m = re.match(r"^%([0-9A-Za-z!+@])\s+(.*)$", s)
        if m:
            t, v = m.group(1), m.group(2).strip()
            # Flush previous record on consecutive %0 or repeated %T (when %0 is omitted)
            if (t == "0" and tags) or (t == "T" and "T" in tags and "0" not in tags):
                _flush_tags(tags)
                tags = {}
            tags.setdefault(t, []).append(v)
            last_tag = t
        elif last_tag and last_tag in tags:
            tags[last_tag][-1] += " " + s
    if tags:
        _flush_tags(tags)
    return records


# ---------------------------------------------------------------------------
# 4. CNKI Custom Key-Value & GB/T 7714 Formatted Line Parser
# ---------------------------------------------------------------------------
GBT_LINE_RE = re.compile(
    r"^\s*(?:\[(\d+)\]\s*)?(.+?)\.\s*(.+?)\s*\[([A-Z]{1,2}(?:/OL)?)\]\.\s*(.+)$"
)


def parse_gbt_formatted_line(line: str, source_file: str, idx_in_file: int) -> dict[str, Any] | None:
    m = GBT_LINE_RE.match(line.strip())
    if not m:
        return None
    num_str, authors_part, title_part, type_code, tail = m.groups()
    orig_key = num_str or f"cnki_line_{idx_in_file}"

    # Extract optional bilingual title if formatted as "中文题名 / English Title" or "中文题名(=English Title)"
    title = title_part.strip()
    title_alt = ""
    if " // " in title:
        title, title_alt = [x.strip() for x in title.split(" // ", 1)]

    # Authors separated by commas
    raw_auth_tokens = [x.strip() for x in re.split(r"[,，]", authors_part) if x.strip()]
    authors = [a for a in (parse_single_author(x) for x in raw_auth_tokens) if a and not a.get("is_etal")]

    doi = extract_doi_from_text(tail)
    url_m = re.search(r"(https?://[^\s,，。；]+)", tail)
    url = url_m.group(1).rstrip(".") if url_m else ""
    if "doi.org/" in url.lower() and not doi:
        doi = normalize_doi(url)

    access_m = re.search(r"\[(\d{4}-\d{2}-\d{2})\]", tail)
    access_date = access_m.group(1) if access_m else ""

    # Strip DOI and URL from tail to parse venue, year, vol(issue): pages
    clean_tail = re.sub(r"DOI\s*[:：]\s*\S+", "", tail, flags=re.IGNORECASE)
    clean_tail = re.sub(r"https?://\S+", "", clean_tail)
    clean_tail = re.sub(r"\[\d{4}-\d{2}-\d{2}\]", "", clean_tail)
    clean_tail = clean_tail.strip().rstrip(".。")

    year = parse_year(clean_tail)
    volume, issue, pages, venue, publisher, address = "", "", "", "", "", ""

    # Pattern for Journal [J]: Venue, Year, Vol(Issue): Pages  OR  Venue, Year(Issue): Pages
    m_j = re.match(
        r"^([^,，]+?)\s*[,，]\s*(\d{4})\s*(?:[,，]\s*([A-Za-z0-9]+))?\s*(?:\(([^)]+)\))?\s*(?:[:：]\s*([0-9A-Za-z\-–—]+))?$",
        clean_tail,
    )
    if type_code.startswith("J") and m_j:
        venue = m_j.group(1).strip()
        year = m_j.group(2).strip()
        volume = (m_j.group(3) or "").strip()
        issue = (m_j.group(4) or "").strip()
        pages = normalize_pages(m_j.group(5) or "")
    elif type_code.startswith(("D", "M", "R")):
        # e.g. "大连: 大连理工大学, 2022" or "北京: 科学出版社, 2019: 45-60"
        m_dm = re.match(r"^(?:([^:：,，]+)\s*[:：]\s*)?([^,，:：]+)\s*[,，]\s*(\d{4})(?:\s*[:：]\s*([0-9\-–—]+))?", clean_tail)
        if m_dm:
            address = (m_dm.group(1) or "").strip()
            publisher = m_dm.group(2).strip()
            venue = publisher
            year = m_dm.group(3).strip()
            pages = normalize_pages(m_dm.group(4) or "")
        else:
            venue = clean_tail
    else:
        parts_tail = [x.strip() for x in re.split(r"[,，]", clean_tail) if x.strip()]
        if parts_tail:
            venue = parts_tail[0]
        m_p = re.search(r"[:：]\s*([0-9]+\s*[-–—]\s*[0-9]+)", clean_tail)
        if m_p:
            pages = normalize_pages(m_p.group(1))

    arxiv_id = extract_arxiv_id(venue, doi, url, tail)
    etype = infer_entry_type(type_code.lower(), venue=venue, doi=doi, arxiv_id=arxiv_id, url=url)

    return {
        "source_file": source_file,
        "source_format": "cnki_gbt_line",
        "source_index": int(num_str) if num_str and num_str.isdigit() else idx_in_file,
        "original_key": orig_key,
        "entry_type": etype,
        "raw_type": type_code,
        "language": "zh" if (has_cjk(title) or any(a.get("is_cjk") for a in authors)) else "en",
        "title": title,
        "title_alt": title_alt,
        "authors": authors,
        "year": year,
        "venue": venue,
        "publisher": publisher,
        "address": address,
        "volume": volume,
        "issue": issue,
        "pages": pages,
        "doi": doi,
        "arxiv_id": arxiv_id,
        "url": url,
        "access_date": access_date,
        "patent_number": "",
        "abstract": "",
        "keywords": [],
        "note": "",
    }


def parse_cnki_kv_blocks(text: str, source_file: str) -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    idx = 0

    def _flush_kv(kv: dict[str, str]) -> None:
        nonlocal idx
        if "title" not in kv:
            return
        # Guard against non-bibliography note/rubric files that only have Title + Author without venue/year/db
        if not any(k in kv for k in ("source", "journal", "teacher", "srcdatabase", "year", "pubtime", "doi", "volume", "page", "pages", "issn")):
            return
        idx += 1
        title = re.sub(r"\s+", " ", kv.get("title", "")).strip()
        title_alt = re.sub(r"\s+", " ", kv.get("entitle") or kv.get("trans_title") or "").strip()
        raw_auth = [x.strip() for x in re.split(r"[;；,，、]", kv.get("author", "")) if x.strip()]
        authors = [a for a in (parse_single_author(x) for x in raw_auth) if a]
        venue = re.sub(r"\s+", " ", kv.get("source") or kv.get("journal") or kv.get("teacher") or "").strip()
        raw_db = kv.get("srcdatabase", "")
        raw_type = "thesis" if ("学位" in raw_db or "博" in raw_db or "硕" in raw_db) else ("conference" if "会议" in raw_db else "journal")
        doi = normalize_doi(kv.get("doi", ""))
        url = kv.get("url") or kv.get("link") or ""
        year = parse_year(kv.get("year") or kv.get("pubtime") or "")
        etype = infer_entry_type(raw_type, venue=venue, doi=doi, url=url)
        keywords = [x.strip() for x in re.split(r"[;；,，]", kv.get("keyword", "")) if x.strip()]
        records.append(
            {
                "source_file": source_file,
                "source_format": "cnki_kv",
                "source_index": idx,
                "original_key": kv.get("id") or f"cnki_kv_{idx}",
                "entry_type": etype,
                "raw_type": raw_type,
                "language": "zh" if (has_cjk(title) or any(a.get("is_cjk") for a in authors)) else "en",
                "title": title,
                "title_alt": title_alt,
                "authors": authors,
                "year": year,
                "venue": venue,
                "publisher": venue if etype == "thesis" else "",
                "address": "",
                "volume": kv.get("volume", ""),
                "issue": kv.get("period") or kv.get("issue") or "",
                "pages": normalize_pages(kv.get("page") or kv.get("pages") or kv.get("pagecount") or ""),
                "doi": doi,
                "arxiv_id": extract_arxiv_id(venue, doi, url),
                "url": url,
                "access_date": "",
                "patent_number": "",
                "abstract": re.sub(r"\s+", " ", kv.get("summary") or kv.get("abstract") or "").strip(),
                "keywords": keywords,
                "note": "",
            }
        )

    kv: dict[str, str] = {}
    last_k = ""
    for raw_line in text.splitlines():
        s = raw_line.strip()
        if not s:
            if kv:
                _flush_kv(kv)
                kv = {}
                last_k = ""
            continue
        m = re.match(r"^([A-Za-z]+(?:-[^:：]+)?)\s*[:：]\s*(.*)$", s)
        if m:
            k = m.group(1).split("-")[0].strip().lower()
            v = m.group(2).strip()
            if k in {"srcdatabase", "title"} and k in kv and "title" in kv:
                _flush_kv(kv)
                kv = {}
            kv[k] = v
            last_k = k
        elif last_k and last_k in kv:
            kv[last_k] = (kv[last_k] + " " + s).strip()
    if kv:
        _flush_kv(kv)
    return records


# ---------------------------------------------------------------------------
# 5. CSL-JSON / JSON List Parser
# ---------------------------------------------------------------------------
_NON_BIB_JSON_KEYS = {
    "output_contract",
    "case_id",
    "links",
    "claim_citation_links",
    "findings",
    "renumber_mapping",
    "bibliography_ledger",
}
_STRONG_BIB_KEYS = {
    "doi", "DOI", "container-title", "journal", "booktitle", "issued",
    "volume", "publisher", "arxiv_id", "eprint",
}
_CSL_BIB_TYPES = {
    "article", "article-journal", "article-magazine", "article-newspaper",
    "paper-conference", "conference", "inproceedings", "book", "chapter",
    "inbook", "incollection", "thesis", "phdthesis", "mastersthesis",
    "report", "techreport", "patent", "standard", "webpage", "preprint", "unpublished",
}


def _is_bib_item_dict(item: dict[str, Any]) -> bool:
    if not any(k in item for k in ("title", "title_zh", "title_en", "title_alt")):
        return False
    if any(k in item for k in _STRONG_BIB_KEYS):
        return True
    has_auth = bool(item.get("author") or item.get("authors"))
    has_year = bool(item.get("year") or item.get("date"))
    raw_type = str(item.get("type") or item.get("entry_type") or "").strip().lower()
    if has_auth and has_year:
        return True
    if raw_type in _CSL_BIB_TYPES and (has_year or has_auth):
        return True
    return False


def parse_json_content(text: str, source_file: str, diagnostics: list[dict[str, Any]] | None = None) -> list[dict[str, Any]]:
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        if diagnostics is not None:
            diagnostics.append({"file": source_file, "status": "failed", "reason": f"malformed_json: {exc}"})
        return []
    if isinstance(data, dict):
        if any(k in data for k in _NON_BIB_JSON_KEYS):
            if diagnostics is not None:
                diagnostics.append({"file": source_file, "status": "skipped", "reason": "non_bibliography_harness_json"})
            return []
        if any(isinstance(data.get(k), list) for k in ("entries", "references", "items", "bibliography", "records")):
            items = (
                data.get("entries")
                or data.get("references")
                or data.get("items")
                or data.get("bibliography")
                or data.get("records")
                or []
            )
        elif _is_bib_item_dict(data):
            items = [data]
        else:
            if diagnostics is not None:
                diagnostics.append({"file": source_file, "status": "skipped", "reason": "json_lacks_bibliographic_fields"})
            return []
    elif isinstance(data, list):
        items = data
    else:
        return []

    records: list[dict[str, Any]] = []
    for idx, item in enumerate(items, start=1):
        if not isinstance(item, dict) or not _is_bib_item_dict(item):
            continue
        title = clean_latex_text(str(item.get("title") or item.get("title_zh") or ""))
        title_alt = clean_latex_text(str(item.get("title_alt") or item.get("title_en") or item.get("original-title") or ""))
        if not title and title_alt:
            title, title_alt = title_alt, ""

        authors_raw = item.get("author") or item.get("authors") or []
        authors: list[dict[str, Any]] = []
        if isinstance(authors_raw, str):
            authors = split_bibtex_authors(authors_raw)
        elif isinstance(authors_raw, list):
            for a in authors_raw:
                if isinstance(a, str):
                    pa = parse_single_author(a)
                    if pa:
                        authors.append(pa)
                elif isinstance(a, dict):
                    if "literal" in a:
                        pa = parse_single_author(str(a["literal"]))
                        if pa:
                            authors.append(pa)
                    else:
                        fam = str(a.get("family") or "").strip()
                        giv = str(a.get("given") or "").strip()
                        is_cjk = has_cjk(fam + giv)
                        full = f"{fam}{giv}" if is_cjk else f"{giv} {fam}".strip()
                        if fam or giv:
                            authors.append({"family": fam, "given": giv, "full": full, "is_cjk": is_cjk, "is_etal": False})

        year = ""
        if "issued" in item and isinstance(item["issued"], dict):
            dp = item["issued"].get("date-parts")
            if isinstance(dp, list) and dp and isinstance(dp[0], list) and dp[0]:
                year = str(dp[0][0])
        if not year:
            year = parse_year(item.get("year") or item.get("date") or "")

        venue = clean_latex_text(
            str(item.get("container-title") or item.get("venue") or item.get("journal") or item.get("booktitle") or "")
        )
        publisher = clean_latex_text(str(item.get("publisher") or item.get("school") or ""))
        address = clean_latex_text(str(item.get("publisher-place") or item.get("address") or ""))
        doi = normalize_doi(str(item.get("DOI") or item.get("doi") or ""))
        url = str(item.get("URL") or item.get("url") or "").strip()
        arxiv_id = extract_arxiv_id(str(item.get("arxiv_id") or ""), venue, doi, url)
        raw_type = str(item.get("type") or item.get("entry_type") or "article")
        etype = infer_entry_type(raw_type, venue=venue, doi=doi, arxiv_id=arxiv_id, url=url)

        kw = item.get("keywords") or []
        if isinstance(kw, str):
            keywords = [k.strip() for k in re.split(r"[,;，；]", kw) if k.strip()]
        elif isinstance(kw, list):
            keywords = [str(k).strip() for k in kw if str(k).strip()]
        else:
            keywords = []

        records.append(
            {
                "source_file": source_file,
                "source_format": "csl_json",
                "source_index": idx,
                "original_key": str(item.get("id") or item.get("key") or item.get("ref_id") or f"json_{idx}"),
                "entry_type": etype,
                "raw_type": raw_type,
                "language": "zh" if (has_cjk(title) or any(a.get("is_cjk") for a in authors)) else "en",
                "title": title,
                "title_alt": title_alt,
                "authors": authors,
                "year": year,
                "venue": venue,
                "publisher": publisher,
                "address": address,
                "volume": str(item.get("volume") or "").strip(),
                "issue": str(item.get("issue") or item.get("number") or "").strip(),
                "pages": normalize_pages(str(item.get("page") or item.get("pages") or "")),
                "doi": doi,
                "arxiv_id": arxiv_id,
                "url": url,
                "access_date": str(item.get("access_date") or "").strip(),
                "patent_number": str(item.get("patent_number") or "").strip(),
                "abstract": clean_latex_text(str(item.get("abstract") or "")),
                "keywords": keywords,
                "note": clean_latex_text(str(item.get("note") or "")),
            }
        )
    return records


def _looks_like_prose_document(text: str) -> bool:
    """Detect prose/manuscript/instruction .txt files so they are never ingested as bibliography sources."""
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    if not lines:
        return False
    has_bib_signature = bool(
        re.search(r"^\s*@\w+\s*[({]|^(?:TY\s*-|%T\s+|SrcDatabase(?:-来源库)?\s*[:：])", text, re.MULTILINE)
    )
    if has_bib_signature:
        return False
    # If file has Markdown headings or prose paragraphs before a References heading, treat as manuscript/notes
    if any(re.match(r"^#{1,4}\s+", ln) for ln in lines):
        return True
    gbt_lines = sum(1 for ln in lines if re.search(r"\[[A-Z]{1,2}(?:/OL)?\]\.", ln))
    return gbt_lines == 0 or (gbt_lines / len(lines) < 0.4 and len(lines) >= 2)


def parse_any_bib_file(path: Path, diagnostics: list[dict[str, Any]] | None = None) -> list[dict[str, Any]]:
    """Auto-detect and parse single or mixed-format bibliography files."""
    src = path.name
    try:
        text = path.read_text(encoding="utf-8-sig")
    except UnicodeDecodeError as exc:
        text = path.read_text(encoding="utf-8-sig", errors="replace")
        if diagnostics is not None:
            diagnostics.append({"file": src, "status": "warning", "reason": f"utf8_decode_fallback: {exc}"})

    suffix = path.suffix.lower()

    if suffix == ".json":
        recs = parse_json_content(text, src, diagnostics=diagnostics)
        if recs and diagnostics is not None:
            diagnostics.append({"file": src, "status": "accepted", "records": len(recs)})
        return recs
    if suffix == ".bib":
        recs = parse_bibtex_content(text, src)
        if diagnostics is not None:
            diagnostics.append({"file": src, "status": "accepted" if recs else "empty", "records": len(recs)})
        return recs
    if suffix == ".ris":
        recs = parse_ris_content(text, src)
        if diagnostics is not None:
            diagnostics.append({"file": src, "status": "accepted" if recs else "empty", "records": len(recs)})
        return recs
    if suffix in {".enw", ".ciw"}:
        recs = parse_percent_tagged_content(text, src, default_format="endnote")
        if diagnostics is not None:
            diagnostics.append({"file": src, "status": "accepted" if recs else "empty", "records": len(recs)})
        return recs

    if _looks_like_prose_document(text):
        if diagnostics is not None:
            diagnostics.append({"file": src, "status": "skipped", "reason": "looks_like_prose_or_manuscript"})
        return []

    # Mixed or .txt / .cnki file: dispatch structured formats and also parse standalone GB/T lines outside blocks
    records: list[dict[str, Any]] = []
    if re.search(r"(?m)^\s*@\w+\s*[({]", text):
        records.extend(parse_bibtex_content(text, src))
    if re.search(r"(?m)^TY\s*-\s*", text):
        records.extend(parse_ris_content(text, src))
    if re.search(r"(?m)^%T\s+", text):
        records.extend(parse_percent_tagged_content(text, src, default_format="cnki_tagged"))
    if re.search(r"(?m)^(?:Title(?:-题名)?|SrcDatabase(?:-来源库)?)\s*[:：]", text):
        records.extend(parse_cnki_kv_blocks(text, src))

    existing_titles = {normalize_title_for_match(r.get("title", "")) for r in records if r.get("title")}
    line_idx = 0
    in_bib_or_ris = False
    for line in text.splitlines():
        s = line.strip()
        if not s:
            in_bib_or_ris = False
            continue
        if s.startswith(("@", "TY  -", "TY -", "%")) or re.match(r"^[A-Za-z]+(?:-[^:：]+)?\s*[:：]", s):
            in_bib_or_ris = True
            continue
        if s.startswith("ER  -") or s == "}":
            in_bib_or_ris = False
            continue
        if in_bib_or_ris or s.startswith("#"):
            continue
        if re.search(r"\[[A-Z]{1,2}(?:/OL)?\]\.", s):
            line_idx += 1
            parsed_line = parse_gbt_formatted_line(s, src, line_idx)
            if parsed_line and normalize_title_for_match(parsed_line.get("title", "")) not in existing_titles:
                records.append(parsed_line)

    if diagnostics is not None:
        diagnostics.append({"file": src, "status": "accepted" if records else "empty", "records": len(records)})
    return records


# ---------------------------------------------------------------------------
# Deduplication & Cross-Version Consolidation Engine
# ---------------------------------------------------------------------------
def normalize_title_for_match(title: str) -> str:
    if not title:
        return ""
    s = unicodedata.normalize("NFKC", title).lower()
    # Keep alphanumeric and CJK characters
    s = re.sub(r"[^\w\u4e00-\u9fff]+", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def extract_part_marker(title: str) -> str:
    if not title:
        return ""
    roman_map = {"i": "1", "ii": "2", "iii": "3", "iv": "4", "v": "5", "Ⅰ": "1", "Ⅱ": "2", "Ⅲ": "3", "Ⅳ": "4", "Ⅴ": "5"}
    cn_map = {"一": "1", "二": "2", "三": "3", "四": "4", "五": "5", "第一部分": "1", "第二部分": "2", "第三部分": "3", "上篇": "1", "中篇": "2", "下篇": "3"}
    for pat in PART_PATTERNS:
        m = pat.search(title)
        if m:
            tok = m.group(1).lower()
            return roman_map.get(tok, cn_map.get(tok, tok))
    return ""


def title_similarity(t1: str, t2: str) -> float:
    n1 = normalize_title_for_match(t1)
    n2 = normalize_title_for_match(t2)
    if not n1 or not n2:
        return 0.0
    if n1 == n2:
        return 1.0
    seq_ratio = difflib.SequenceMatcher(None, n1, n2).ratio()
    if has_cjk(n1) or has_cjk(n2):
        return seq_ratio
    toks1 = [w for w in n1.split() if w not in STOPWORDS_EN]
    toks2 = [w for w in n2.split() if w not in STOPWORDS_EN]
    if not toks1 or not toks2:
        return seq_ratio
    set1, set2 = set(toks1), set(toks2)
    jaccard = len(set1 & set2) / max(1, len(set1 | set2))
    return 0.55 * seq_ratio + 0.45 * jaccard


def authors_compatible(a: dict[str, Any], b: dict[str, Any]) -> bool:
    fa = first_author_surname(a)
    fb = first_author_surname(b)
    if not fa or not fb:
        return False
    if fa == fb:
        return True
    # Check bilingual CN <-> Pinyin surname correspondence
    if fa in CN_SURNAME_PINYIN and fb in CN_SURNAME_PINYIN[fa]:
        return True
    if fb in CN_SURNAME_PINYIN and fa in CN_SURNAME_PINYIN[fb]:
        return True
    return False


def evaluate_pair(a: dict[str, Any], b: dict[str, Any]) -> tuple[bool, dict[str, Any] | None, dict[str, Any] | None]:
    """Return (should_merge, merge_decision, near_miss_record)."""
    doi_a, doi_b = a.get("doi", ""), b.get("doi", "")
    formal_doi_a = doi_a if is_formal_doi(doi_a) and not is_suspicious_doi(doi_a) else ""
    formal_doi_b = doi_b if is_formal_doi(doi_b) and not is_suspicious_doi(doi_b) else ""

    sim_primary = title_similarity(a.get("title", ""), b.get("title", ""))
    sim_bilingual = max(
        title_similarity(a.get("title", ""), b.get("title_alt", "")),
        title_similarity(a.get("title_alt", ""), b.get("title", "")),
    )
    best_sim = max(sim_primary, sim_bilingual)
    same_auth = authors_compatible(a, b)
    ya, yb = a.get("year", ""), b.get("year", "")
    year_diff = abs(int(ya) - int(yb)) if (ya.isdigit() and yb.isdigit()) else 0

    # Guard 1: Distinct series parts (Part I vs Part II)
    part_a = extract_part_marker(a.get("title", ""))
    part_b = extract_part_marker(b.get("title", ""))
    if part_a and part_b and part_a != part_b:
        return (
            False,
            None,
            {
                "pair": [a["raw_id"], b["raw_id"]],
                "titles": [a.get("title", ""), b.get("title", "")],
                "reason": "distinct_series_part",
                "detail": f"Detected distinct multi-part markers ('{part_a}' vs '{part_b}'); prevented false merge despite title similarity {best_sim:.2f}.",
            },
        )

    # Rule 1: Exact normalized formal DOI match (with conflict guard on grossly mismatched metadata)
    if formal_doi_a and formal_doi_b:
        if formal_doi_a == formal_doi_b:
            if best_sim < 0.35 and not same_auth and a.get("language") == b.get("language"):
                return (
                    False,
                    None,
                    {
                        "pair": [a["raw_id"], b["raw_id"]],
                        "titles": [a.get("title", ""), b.get("title", "")],
                        "reason": "doi_title_author_conflict",
                        "detail": f"Identical DOI string ({formal_doi_a}), but title similarity {best_sim:.2f} < 0.35 and first authors differ; kept separate for manual review.",
                    },
                )
            rule = "bilingual_doi_counterpart" if a.get("language") != b.get("language") else "exact_doi_match"
            return (
                True,
                {
                    "rule": rule,
                    "confidence": 1.0,
                    "detail": f"Identical normalized DOI string ({formal_doi_a}; unverified externally).",
                },
                None,
            )
        # Conflicting valid formal DOIs -> NEVER merge!
        if same_auth and ya == yb or best_sim >= 0.65:
            return (
                False,
                None,
                {
                    "pair": [a["raw_id"], b["raw_id"]],
                    "titles": [a.get("title", ""), b.get("title", "")],
                    "reason": "conflicting_formal_doi",
                    "detail": f"Conflicting formal DOIs ({formal_doi_a} vs {formal_doi_b}); kept separate.",
                },
            )
        return False, None, None

    # Rule 2: Exact arXiv ID match
    ax_a, ax_b = a.get("arxiv_id", ""), b.get("arxiv_id", "")
    if ax_a and ax_b and ax_a == ax_b:
        return (
            True,
            {
                "rule": "exact_arxiv_id_match",
                "confidence": 0.99,
                "detail": f"Identical arXiv identifier (arXiv:{ax_a}).",
            },
            None,
        )

    # Rule 3: Preprint <-> Formal journal/conference publication upgrade
    is_pre_a = a.get("entry_type") == "preprint" or bool(ax_a and not formal_doi_a)
    is_pre_b = b.get("entry_type") == "preprint" or bool(ax_b and not formal_doi_b)
    if is_pre_a != is_pre_b and same_auth and best_sim >= 0.85 and year_diff <= 2 and bool(part_a) == bool(part_b):
        return (
            True,
            {
                "rule": "preprint_to_published_upgrade",
                "confidence": round(0.88 + 0.1 * best_sim, 3),
                "detail": f"Preprint and formal publication match on first author ('{first_author_surname(a)}'), title similarity ({best_sim:.2f}), and year window ({ya} -> {yb}).",
            },
            None,
        )

    # Rule 4: Bilingual counterpart match via translated title or shared bibliographic locus (with compatible venue)
    if a.get("language") != b.get("language"):
        venue_sim = title_similarity(a.get("venue", ""), b.get("venue", ""))
        same_locus = (
            same_auth
            and ya
            and ya == yb
            and a.get("volume")
            and a.get("volume") == b.get("volume")
            and a.get("pages")
            and a.get("pages").split("-")[0] == b.get("pages", "").split("-")[0]
            and venue_sim >= 0.70
        )
        if sim_bilingual >= 0.86 or same_locus:
            return (
                True,
                {
                    "rule": "bilingual_title_counterpart",
                    "confidence": 0.94,
                    "detail": (
                        f"Bilingual CN/EN counterpart matched via translated title similarity ({sim_bilingual:.2f})"
                        if sim_bilingual >= 0.86
                        else f"Bilingual CN/EN counterpart matched via author+year({ya})+venue+vol({a.get('volume')})+page({a.get('pages')})."
                    ),
                },
                None,
            )

    # Rule 5: Cross-database duplicate export (same title + same first author + compatible year)
    if sim_primary >= 0.90 and same_auth and (not ya or not yb or ya == yb) and bool(part_a) == bool(part_b):
        return (
            True,
            {
                "rule": "cross_db_title_author_year_match",
                "confidence": round(sim_primary, 3),
                "detail": f"Cross-source duplicate: normalized title similarity {sim_primary:.2f}, first author '{first_author_surname(a)}', year {ya or yb}.",
            },
            None,
        )

    # Guard 3: Near-miss logging for same first author + same year but distinct title
    if same_auth and ya and ya == yb:
        return (
            False,
            None,
            {
                "pair": [a["raw_id"], b["raw_id"]],
                "titles": [a.get("title", ""), b.get("title", "")],
                "reason": "same_first_author_same_year_distinct_work",
                "detail": f"Same first author ('{first_author_surname(a)}') and year ({ya}), but distinct titles (similarity {best_sim:.2f} < 0.90); preserved as separate works (eligible for {ya}a/{ya}b disambiguation).",
            },
        )

    return False, None, None


def record_quality_score(rec: dict[str, Any]) -> tuple[int, int, int]:
    type_tier = {
        "journal": 5,
        "conference": 4,
        "book": 4,
        "thesis": 4,
        "standard": 3,
        "patent": 3,
        "report": 3,
        "online": 2,
        "misc": 1,
        "preprint": 0,
    }.get(rec.get("entry_type", "misc"), 1)

    doi = rec.get("doi", "")
    has_good_doi = int(bool(doi and is_formal_doi(doi) and DOI_VALID_RE.match(doi) and not SUSPICIOUS_DOI_RE.match(doi)))
    completeness = sum(
        [
            2 if has_good_doi else 0,
            1 if rec.get("venue") else 0,
            1 if rec.get("year") else 0,
            1 if rec.get("volume") else 0,
            1 if rec.get("issue") else 0,
            1 if rec.get("pages") else 0,
            min(3, len(rec.get("authors") or [])),
            1 if rec.get("abstract") else 0,
        ]
    )
    return (type_tier, has_good_doi, completeness)


def audit_entry_metadata(entry: dict[str, Any]) -> list[dict[str, str]]:
    issues: list[dict[str, str]] = []
    doi = entry.get("doi", "")
    etype = entry.get("entry_type", "misc")
    year = entry.get("year", "")

    if doi:
        if is_suspicious_doi(doi):
            issues.append(
                {
                    "code": "suspicious_or_malformed_doi",
                    "severity": "high",
                    "message": f"DOI '{doi}' is malformed or matches placeholder/fabricated pattern; requires manual verification.",
                }
            )

    if not entry.get("title"):
        issues.append({"code": "missing_title", "severity": "high", "message": "Missing title."})
    if not entry.get("authors"):
        issues.append({"code": "missing_authors", "severity": "high", "message": "Missing author list."})
    if not year:
        issues.append({"code": "missing_year", "severity": "medium", "message": "Missing publication year."})
    elif not year.isdigit() or int(year) > 2027 or int(year) < 1600:
        issues.append({"code": "suspicious_year", "severity": "high", "message": f"Implausible publication year '{year}'."})

    if etype == "journal":
        if not entry.get("venue"):
            issues.append({"code": "missing_journal_venue", "severity": "high", "message": "Journal article missing journal name."})
        if not entry.get("volume") and not entry.get("issue"):
            issues.append({"code": "missing_volume_or_issue", "severity": "low", "message": "Journal article missing both volume and issue."})
        if not entry.get("pages") and not doi:
            issues.append({"code": "missing_pages_and_doi", "severity": "medium", "message": "Journal article missing page numbers and DOI."})
    elif etype == "thesis" and not (entry.get("publisher") or entry.get("venue")):
        issues.append({"code": "missing_degree_institution", "severity": "medium", "message": "Thesis entry missing degree-granting institution."})
    elif etype == "online" and not entry.get("url"):
        issues.append({"code": "missing_online_url", "severity": "medium", "message": "Online [EB/OL] resource missing URL."})

    return issues


def consolidate_cluster(
    ref_id: str,
    cluster_records: list[dict[str, Any]],
    merge_events: list[dict[str, Any]],
    prefer_language: str = "auto",
) -> dict[str, Any]:
    ranked = sorted(cluster_records, key=record_quality_score, reverse=True)
    primary = dict(ranked[0])

    # If user prefers zh/en and a bilingual formal record exists in same top tier, adjust title language
    if prefer_language in {"zh", "en"}:
        for cand in ranked:
            if cand.get("language") == prefer_language and cand.get("entry_type") != "preprint":
                if cand.get("title") and cand.get("title") != primary.get("title"):
                    primary["title_alt"] = primary.get("title", "")
                    primary["title"] = cand["title"]
                    primary["language"] = prefer_language
                    if cand.get("authors"):
                        primary["authors"] = cand["authors"]
                    if cand.get("venue"):
                        primary["venue"] = cand["venue"]
                break

    # Backfill missing complementary fields without overwriting formal publication fields
    preprint_ids: list[str] = []
    all_keywords: list[str] = list(primary.get("keywords") or [])
    alt_titles: list[str] = [primary["title_alt"]] if primary.get("title_alt") else []

    for sec in ranked[1:]:
        if sec.get("arxiv_id") and sec["arxiv_id"] not in preprint_ids:
            preprint_ids.append(sec["arxiv_id"])
        if not primary.get("arxiv_id") and sec.get("arxiv_id"):
            primary["arxiv_id"] = sec["arxiv_id"]
        if (not primary.get("doi") or not is_formal_doi(primary["doi"])) and sec.get("doi") and is_formal_doi(sec["doi"]):
            primary["doi"] = sec["doi"]
        for field in ("volume", "issue", "pages", "publisher", "address", "url", "access_date", "abstract"):
            if not primary.get(field) and sec.get(field):
                primary[field] = sec[field]
        if len(sec.get("authors") or []) > len(primary.get("authors") or []) and sec.get("language") == primary.get("language"):
            primary["authors"] = sec["authors"]
        if sec.get("title") and normalize_title_for_match(sec["title"]) != normalize_title_for_match(primary.get("title", "")):
            if sec["title"] not in alt_titles:
                alt_titles.append(sec["title"])
        if sec.get("title_alt") and sec["title_alt"] not in alt_titles:
            alt_titles.append(sec["title_alt"])
        for kw in sec.get("keywords") or []:
            if kw not in all_keywords:
                all_keywords.append(kw)

    if primary.get("arxiv_id") and primary["arxiv_id"] not in preprint_ids:
        preprint_ids.insert(0, primary["arxiv_id"])

    # Generate clean BibTeX citekey
    fa = first_author_surname(primary) or "ref"
    fa_ascii = re.sub(r"[^a-z0-9]", "", fa)
    if not fa_ascii and fa in CN_SURNAME_PINYIN:
        fa_ascii = sorted(CN_SURNAME_PINYIN[fa])[0]
    if not fa_ascii:
        fa_ascii = "ref"
    yr = primary.get("year") or "nd"
    first_word = re.sub(r"[^a-z0-9]", "", normalize_title_for_match(primary.get("title", "")).split(" ")[0]) or "work"
    canonical_key = f"{fa_ascii}{yr}{first_word[:12]}"

    entry = {
        "ref_id": ref_id,
        "citekey": canonical_key,
        "entry_type": primary.get("entry_type", "misc"),
        "language": primary.get("language", "en"),
        "title": primary.get("title", ""),
        "alternate_titles": alt_titles,
        "authors": primary.get("authors", []),
        "year": primary.get("year", ""),
        "venue": primary.get("venue", ""),
        "publisher": primary.get("publisher", ""),
        "address": primary.get("address", ""),
        "volume": primary.get("volume", ""),
        "issue": primary.get("issue", ""),
        "pages": primary.get("pages", ""),
        "doi": primary.get("doi", ""),
        "arxiv_id": primary.get("arxiv_id", ""),
        "preprint_ids": preprint_ids,
        "url": primary.get("url", ""),
        "access_date": primary.get("access_date", ""),
        "patent_number": primary.get("patent_number", ""),
        "abstract": primary.get("abstract", ""),
        "keywords": all_keywords,
        "source_aliases": [r["original_key"] for r in cluster_records if r.get("original_key")],
        "merged_from": [
            {
                "raw_id": r["raw_id"],
                "source_file": r["source_file"],
                "source_format": r["source_format"],
                "source_index": r["source_index"],
                "original_key": r["original_key"],
                "entry_type": r["entry_type"],
                "title": r["title"],
                "venue": r["venue"],
                "year": r["year"],
                "doi": r["doi"],
            }
            for r in cluster_records
        ],
        "merge_decisions": merge_events,
    }
    entry["metadata_issues"] = audit_entry_metadata(entry)
    return entry


def export_clean_bibtex(entries: list[dict[str, Any]]) -> str:
    bib_type_map = {
        "journal": "article",
        "conference": "inproceedings",
        "book": "book",
        "thesis": "phdthesis",
        "report": "techreport",
        "patent": "misc",
        "standard": "misc",
        "preprint": "misc",
        "online": "misc",
        "misc": "misc",
    }
    used_keys: set[str] = set()
    blocks: list[str] = []
    for e in entries:
        btype = bib_type_map.get(e["entry_type"], "misc")
        base_key = e["citekey"]
        ck = base_key
        suffix_ord = ord("a")
        while ck in used_keys:
            ck = f"{base_key}{chr(suffix_ord)}"
            suffix_ord += 1
        used_keys.add(ck)
        e["citekey"] = ck

        auth_strs: list[str] = []
        for a in e.get("authors", []):
            if a.get("is_cjk"):
                auth_strs.append(a.get("full", ""))
            elif a.get("given"):
                auth_strs.append(f"{a['family']}, {a['given']}")
            else:
                auth_strs.append(a.get("family", ""))

        lines = [f"@{btype}{{{ck},"]
        lines.append(f"  ref_id = {{{e['ref_id']}}},")
        if auth_strs:
            lines.append(f"  author = {{{' and '.join(auth_strs)}}},")
        if e.get("title"):
            lines.append(f"  title = {{{e['title']}}},")
        if e["entry_type"] == "conference" and e.get("venue"):
            lines.append(f"  booktitle = {{{e['venue']}}},")
        elif e["entry_type"] == "thesis" and (e.get("publisher") or e.get("venue")):
            lines.append(f"  school = {{{e.get('publisher') or e.get('venue')}}},")
        elif e.get("venue"):
            lines.append(f"  journal = {{{e['venue']}}},")
        if e.get("publisher") and e["entry_type"] not in {"thesis"}:
            lines.append(f"  publisher = {{{e['publisher']}}},")
        if e.get("address"):
            lines.append(f"  address = {{{e['address']}}},")
        if e.get("year"):
            lines.append(f"  year = {{{e['year']}}},")
        if e.get("volume"):
            lines.append(f"  volume = {{{e['volume']}}},")
        if e.get("issue"):
            lines.append(f"  number = {{{e['issue']}}},")
        if e.get("pages"):
            lines.append(f"  pages = {{{e['pages']}}},")
        if e.get("doi"):
            lines.append(f"  doi = {{{e['doi']}}},")
        if e.get("arxiv_id"):
            lines.append(f"  eprint = {{{e['arxiv_id']}}},")
            lines.append("  archivePrefix = {arXiv},")
        if e.get("url"):
            lines.append(f"  url = {{{e['url']}}},")
        lines.append("}")
        blocks.append("\n".join(lines))
    return "\n\n".join(blocks) + ("\n" if blocks else "")


def render_dedup_report_md(library: dict[str, Any]) -> str:
    stats = library["summary"]
    lines = [
        "# 文献库多源解析与可解释去重归并报告（Deduplication & Metadata Audit Report）",
        "",
        "## 1. 汇总统计",
        "",
        f"- **原始解析条目总数**：`{stats['raw_entry_count']}`（来源文件数：`{len(stats['source_files'])}`）",
        f"- **去重归并后唯一文献数**：`{stats['canonical_entry_count']}`（合并消除重复/跨版本条目：`{stats['merged_duplicate_count']}`）",
        f"- **触发合并簇数量**：`{stats['merged_cluster_count']}`",
        f"- **防误合并保护拦截数（`near_miss_non_merged`）**：`{stats['near_miss_count']}`",
        f"- **元数据残缺或可疑 DOI 条目数**：`{stats['entries_with_metadata_issues']}`",
        "",
        "## 2. 跨版本/跨库合并明细（含合并判据）",
        "",
    ]
    merged_entries = [e for e in library["entries"] if len(e["merged_from"]) > 1]
    if not merged_entries:
        lines.append("- 本次输入文献库未发现重复或跨版本条目。")
    else:
        for e in merged_entries:
            lines.append(f"### `{e['ref_id']}` (`{e['citekey']}`) — {e['title']}")
            lines.append(
                f"- **保留主记录**：`{e['entry_type']}` | 载体：`{e.get('venue') or 'N/A'}` | 年份：`{e.get('year') or 'N/A'}` | 卷期页：`{e.get('volume') or ''}({e.get('issue') or ''}): {e.get('pages') or ''}` | DOI：`{e.get('doi') or 'N/A'}`"
            )
            if e.get("preprint_ids"):
                lines.append(f"- **保留预印本溯源标识**：`arXiv:{', '.join(e['preprint_ids'])}`")
            if e.get("alternate_titles"):
                lines.append(f"- **关联双语/变体题名**：`{' / '.join(e['alternate_titles'])}`")
            lines.append("- **归并原始记录**：")
            for m in e["merged_from"]:
                lines.append(
                    f"  - `{m['raw_id']}` (`{m['source_file']}` | `{m['source_format']}` | key=`{m['original_key']}`): *{m['title']}* ({m['venue'] or m['entry_type']}, {m['year']})"
                )
            lines.append("- **可解释合并判据**：")
            for d in e["merge_decisions"]:
                lines.append(f"  - 规则 `{d['rule']}` (置信度 `{d['confidence']}`): {d['detail']}")
            lines.append("")

    lines.extend(["## 3. 防误合并拦截记录（Near-Miss Non-Merged Guards）", ""])
    if not library["near_miss_non_merged"]:
        lines.append("- 无同名同年近似条目拦截记录。")
    else:
        for nm in library["near_miss_non_merged"]:
            lines.append(
                f"- **`{nm['pair'][0]}` vs `{nm['pair'][1]}`**（原因：`{nm['reason']}`）：{nm['detail']}\n"
                f"  - 条目 A：*{nm['titles'][0]}*\n"
                f"  - 条目 B：*{nm['titles'][1]}*"
            )
    lines.append("")

    lines.extend(["## 4. 元数据完整性与可疑条目核查清单", ""])
    issue_entries = [e for e in library["entries"] if e.get("metadata_issues")]
    if not issue_entries:
        lines.append("- 全部归并条目关键元数据（作者、题名、年份、载体、DOI 格式）均完整合规。")
    else:
        for e in issue_entries:
            lines.append(f"- **`{e['ref_id']}` (`{e['citekey']}`)** — *{e['title'] or '[无题名]'}*:")
            for iss in e["metadata_issues"]:
                lines.append(f"  - [{iss['severity'].upper()}] `{iss['code']}`: {iss['message']}")
    lines.append("")
    return "\n".join(lines)


_NON_BIB_FILENAMES = {
    "task.md", "skill.md", "submission.md", "readme.md", "case.json", "result.json",
    "renumber_mapping.json", "citation_audit.json", "claim_citation_links.json",
    "prescan_report.json", "clean_library.json", "citation_audit.md", "dedup_report.md",
}
_NON_BIB_PREFIXES = (
    "draft", "manuscript", "task", "rubric", "prompt", "readme", "notes",
    "paper_meta", "case_", "result_", "config", "schema",
)


def collect_input_files(inputs: list[str]) -> list[Path]:
    supported = {".bib", ".ris", ".enw", ".ciw", ".txt", ".cnki", ".json"}
    files: list[Path] = []
    for inp in inputs:
        p = Path(inp)
        if p.is_file():
            files.append(p)
        elif p.is_dir():
            for child in sorted(p.rglob("*")):
                if child.is_file() and child.suffix.lower() in supported:
                    name_low = child.name.lower()
                    if name_low in _NON_BIB_FILENAMES:
                        continue
                    if child.suffix.lower() in {".txt", ".json"} and name_low.startswith(_NON_BIB_PREFIXES):
                        continue
                    files.append(child)
    return files


def _candidate_pairs(raw_records: list[dict[str, Any]]) -> list[tuple[int, int]]:
    """Generate candidate index pairs via blocking keys for large N; exhaustive for N <= 200."""
    n = len(raw_records)
    if n <= 200:
        return [(i, j) for i in range(n) for j in range(i + 1, n)]
    buckets: dict[str, list[int]] = {}
    for idx, rec in enumerate(raw_records):
        doi = (rec.get("doi") or "").strip().lower()
        if doi:
            buckets.setdefault(f"doi:{doi}", []).append(idx)
        ax = (rec.get("arxiv_id") or "").strip().lower()
        if ax:
            buckets.setdefault(f"ax:{ax}", []).append(idx)
        fa = first_author_surname(rec)
        yr = rec.get("year") or ""
        if fa:
            fa_norm = sorted(CN_SURNAME_PINYIN[fa])[0] if fa in CN_SURNAME_PINYIN else fa
            buckets.setdefault(f"ay:{fa_norm}:{yr}", []).append(idx)
            buckets.setdefault(f"auth:{fa_norm}", []).append(idx)
        for tfield in (rec.get("title") or "", rec.get("title_alt") or ""):
            nt = normalize_title_for_match(tfield)
            if nt:
                buckets.setdefault(f"t:{nt[:24]}", []).append(idx)
                words = [w for w in nt.split() if len(w) >= 5][:3]
                for w in words:
                    buckets.setdefault(f"w:{w}", []).append(idx)
    pairs: set[tuple[int, int]] = set()
    for idxs in buckets.values():
        if 1 < len(idxs) <= 120:
            for a_i in range(len(idxs)):
                for b_i in range(a_i + 1, len(idxs)):
                    i, j = idxs[a_i], idxs[b_i]
                    pairs.add((i, j) if i < j else (j, i))
    return sorted(pairs)


def main() -> int:
    parser = argparse.ArgumentParser(description="Ingest multi-format bibliography files and perform explainable deduplication.")
    parser.add_argument("--inputs", nargs="+", required=True, help="Input bibliography files or directories (.bib/.ris/.enw/.txt/.cnki/.json).")
    parser.add_argument("--out-json", required=True, help="Output path for normalized clean_library.json.")
    parser.add_argument("--out-bib", default=None, help="Optional output path for normalized clean_library.bib.")
    parser.add_argument("--out-report", default=None, help="Optional output path for human-readable dedup_report.md.")
    parser.add_argument("--prefer-language", choices=["auto", "zh", "en"], default="auto", help="Preferred primary language for bilingual merged entries.")
    args = parser.parse_args()

    files = collect_input_files(args.inputs)
    raw_records: list[dict[str, Any]] = []
    ingestion_diagnostics: list[dict[str, Any]] = []
    for fpath in files:
        parsed = parse_any_bib_file(fpath, diagnostics=ingestion_diagnostics)
        raw_records.extend(parsed)

    for idx, rec in enumerate(raw_records, start=1):
        rec["raw_id"] = f"RAW-{idx:03d}"

    # Disjoint-set clustering with pairwise anti-false-merge vetoes
    n = len(raw_records)
    parent = list(range(n))
    merge_events_by_root: dict[int, list[dict[str, Any]]] = {i: [] for i in range(n)}
    near_misses: list[dict[str, Any]] = []
    vetoed_pairs: set[tuple[int, int]] = set()

    def find(x: int) -> int:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    # First pass: record explicit pairwise vetoes and positive merges
    positive_pairs: list[tuple[int, int, dict[str, Any]]] = []
    for i, j in _candidate_pairs(raw_records):
        should_merge, decision, near_miss = evaluate_pair(raw_records[i], raw_records[j])
        if near_miss:
            near_misses.append(near_miss)
            vetoed_pairs.add((i, j))
        elif should_merge and decision:
            positive_pairs.append((i, j, decision))

    for i, j, decision in positive_pairs:
        ri, rj = find(i), find(j)
        if ri == rj:
            continue
        # Ensure merging cluster ri and rj does not violate any vetoed pair
        members_i = [k for k in range(n) if find(k) == ri]
        members_j = [k for k in range(n) if find(k) == rj]
        conflict = any((min(a, b), max(a, b)) in vetoed_pairs for a in members_i for b in members_j)
        if conflict:
            continue
        parent[rj] = ri
        merge_events_by_root[ri].extend(merge_events_by_root[rj])
        merge_events_by_root[ri].append(
            {
                "merged_pair": [raw_records[i]["raw_id"], raw_records[j]["raw_id"]],
                **decision,
            }
        )

    clusters: dict[int, list[int]] = {}
    for idx in range(n):
        clusters.setdefault(find(idx), []).append(idx)

    canonical_entries: list[dict[str, Any]] = []
    for c_idx, (root, member_indices) in enumerate(clusters.items(), start=1):
        ref_id = f"REF-{c_idx:03d}"
        cluster_recs = [raw_records[m] for m in member_indices]
        entry = consolidate_cluster(
            ref_id=ref_id,
            cluster_records=cluster_recs,
            merge_events=merge_events_by_root.get(root, []),
            prefer_language=args.prefer_language,
        )
        canonical_entries.append(entry)

    bib_text = export_clean_bibtex(canonical_entries)

    # Build lookup map from every raw_id / original_key / source_index / canonical citekey -> ref_id
    alias_to_ref_id: dict[str, str] = {}
    numeric_owners: dict[str, set[str]] = {}
    for entry in canonical_entries:
        rid = entry["ref_id"]
        alias_to_ref_id[rid] = rid
        alias_to_ref_id[entry["citekey"]] = rid
        for m in entry["merged_from"]:
            alias_to_ref_id[m["raw_id"]] = rid
            if m["original_key"]:
                ok = str(m["original_key"])
                if ok.isdigit():
                    numeric_owners.setdefault(ok, set()).add(rid)
                else:
                    alias_to_ref_id.setdefault(ok, rid)
                alias_to_ref_id[f"{m['source_file']}::{ok}"] = rid
            si = str(m["source_index"])
            numeric_owners.setdefault(si, set()).add(rid)
            alias_to_ref_id[f"{m['source_file']}::{si}"] = rid

    ambiguous_numeric_keys: list[str] = sorted(k for k, owners in numeric_owners.items() if len(owners) > 1)
    for num_k, owners in numeric_owners.items():
        if len(owners) == 1:
            alias_to_ref_id.setdefault(num_k, next(iter(owners)))

    actual_source_files = sorted({m["source_file"] for e in canonical_entries for m in e["merged_from"]})

    library = {
        "schema_version": "1.0",
        "summary": {
            "source_files": actual_source_files,
            "scanned_candidate_files": [f.name for f in files],
            "raw_entry_count": len(raw_records),
            "canonical_entry_count": len(canonical_entries),
            "merged_duplicate_count": len(raw_records) - len(canonical_entries),
            "merged_cluster_count": sum(1 for e in canonical_entries if len(e["merged_from"]) > 1),
            "near_miss_count": len(near_misses),
            "entries_with_metadata_issues": sum(1 for e in canonical_entries if e["metadata_issues"]),
        },
        "entries": canonical_entries,
        "alias_to_ref_id": alias_to_ref_id,
        "ambiguous_numeric_keys": ambiguous_numeric_keys,
        "near_miss_non_merged": near_misses,
        "ingestion_diagnostics": ingestion_diagnostics,
    }

    out_json = Path(args.out_json)
    out_json.parent.mkdir(parents=True, exist_ok=True)
    out_json.write_text(json.dumps(library, ensure_ascii=False, indent=2), encoding="utf-8")

    if args.out_bib:
        out_bib = Path(args.out_bib)
        out_bib.parent.mkdir(parents=True, exist_ok=True)
        out_bib.write_text(bib_text, encoding="utf-8")

    if args.out_report:
        out_rep = Path(args.out_report)
        out_rep.parent.mkdir(parents=True, exist_ok=True)
        out_rep.write_text(render_dedup_report_md(library), encoding="utf-8")

    print(json.dumps({"status": "ok", **library["summary"], "out_json": out_json.as_posix()}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
