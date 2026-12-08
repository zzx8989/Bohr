#!/usr/bin/env python3
r"""Cascade citation renumberer, author-year synchronizer, and multi-style formatter.

Corresponds to the "编得顺" (Synchronized Sequencing & Multi-Standard Formatting) pillar:
- Parses in-text citations across Markdown and LaTeX manuscripts, covering body text,
  figure captions, table captions/notes, and appendices.
- Resolves old numbers, citekeys, and merged duplicates against clean_library.json
  (plus any old trailing reference list in the draft).
- Supports Sequential Numeric (`numeric`: 1..N strictly by first appearance, range
  compression `[2-4]`, superscript or bracket or LaTeX `\cite{}`) and Author-Year
  (`author-year`: automatic `2020a`/`2020b` disambiguation + alphabetical/Pinyin sort).
- Formats reference lists in exact `gbt7714-2015` (GB/T 7714—2015), `apa7`, and `ieee`.
- Outputs updated editable manuscript, formatted bibliography, and `renumber_mapping.json`.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any

from ingest_and_dedup_bib import (
    CN_SURNAME_PINYIN,
    extract_doi_from_text,
    first_author_surname,
    has_cjk,
    parse_gbt_formatted_line,
    title_similarity,
)

NON_CITATION_BRACKET_PREFIXES = (
    "EV-",
    "GAP-",
    "CONFLICT-",
    "TODO",
    "TBD",
    "NOTE",
    "待作者确认",
    "冲突",
)

GBT_TYPE_CODES = {
    "J",
    "C",
    "M",
    "D",
    "R",
    "P",
    "S",
    "Z",
    "N",
    "G",
    "A",
    "EB/OL",
    "J/OL",
    "M/OL",
    "C/OL",
    "D/OL",
    "R/OL",
}

REF_HEADING_MD_RE = re.compile(
    r"^\s*#{1,3}\s*(?:References|Bibliography|Works\s+Cited|参考文献|引用文献)\s*$",
    re.IGNORECASE,
)
APPENDIX_HEADING_MD_RE = re.compile(
    r"^\s*#{1,3}\s*(?:Appendix|Appendices|附录)\b",
    re.IGNORECASE,
)


# ---------------------------------------------------------------------------
# Author Name & Entry Formatting Helpers
# ---------------------------------------------------------------------------
def extract_given_initials(given: str, with_period: bool = False, joiner: str = " ") -> str:
    if not given:
        return ""
    # Split on spaces, hyphens, or dots: "Jianliang" -> ["J"], "J.-P." -> ["J", "P"], "T. R." -> ["T", "R"]
    parts = [p for p in re.split(r"[\s.\-]+", given.strip()) if p]
    initials: list[str] = []
    for p in parts:
        if p[0].isalpha():
            ch = p[0].upper()
            initials.append(f"{ch}." if with_period else ch)
    return joiner.join(initials)


def format_authors_gbt7714(authors: list[dict[str, Any]], lang: str) -> str:
    if not authors:
        return "[佚名]" if lang == "zh" else "[Anon]"
    real_authors = [a for a in authors if not a.get("is_etal")]
    had_etal = any(a.get("is_etal") for a in authors)

    formatted: list[str] = []
    for a in real_authors[:3]:
        if a.get("is_cjk"):
            formatted.append(a.get("full") or f"{a.get('family', '')}{a.get('given', '')}")
        else:
            fam = (a.get("family") or "").upper()
            ini = extract_given_initials(a.get("given") or "", with_period=False, joiner=" ")
            formatted.append(f"{fam} {ini}".strip())

    if len(real_authors) > 3 or had_etal:
        suffix = ", 等" if lang == "zh" else ", et al."
        return ", ".join(formatted) + suffix
    return ", ".join(formatted)


def format_authors_apa7(authors: list[dict[str, Any]], lang: str) -> str:
    if not authors:
        return "Anonymous"
    real_authors = [a for a in authors if not a.get("is_etal")]

    def _fmt_one(a: dict[str, Any]) -> str:
        if a.get("is_cjk"):
            return a.get("full") or f"{a.get('family', '')}{a.get('given', '')}"
        fam = a.get("family") or ""
        ini = extract_given_initials(a.get("given") or "", with_period=True, joiner=" ")
        return f"{fam}, {ini}".strip(", ")

    n = len(real_authors)
    if n == 0:
        return "Anonymous"
    if n == 1:
        return _fmt_one(real_authors[0])
    if n <= 20:
        items = [_fmt_one(a) for a in real_authors]
        return ", ".join(items[:-1]) + ", & " + items[-1]
    items_19 = [_fmt_one(a) for a in real_authors[:19]]
    return ", ".join(items_19) + ", ... " + _fmt_one(real_authors[-1])


def format_authors_ieee(authors: list[dict[str, Any]], lang: str) -> str:
    if not authors:
        return "Anon."
    real_authors = [a for a in authors if not a.get("is_etal")]
    had_etal = any(a.get("is_etal") for a in authors)

    def _fmt_one(a: dict[str, Any]) -> str:
        if a.get("is_cjk"):
            return a.get("full") or f"{a.get('family', '')}{a.get('given', '')}"
        fam = a.get("family") or ""
        ini = extract_given_initials(a.get("given") or "", with_period=True, joiner=" ")
        return f"{ini} {fam}".strip()

    n = len(real_authors)
    if n == 0:
        return "Anon."
    if n > 6 or (had_etal and n >= 1):
        return f"{_fmt_one(real_authors[0])} et al."
    if n == 1:
        return _fmt_one(real_authors[0])
    if n == 2:
        return f"{_fmt_one(real_authors[0])} and {_fmt_one(real_authors[1])}"
    items = [_fmt_one(a) for a in real_authors]
    return ", ".join(items[:-1]) + ", and " + items[-1]


def gbt_doc_type_code(entry: dict[str, Any]) -> str:
    etype = entry.get("entry_type", "misc")
    has_url = bool(entry.get("url"))
    has_pages = bool(entry.get("pages"))
    if etype == "journal":
        return "J/OL" if (has_url and not has_pages and not entry.get("volume")) else "J"
    if etype == "conference":
        return "C"
    if etype == "book":
        return "M"
    if etype == "thesis":
        return "D"
    if etype == "report":
        return "R"
    if etype == "patent":
        return "P"
    if etype == "standard":
        return "S"
    if etype in {"online", "preprint"}:
        return "EB/OL"
    return "Z"


def ensure_single_period(s: str) -> str:
    s = s.strip()
    if not s:
        return ""
    return s if s.endswith(".") else s + "."


def format_entry_gbt7714(
    entry: dict[str, Any],
    number: int | None = None,
    year_suffix: str = "",
) -> str:
    lang = entry.get("language", "en")
    authors_str = format_authors_gbt7714(entry.get("authors", []), lang)
    auth_part = ensure_single_period(authors_str)
    title = (entry.get("title") or "[无题名]").strip().rstrip(".。")
    code = gbt_doc_type_code(entry)
    etype = entry.get("entry_type", "misc")
    year = f"{entry.get('year') or '[出版年不详]'}{year_suffix}"
    venue = (entry.get("venue") or "").strip().rstrip(".。")
    pub = (entry.get("publisher") or "").strip().rstrip(".。")
    addr = (entry.get("address") or "").strip().rstrip(":：.。")
    vol = (entry.get("volume") or "").strip()
    iss = (entry.get("issue") or "").strip()
    pages = (entry.get("pages") or "").strip()
    doi = (entry.get("doi") or "").strip()
    url = (entry.get("url") or "").strip()
    acc = (entry.get("access_date") or "").strip()

    prefix = f"[{number}] " if number is not None else ""

    if etype == "journal":
        locus_parts = [venue] if venue else ["[刊名不详]"]
        vol_iss = ""
        if vol and iss:
            vol_iss = f"{year}, {vol}({iss})"
        elif vol:
            vol_iss = f"{year}, {vol}"
        elif iss:
            vol_iss = f"{year}({iss})"
        else:
            vol_iss = year
        if pages:
            vol_iss += f": {pages}"
        locus_parts.append(vol_iss)
        body = f"{auth_part} {title}[{code}]. {', '.join(locus_parts)}."
    elif etype == "conference":
        v_str = venue or "[会议名不详]"
        if not v_str.startswith("//"):
            v_str = f"//{v_str}"
        pub_seg = f"{addr}: {pub}, " if (addr and pub) else (f"{pub}, " if pub else "")
        page_seg = f": {pages}" if pages else ""
        body = f"{auth_part} {title}[{code}]{v_str}. {pub_seg}{year}{page_seg}."
    elif etype in {"book", "thesis", "report"}:
        inst = pub or venue or ("[学位授予单位不详]" if etype == "thesis" else "[出版者不详]")
        loc_inst = f"{addr}: {inst}" if addr else inst
        page_seg = f": {pages}" if pages else ""
        body = f"{auth_part} {title}[{code}]. {loc_inst}, {year}{page_seg}."
    elif etype == "patent":
        pat_no = entry.get("patent_number") or iss or ""
        t_pat = f"{title}: {pat_no}" if pat_no else title
        body = f"{auth_part} {t_pat}[{code}]. {year}."
    else:
        # [EB/OL] or preprint or misc
        v_seg = f"{venue}, " if venue else ""
        acc_seg = f"[{acc}]" if acc else ""
        url_seg = f" {url}." if url else (" arXiv:" + entry["arxiv_id"] + "." if entry.get("arxiv_id") else "")
        body = f"{auth_part} {title}[{code}]. {v_seg}({year}){acc_seg}.{url_seg}".replace("..", ".")

    if doi:
        body = f"{body} DOI:{doi}."
    body = re.sub(r"\.\.+", ".", body)
    return prefix + body


def format_entry_apa7(
    entry: dict[str, Any],
    number: int | None = None,
    year_suffix: str = "",
) -> str:
    lang = entry.get("language", "en")
    authors_str = ensure_single_period(format_authors_apa7(entry.get("authors", []), lang))
    yr = f"{entry.get('year') or 'n.d.'}{year_suffix}"
    title = (entry.get("title") or "[Untitled]").strip().rstrip(".。")
    etype = entry.get("entry_type", "misc")
    venue = (entry.get("venue") or "").strip().rstrip(".。")
    pub = (entry.get("publisher") or "").strip().rstrip(".。")
    vol = (entry.get("volume") or "").strip()
    iss = (entry.get("issue") or "").strip()
    pages = (entry.get("pages") or "").strip().replace("-", "–")
    doi = (entry.get("doi") or "").strip()
    url = (entry.get("url") or "").strip()

    prefix = f"[{number}] " if number is not None else ""
    if etype == "journal":
        v_part = f"*{venue}*" if venue else ""
        vi_part = f", *{vol}*({iss})" if (vol and iss) else (f", *{vol}*" if vol else (f", ({iss})" if iss else ""))
        p_part = f", {pages}" if pages else ""
        body = f"{authors_str} ({yr}). {title}. {v_part}{vi_part}{p_part}.".replace(" .", ".")
    elif etype == "conference":
        p_part = f" (pp. {pages})" if pages else ""
        pub_part = f" {pub}." if pub else ""
        body = f"{authors_str} ({yr}). {title}. In *{venue or 'Proceedings'}*{p_part}.{pub_part}"
    elif etype == "thesis":
        inst = pub or venue or "University"
        body = f"{authors_str} ({yr}). *{title}* [Doctoral/Master's thesis, {inst}]."
    elif etype == "book":
        body = f"{authors_str} ({yr}). *{title}*. {pub or venue}."
    else:
        v_part = f" *{venue}*." if venue else ""
        body = f"{authors_str} ({yr}). *{title}*.{v_part}"

    if doi:
        body = f"{body} https://doi.org/{doi}"
    elif url:
        body = f"{body} {url}"
    body = re.sub(r"\.\.+", ".", body)
    return prefix + body


def format_entry_ieee(
    entry: dict[str, Any],
    number: int | None = None,
    year_suffix: str = "",
) -> str:
    lang = entry.get("language", "en")
    authors_str = format_authors_ieee(entry.get("authors", []), lang)
    title = (entry.get("title") or "[Untitled]").strip().rstrip(".。,")
    etype = entry.get("entry_type", "misc")
    venue = (entry.get("venue") or "").strip().rstrip(".。")
    pub = (entry.get("publisher") or "").strip().rstrip(".。")
    addr = (entry.get("address") or "").strip()
    yr = f"{entry.get('year') or 'n.d.'}{year_suffix}"
    vol = (entry.get("volume") or "").strip()
    iss = (entry.get("issue") or "").strip()
    pages = (entry.get("pages") or "").strip()
    doi = (entry.get("doi") or "").strip()
    url = (entry.get("url") or "").strip()

    prefix = f"[{number}] " if number is not None else ""
    parts: list[str] = [f'{authors_str}, "{title},"']

    if etype == "journal":
        if venue:
            parts.append(f"*{venue}*,")
        if vol:
            parts.append(f"vol. {vol},")
        if iss:
            parts.append(f"no. {iss},")
        if pages:
            parts.append(f"pp. {pages},")
        parts.append(f"{yr},")
    elif etype == "conference":
        if venue:
            parts.append(f"in *{venue}*,")
        if addr:
            parts.append(f"{addr},")
        parts.append(f"{yr},")
        if pages:
            parts.append(f"pp. {pages},")
    elif etype == "thesis":
        inst = pub or venue or "Institution"
        parts.append(f"Thesis, {inst},")
        if addr:
            parts.append(f"{addr},")
        parts.append(f"{yr},")
    else:
        if venue:
            parts.append(f"*{venue}*,")
        elif pub:
            parts.append(f"{pub},")
        parts.append(f"{yr},")

    if doi:
        parts.append(f"doi: {doi}.")
    elif entry.get("arxiv_id"):
        parts.append(f"arXiv:{entry['arxiv_id']}.")
    elif url:
        parts.append(f"[Online]. Available: {url}")
    else:
        parts[-1] = parts[-1].rstrip(",") + "."

    return prefix + " ".join(parts)


def format_reference_entry(
    entry: dict[str, Any],
    style: str,
    number: int | None = None,
    year_suffix: str = "",
) -> str:
    if style == "gbt7714-2015":
        return format_entry_gbt7714(entry, number=number, year_suffix=year_suffix)
    if style == "apa7":
        return format_entry_apa7(entry, number=number, year_suffix=year_suffix)
    if style == "ieee":
        return format_entry_ieee(entry, number=number, year_suffix=year_suffix)
    raise ValueError(f"Unsupported style: {style}")


# ---------------------------------------------------------------------------
# Manuscript Splitting, Old Reference Matching, and Citation Parsing
# ---------------------------------------------------------------------------
def split_manuscript_and_old_refs(text: str, is_latex: bool) -> tuple[str, str, str]:
    """Return (main_text_before_refs, ref_heading_or_env, old_refs_body)."""
    if is_latex:
        m_bib = re.search(r"(\\begin\{thebibliography\}\{[^}]*\})([\s\S]*?)(\\end\{thebibliography\})", text)
        if m_bib:
            before = text[: m_bib.start()].rstrip() + "\n"
            return before, m_bib.group(1), m_bib.group(2)
        return text, "", ""

    lines = text.splitlines()
    for idx, line in enumerate(lines):
        if REF_HEADING_MD_RE.match(line):
            before = "\n".join(lines[:idx]).rstrip() + "\n"
            heading = line.strip()
            old_body = "\n".join(lines[idx + 1 :])
            return before, heading, old_body
    return text, "", ""


def build_old_ref_map_from_draft(old_refs_body: str, entries: list[dict[str, Any]]) -> dict[str, str]:
    """Match any old numbered bibliography lines in the draft against canonical entries."""
    mapping: dict[str, str] = {}
    if not old_refs_body.strip():
        return mapping

    for line in old_refs_body.splitlines():
        s = line.strip()
        if not s:
            continue
        # Match [1] ... or 1. ... or \bibitem{key} ...
        m_num = re.match(r"^(?:\[(\d+)\]|(\d+)\.)\s+(.+)$", s)
        m_bib = re.match(r"^\\bibitem(?:\[[^\]]*\])?\{([^}]+)\}\s*(.*)$", s)
        if not m_num and not m_bib:
            continue
        old_token = (m_num.group(1) or m_num.group(2)) if m_num else m_bib.group(1)
        rest = m_num.group(3) if m_num else m_bib.group(2)

        doi = extract_doi_from_text(rest)
        if doi:
            for e in entries:
                if e.get("doi") and e["doi"].lower() == doi.lower():
                    mapping[old_token] = e["ref_id"]
                    break
            if old_token in mapping:
                continue

        # Try GB/T line parser or best title substring / similarity match
        parsed_gbt = parse_gbt_formatted_line(s, "draft_old_refs", 0)
        cand_title = parsed_gbt["title"] if parsed_gbt else rest
        best_id, best_score = "", 0.0
        for e in entries:
            t_main = e.get("title", "")
            if t_main and len(t_main) >= 6 and t_main.lower() in rest.lower():
                score = 0.96
            else:
                score = title_similarity(cand_title, t_main)
            for alt in e.get("alternate_titles") or []:
                if alt and len(alt) >= 4 and alt.lower() in rest.lower():
                    score = max(score, 0.95)
                else:
                    score = max(score, title_similarity(cand_title, alt))
            if score > best_score:
                best_score = score
                best_id = e["ref_id"]
        if best_score >= 0.62 and best_id:
            mapping[old_token] = best_id
    return mapping


def expand_numeric_spec(spec: str) -> list[str]:
    """Expand '1, 3-5' or '4,1,2' into ['1', '3', '4', '5']."""
    out: list[str] = []
    for chunk in re.split(r"[,，;；]\s*", spec.strip()):
        chunk = chunk.strip()
        if not chunk:
            continue
        m_rng = re.fullmatch(r"(\d+)\s*[-–—~～]\s*(\d+)", chunk)
        if m_rng:
            a, b = int(m_rng.group(1)), int(m_rng.group(2))
            if a <= b and (b - a) <= 50:
                out.extend(str(k) for k in range(a, b + 1))
            else:
                out.extend([str(a), str(b)])
        else:
            out.append(chunk)
    return out


def compress_int_ranges(nums: list[int]) -> str:
    """Sort deduplicated ints and compress runs of >=3 consecutive integers."""
    if not nums:
        return ""
    uniq = sorted(set(nums))
    ranges: list[str] = []
    start = prev = uniq[0]
    for x in uniq[1:]:
        if x == prev + 1:
            prev = x
        else:
            if prev - start >= 2:
                ranges.append(f"{start}-{prev}")
            elif prev > start:
                ranges.extend([str(start), str(prev)])
            else:
                ranges.append(str(start))
            start = prev = x
    if prev - start >= 2:
        ranges.append(f"{start}-{prev}")
    elif prev > start:
        ranges.extend([str(start), str(prev)])
    else:
        ranges.append(str(start))
    return ", ".join(ranges)


def classify_line_zone(line: str, in_appendix: bool, in_latex_env: str) -> str:
    if in_appendix:
        return "appendix"
    s = line.strip()
    if in_latex_env == "figure" or s.startswith("![") or re.match(r"^(?:Fig(?:ure)?\.?\s*\d+|图\s*\d+)", s, re.IGNORECASE):
        return "figure_caption"
    if (
        in_latex_env == "table"
        or (s.startswith("|") and s.endswith("|"))
        or re.match(r"^(?:Table\s*[IVX\d]+|表\s*\d+|Note\s*[:：]|注\s*[:：])", s, re.IGNORECASE)
    ):
        return "table_note_or_caption"
    return "body"


def is_citation_bracket_candidate(inner: str, prefix_context: str, suffix_context: str) -> bool:
    s = inner.strip()
    if not s:
        return False
    # Exclude Markdown link [text](url) or reference-style link [text][id]
    if suffix_context.startswith("("):
        return False
    # Exclude LaTeX command optional args like \includegraphics[width=...]{...} or \\[2pt]
    if re.search(r"(\\[A-Za-z]+|\\\\)\s*$", prefix_context):
        return False
    # Exclude known non-citation tags
    if s.upper() in GBT_TYPE_CODES:
        return False
    for pfx in NON_CITATION_BRACKET_PREFIXES:
        if s.upper().startswith(pfx.upper()):
            return False
    # Explicit cite syntax: [@key1; @key2] or [cite:key1,key2] or [REF-001, REF-002]
    if s.startswith("@") or s.lower().startswith("cite:") or re.fullmatch(r"(?:REF-\d{3}(?:\s*[,;]\s*REF-\d{3})*)", s):
        return True
    # Pure numeric list/range: e.g. "1", "4, 1", "1, 3-5", "2–4"
    if re.fullmatch(r"\d+(?:\s*[-–—~～]\s*\d+)?(?:\s*[,，;；]\s*\d+(?:\s*[-–—~～]\s*\d+)?)*", s):
        # Guard against math intervals like "in [0, 1]" or "∈ [0, 1]" or "= [1, 2]"
        if re.search(r"(?:\bin\s+|∈\s*|⊂\s*|=\s*|:\s*)$", prefix_context) and s.startswith("0"):
            return False
        if "0" in re.findall(r"\b0\b", s):
            return False
        return True
    return False


def parse_bracket_tokens(inner: str) -> list[str]:
    s = inner.strip()
    if s.lower().startswith("cite:"):
        s = s[5:].strip()
    if "@" in s or "REF-" in s or re.search(r"[A-Za-z]", s):
        tokens = [t.strip().lstrip("@") for t in re.split(r"[,，;；]\s*", s) if t.strip()]
        return tokens
    return expand_numeric_spec(s)


def format_author_year_inline(
    entry: dict[str, Any],
    style: str,
    year_suffix: str = "",
) -> str:
    authors = [a for a in (entry.get("authors") or []) if not a.get("is_etal")]
    had_etal = any(a.get("is_etal") for a in (entry.get("authors") or []))
    lang = entry.get("language", "en")
    yr = f"{entry.get('year') or 'n.d.'}{year_suffix}"

    if not authors:
        name = "佚名" if lang == "zh" else "Anon."
        return f"{name}, {yr}"

    def _surname(a: dict[str, Any]) -> str:
        return (a.get("full") if a.get("is_cjk") else a.get("family")) or "Anon"

    n = len(authors)
    if n >= 3 or had_etal:
        lead = _surname(authors[0])
        etal = " 等" if lang == "zh" else " et al."
        return f"{lead}{etal}, {yr}"
    if n == 2:
        conj = " & " if style == "apa7" else (", " if lang == "zh" else " and ")
        return f"{_surname(authors[0])}{conj}{_surname(authors[1])}, {yr}"
    return f"{_surname(authors[0])}, {yr}"


def author_sort_key(entry: dict[str, Any], style: str) -> tuple[int, str, str, str]:
    lang = entry.get("language", "en")
    # GB/T 7714 author-year places Chinese entries before Western entries; APA7 sorts unified
    lang_group = (0 if lang == "zh" else 1) if style == "gbt7714-2015" else 0
    fa = first_author_surname(entry)
    if fa in CN_SURNAME_PINYIN:
        fa_roman = sorted(CN_SURNAME_PINYIN[fa])[0] + "_" + fa
    else:
        fa_roman = fa
    return (lang_group, fa_roman, entry.get("year") or "9999", (entry.get("title") or "").lower())


def main() -> int:
    parser = argparse.ArgumentParser(description="Synchronize in-text citations and format bibliography.")
    parser.add_argument("--draft", required=True, help="Input editable manuscript (.md or .tex).")
    parser.add_argument("--library", required=True, help="Path to clean_library.json from ingest_and_dedup_bib.py.")
    parser.add_argument("--style", choices=["gbt7714-2015", "apa7", "ieee"], default="gbt7714-2015", help="Target reference formatting standard.")
    parser.add_argument("--mode", choices=["numeric", "author-year", "footnote"], default="numeric", help="In-text citation scheme (numeric, author-year, or footnote).")
    parser.add_argument(
        "--marker-style",
        choices=["auto", "bracket", "superscript", "latex"],
        default="auto",
        help="In-text numeric marker style (`[1]` vs `^[1]^` vs `\\cite{}`).",
    )
    parser.add_argument("--old-map", default=None, help="Optional JSON mapping old citation numbers/keys to ref_id or citekey.")
    parser.add_argument("--include-uncited", action="store_true", help="Append uncited library entries after cited entries.")
    parser.add_argument("--out-draft", required=True, help="Output path for synchronized manuscript.")
    parser.add_argument("--out-refs", default=None, help="Optional standalone formatted references output path.")
    parser.add_argument("--out-map", required=True, help="Output path for renumber_mapping.json.")
    args = parser.parse_args()

    draft_path = Path(args.draft)
    is_latex = draft_path.suffix.lower() == ".tex"
    raw_draft = draft_path.read_text(encoding="utf-8-sig")

    lib_data = json.loads(Path(args.library).read_text(encoding="utf-8-sig"))
    entries: list[dict[str, Any]] = lib_data.get("entries", [])
    entry_by_id: dict[str, dict[str, Any]] = {e["ref_id"]: e for e in entries}
    alias_map: dict[str, str] = dict(lib_data.get("alias_to_ref_id", {}))

    main_text, old_ref_heading, old_refs_body = split_manuscript_and_old_refs(raw_draft, is_latex=is_latex)

    # Layer 1: draft's old bibliography list -> ref_id
    draft_old_map = build_old_ref_map_from_draft(old_refs_body, entries)
    # Layer 2: explicit --old-map override if provided
    explicit_old_map: dict[str, str] = {}
    if args.old_map and Path(args.old_map).exists():
        raw_om = json.loads(Path(args.old_map).read_text(encoding="utf-8-sig"))
        for k, v in raw_om.items():
            explicit_old_map[str(k)] = alias_map.get(str(v), str(v))

    def resolve_token(tok: str) -> str | None:
        t = tok.strip().lstrip("@")
        if t in explicit_old_map and explicit_old_map[t] in entry_by_id:
            return explicit_old_map[t]
        if t in entry_by_id:
            return t
        if not t.isdigit() and t in alias_map and alias_map[t] in entry_by_id:
            return alias_map[t]
        if t in draft_old_map and draft_old_map[t] in entry_by_id:
            return draft_old_map[t]
        if t in alias_map and alias_map[t] in entry_by_id:
            return alias_map[t]
        if t.isdigit():
            raw_k = f"RAW-{int(t):03d}"
            if raw_k in alias_map and alias_map[raw_k] in entry_by_id:
                return alias_map[raw_k]
        return None

    # Determine marker style
    marker_style = args.marker_style
    if marker_style == "auto":
        if is_latex:
            marker_style = "latex"
        elif re.search(r"\^\[[^\]]+\]\^", main_text):
            marker_style = "superscript"
        else:
            marker_style = "bracket"

    # First pass: scan every citation group in exact document order across body, captions, tables, appendix
    cite_pattern_latex = re.compile(r"\\(cite[pt]?)\{([^}]+)\}")
    # Matches optional ^[...]^ or <sup>[...]</sup> or bare [...]
    cite_pattern_md = re.compile(r"(\^\[([^\]]+)\]\^|<sup>\[([^\]]+)\]</sup>|\[([^\]]+)\])")

    first_seen_ref_ids: list[str] = []
    unresolved_tokens: list[dict[str, Any]] = []
    occurrences: list[dict[str, Any]] = []

    lines = main_text.splitlines()
    in_appendix = False
    in_code_fence = False
    in_latex_env = ""

    # Store parsed spans per line so second pass can render cleanly (necessary for author-year 2020a/b suffixes!)
    parsed_spans_by_line: dict[int, list[dict[str, Any]]] = {}

    for line_idx, line in enumerate(lines):
        stripped = line.strip()
        if not is_latex and stripped.startswith("```"):
            in_code_fence = not in_code_fence
            continue
        if in_code_fence:
            continue

        if (not is_latex and APPENDIX_HEADING_MD_RE.match(line)) or (is_latex and "\\appendix" in line):
            in_appendix = True
        if is_latex:
            if "\\begin{figure" in line:
                in_latex_env = "figure"
            elif "\\begin{table" in line:
                in_latex_env = "table"
            elif "\\end{figure" in line or "\\end{table" in line:
                in_latex_env = ""

        zone = classify_line_zone(line, in_appendix=in_appendix, in_latex_env=in_latex_env)
        line_spans: list[dict[str, Any]] = []

        # 1. Scan LaTeX \cite{...} commands (works in both .tex and hybrid .md)
        for m in cite_pattern_latex.finditer(line):
            cmd, inner = m.group(1), m.group(2)
            tokens = [t.strip() for t in inner.split(",") if t.strip()]
            ref_ids: list[str] = []
            unknowns: list[str] = []
            for tok in tokens:
                rid = resolve_token(tok)
                if rid:
                    if rid not in first_seen_ref_ids:
                        first_seen_ref_ids.append(rid)
                    ref_ids.append(rid)
                else:
                    unknowns.append(tok)
                    unresolved_tokens.append({"line": line_idx + 1, "zone": zone, "token": tok, "raw": m.group(0)})
            line_spans.append(
                {
                    "start": m.start(),
                    "end": m.end(),
                    "raw": m.group(0),
                    "kind": "latex",
                    "cmd": cmd,
                    "tokens": tokens,
                    "ref_ids": ref_ids,
                    "unknowns": unknowns,
                    "zone": zone,
                }
            )

        # 2. Scan bracket / superscript citations
        occupied = [(sp["start"], sp["end"]) for sp in line_spans]
        for m in cite_pattern_md.finditer(line):
            if any(not (m.end() <= s or m.start() >= e) for s, e in occupied):
                continue
            full_raw = m.group(1)
            inner = m.group(2) or m.group(3) or m.group(4) or ""
            orig_wrapper = "superscript_caret" if m.group(2) else ("superscript_sup" if m.group(3) else "bracket")
            prefix_ctx = line[: m.start()]
            suffix_ctx = line[m.end() :]
            if orig_wrapper == "bracket" and not is_citation_bracket_candidate(inner, prefix_ctx, suffix_ctx):
                continue

            tokens = parse_bracket_tokens(inner)
            ref_ids = []
            unknowns = []
            for tok in tokens:
                rid = resolve_token(tok)
                if rid:
                    if rid not in first_seen_ref_ids:
                        first_seen_ref_ids.append(rid)
                    ref_ids.append(rid)
                else:
                    unknowns.append(tok)
                    unresolved_tokens.append({"line": line_idx + 1, "zone": zone, "token": tok, "raw": full_raw})

            line_spans.append(
                {
                    "start": m.start(),
                    "end": m.end(),
                    "raw": full_raw,
                    "kind": orig_wrapper,
                    "tokens": tokens,
                    "ref_ids": ref_ids,
                    "unknowns": unknowns,
                    "zone": zone,
                }
            )

        if line_spans:
            line_spans.sort(key=lambda x: x["start"])
            parsed_spans_by_line[line_idx] = line_spans

    # Determine final ordered bibliography entries and disambiguation suffixes
    uncited_ref_ids = [e["ref_id"] for e in entries if e["ref_id"] not in first_seen_ref_ids]

    ref_id_to_new_num: dict[str, int] = {}
    ref_id_to_year_suffix: dict[str, str] = {}
    ordered_bib_ids: list[str] = []

    if args.mode in {"numeric", "footnote"}:
        ordered_bib_ids = list(first_seen_ref_ids)
        if args.include_uncited:
            ordered_bib_ids.extend(uncited_ref_ids)
        for idx, rid in enumerate(ordered_bib_ids, start=1):
            ref_id_to_new_num[rid] = idx
    else:
        pool_ids = list(first_seen_ref_ids) + (uncited_ref_ids if args.include_uncited else [])
        ordered_bib_ids = sorted(pool_ids, key=lambda r: author_sort_key(entry_by_id[r], args.style))
        # Disambiguate same first-author display surname + same year -> 2020a, 2020b
        by_auth_year: dict[tuple[str, str], list[str]] = {}
        for rid in ordered_bib_ids:
            e = entry_by_id[rid]
            authors = [a for a in (e.get("authors") or []) if not a.get("is_etal")]
            lead = ((authors[0].get("full") if authors[0].get("is_cjk") else authors[0].get("family")) if authors else "Anon") or "Anon"
            key = (lead.lower(), e.get("year") or "n.d.")
            by_auth_year.setdefault(key, []).append(rid)
        for group_rids in by_auth_year.values():
            if len(group_rids) > 1:
                for s_idx, rid in enumerate(group_rids):
                    ref_id_to_year_suffix[rid] = chr(ord("a") + s_idx)

    # Second pass: rewrite every in-text citation marker cleanly
    updated_lines: list[str] = []
    collapsed_duplicate_groups = 0

    for line_idx, line in enumerate(lines):
        spans = parsed_spans_by_line.get(line_idx)
        if not spans:
            updated_lines.append(line)
            continue

        pieces: list[str] = []
        cursor = 0
        for sp in spans:
            pieces.append(line[cursor : sp["start"]])
            rids = sp["ref_ids"]
            dedup_rids: list[str] = []
            for r in rids:
                if r not in dedup_rids:
                    dedup_rids.append(r)
            if len(dedup_rids) < len(rids):
                collapsed_duplicate_groups += 1

            if not dedup_rids and sp["unknowns"]:
                # Preserve unresolved phantom marker honestly and flag it unchanged
                replacement = sp["raw"]
            elif args.mode == "footnote":
                nums = sorted(ref_id_to_new_num[r] for r in dedup_rids)
                if is_latex or marker_style == "latex":
                    fn_entries = [format_reference_entry(entry_by_id[r], style=args.style, number=None) for r in dedup_rids]
                    replacement = "\\footnote{" + "; ".join(fn_entries) + "}"
                else:
                    replacement = "".join(f"[^{n}]" for n in nums)
                    if sp["unknowns"]:
                        replacement += f" [?{','.join(sp['unknowns'])}]"
            elif args.mode == "numeric":
                if marker_style == "latex" or sp["kind"] == "latex":
                    cmd = sp.get("cmd", "cite")
                    keys = [entry_by_id[r]["citekey"] for r in sorted(dedup_rids, key=lambda r: ref_id_to_new_num[r])]
                    keys.extend(f"MISSING_{u}" for u in sp["unknowns"])
                    replacement = f"\\{cmd}{{{','.join(keys)}}}"
                else:
                    nums = [ref_id_to_new_num[r] for r in dedup_rids]
                    compressed = compress_int_ranges(nums)
                    if sp["unknowns"]:
                        compressed = f"{compressed}, ?{','.join(sp['unknowns'])}" if compressed else f"?{','.join(sp['unknowns'])}"
                    if marker_style == "superscript":
                        if sp["kind"] == "superscript_sup":
                            replacement = f"<sup>[{compressed}]</sup>"
                        else:
                            replacement = f"^[{compressed}]^"
                    else:
                        replacement = f"[{compressed}]"
            else:
                # Author-year mode
                ay_parts = [
                    format_author_year_inline(entry_by_id[r], style=args.style, year_suffix=ref_id_to_year_suffix.get(r, ""))
                    for r in dedup_rids
                ]
                ay_parts.extend(f"?{u}" for u in sp["unknowns"])
                if is_latex or marker_style == "latex":
                    replacement = f"({'; '.join(ay_parts)})"
                else:
                    replacement = f"({'; '.join(ay_parts)})"

            occurrences.append(
                {
                    "line": line_idx + 1,
                    "zone": sp["zone"],
                    "old_marker": sp["raw"],
                    "new_marker": replacement,
                    "old_tokens": sp["tokens"],
                    "resolved_ref_ids": dedup_rids,
                    "unresolved_tokens": sp["unknowns"],
                    "collapsed_merged_duplicate": len(dedup_rids) < len(rids),
                }
            )
            pieces.append(replacement)
            cursor = sp["end"]

        pieces.append(line[cursor:])
        updated_lines.append("".join(pieces))

    # Render synchronized reference list
    formatted_ref_lines: list[str] = []
    bib_entries_ledger: list[dict[str, Any]] = []

    if is_latex:
        formatted_ref_lines.append(f"\\begin{{thebibliography}}{{{max(9, len(ordered_bib_ids))}}}")
        for idx, rid in enumerate(ordered_bib_ids, start=1):
            e = entry_by_id[rid]
            ysuf = ref_id_to_year_suffix.get(rid, "")
            rendered_no_num = format_reference_entry(e, style=args.style, number=None, year_suffix=ysuf)
            formatted_ref_lines.append(f"\\bibitem{{{e['citekey']}}} {rendered_no_num}")
            bib_entries_ledger.append(
                {
                    "new_number": idx if args.mode == "numeric" else None,
                    "ref_id": rid,
                    "citekey": e["citekey"],
                    "year_suffix": ysuf,
                    "old_aliases": e.get("source_aliases", []),
                    "formatted": rendered_no_num,
                }
            )
        formatted_ref_lines.append("\\end{thebibliography}")
    else:
        for idx, rid in enumerate(ordered_bib_ids, start=1):
            e = entry_by_id[rid]
            ysuf = ref_id_to_year_suffix.get(rid, "")
            num_arg = idx if args.mode == "numeric" else None
            rendered = format_reference_entry(e, style=args.style, number=num_arg, year_suffix=ysuf)
            if args.mode == "footnote":
                rendered = f"[^{idx}]: {rendered}"
            formatted_ref_lines.append(rendered)
            bib_entries_ledger.append(
                {
                    "new_number": idx if args.mode in {"numeric", "footnote"} else None,
                    "ref_id": rid,
                    "citekey": e["citekey"],
                    "year_suffix": ysuf,
                    "old_aliases": e.get("source_aliases", []),
                    "formatted": rendered,
                }
            )

    ref_section_block = "\n".join(formatted_ref_lines)
    if is_latex:
        final_manuscript = "\n".join(updated_lines).rstrip() + "\n\n" + ref_section_block + "\n"
    else:
        has_cjk_doc = has_cjk(main_text)
        heading = old_ref_heading or ("## 参考文献" if has_cjk_doc else "## References")
        final_manuscript = "\n".join(updated_lines).rstrip() + f"\n\n{heading}\n\n" + ref_section_block + "\n"

    out_draft = Path(args.out_draft)
    out_draft.parent.mkdir(parents=True, exist_ok=True)
    out_draft.write_text(final_manuscript, encoding="utf-8")

    if args.out_refs:
        out_refs = Path(args.out_refs)
        out_refs.parent.mkdir(parents=True, exist_ok=True)
        out_refs.write_text(ref_section_block + "\n", encoding="utf-8")

    zone_counts: dict[str, int] = {"body": 0, "figure_caption": 0, "table_note_or_caption": 0, "appendix": 0}
    for occ in occurrences:
        zone_counts[occ["zone"]] = zone_counts.get(occ["zone"], 0) + 1

    mapping_payload = {
        "style": args.style,
        "mode": args.mode,
        "marker_style": marker_style,
        "summary": {
            "in_text_citation_groups_updated": len(occurrences),
            "unique_cited_entries": len(first_seen_ref_ids),
            "final_bibliography_count": len(ordered_bib_ids),
            "uncited_library_entries_omitted": 0 if args.include_uncited else len(uncited_ref_ids),
            "collapsed_merged_duplicate_groups": collapsed_duplicate_groups,
            "unresolved_phantom_tokens": len(unresolved_tokens),
            "author_year_disambiguated_entries": len(ref_id_to_year_suffix),
            "zone_distribution": zone_counts,
        },
        "ref_id_to_new_number": ref_id_to_new_num,
        "ref_id_to_year_suffix": ref_id_to_year_suffix,
        "draft_old_bibliography_matched": draft_old_map,
        "bibliography_ledger": bib_entries_ledger,
        "uncited_entries": [
            {
                "ref_id": rid,
                "citekey": entry_by_id[rid]["citekey"],
                "title": entry_by_id[rid]["title"],
            }
            for rid in uncited_ref_ids
        ],
        "unresolved_tokens": unresolved_tokens,
        "occurrences": occurrences,
    }

    out_map = Path(args.out_map)
    out_map.parent.mkdir(parents=True, exist_ok=True)
    out_map.write_text(json.dumps(mapping_payload, ensure_ascii=False, indent=2), encoding="utf-8")

    print(
        json.dumps(
            {
                "status": "ok",
                "out_draft": out_draft.as_posix(),
                "style": args.style,
                "mode": args.mode,
                **mapping_payload["summary"],
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
