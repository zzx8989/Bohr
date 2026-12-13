#!/usr/bin/env python3
"""Ingest two-paper Harbor JATS/JSON/XML corpus (or local multi-paper directory) with strict metadata isolation.

Enforces Reading 15 revised input rules:
1. Root `case.json` DOI/title/authors belong ONLY to the primary paper; never apply them to secondary papers.
2. Multiple file views of the same paper (e.g., `secondary-material.json` + `secondary-publisher.xml`,
   `material.json` combined index, or JSON + Markdown of the same DOI/hash/title) are unified under a single
   canonical `source_id` (`alternate_views`) and never counted as cross-paper evidence.
3. JATS `paragraph_id` is preserved as the provenance anchor. When no authentic PDF is present,
   `pdf_page` is strictly `None` (`null` in JSON) — never fabricated as `1`.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

from kg_common import dump_strict_json, loads_strict_json, normalize_doi as _ssot_normalize_doi, write_text_lf


IGNORED_JSON_NAMES = {
    "case.json",
    "challenge.json",
    "config.json",
    "corpus-manifest.json",
    "manifest.json",
    "corpus_index.json",
    "kg_draft.json",
    "kg_draft_example.json",
    "kg_draft_trap_example.json",
    "kg_pack.json",
    "knowledge_graph.json",
    "kg_validation_report.json",
    "query_results.json",
    "result.json",
    "queries.json",
    "queries_template.json",
    "env_capabilities.json",
    "package.json",
    "tsconfig.json",
}

IGNORED_MD_NAMES = {
    "task.md",
    "skill.md",
    "submission.md",
    "readme.md",
    "agents.md",
    "gemini.md",
    "corpus_summary.md",
    "kg_and_queries_report.md",
    "kg_report_template.md",
    "harbor_contract.md",
    "kg_schema_and_alignment_rules.md",
    "instructions.md",
    "instruction.md",
    "prompt.md",
    "rubric.md",
    "criteria.md",
    "evaluation.md",
    "contract.md",
    "notes.md",
    "changelog.md",
}


def load_json_safe(
    path: Path,
    boundaries: list[dict[str, Any]],
    boundary_type: str,
    severity: str = "high",
) -> tuple[Any, bool]:
    try:
        return loads_strict_json(path.read_text(encoding="utf-8-sig")), True
    except (OSError, UnicodeDecodeError, ValueError, json.JSONDecodeError) as exc:
        boundaries.append(
            {
                "type": boundary_type,
                "severity": severity,
                "file": path.name,
                "detail": f"Failed to parse {path.name}: {type(exc).__name__}: {exc}",
            }
        )
        return None, False


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    return sha256_bytes(path.read_bytes())


def normalize_doi(doi: Any) -> str | None:
    return _ssot_normalize_doi(doi)


def normalize_title_key(title: Any) -> str | None:
    if not title or not isinstance(title, str):
        return None
    key = re.sub(r"[^a-z0-9\u4e00-\u9fff]+", "", title.lower())
    return key if len(key) >= 10 else None


def normalize_authors(raw: Any) -> list[str]:
    if not raw:
        return []
    if isinstance(raw, str):
        parts = [p.strip() for p in re.split(r"[;，,]\s*|\s+and\s+", raw) if p.strip()]
        return parts
    if isinstance(raw, list):
        out: list[str] = []
        for item in raw:
            if isinstance(item, str) and item.strip():
                out.append(item.strip())
            elif isinstance(item, dict):
                name = (
                    item.get("name")
                    or item.get("full_name")
                    or " ".join(
                        p for p in [item.get("given") or item.get("first_name"), item.get("family") or item.get("surname") or item.get("last_name")]
                        if p
                    )
                )
                if name and str(name).strip():
                    out.append(str(name).strip())
        return out
    return []


def normalize_ws(text: str) -> str:
    return re.sub(r"\s+", " ", text or "").strip()


def local_tag(tag: str) -> str:
    if "}" in tag:
        return tag.split("}", 1)[1]
    return tag


def render_jats_rich_text(elem: ET.Element) -> str:
    """Render JATS XML element keeping inline sub/sup and formula markers explicit for audit."""
    parts: list[str] = []
    if elem.text:
        parts.append(elem.text)
    for child in elem:
        ctag = local_tag(child.tag).lower()
        inner = render_jats_rich_text(child)
        if ctag == "sub":
            parts.append(f"_{{{inner.strip()}}}")
        elif ctag == "sup":
            parts.append(f"^{{{inner.strip()}}}")
        elif ctag in {"inline-formula", "disp-formula"}:
            parts.append(f"[FORMULA: {normalize_ws(inner)}]")
        elif ctag in {"tex-math", "math"}:
            parts.append(normalize_ws(inner))
        else:
            parts.append(inner)
        if child.tail:
            parts.append(child.tail)
    return "".join(parts)


def render_jats_linear_text(elem: ET.Element) -> str:
    return normalize_ws("".join(elem.itertext()))


def parse_jats_xml(path: Path) -> dict[str, Any]:
    raw_bytes = path.read_bytes()
    root = ET.fromstring(raw_bytes.decode("utf-8-sig"))

    doi: str | None = None
    title: str | None = None
    authors: list[str] = []
    license_text: str | None = None
    year: str | None = None
    explicit_source_id: str | None = root.attrib.get("id") or root.attrib.get("source_id")

    # Extract title and authors specifically from front/article-meta first so ref-list titles never bleed
    for meta in root.iter():
        if local_tag(meta.tag).lower() in {"article-meta", "front"}:
            for sub in meta.iter():
                if local_tag(sub.tag).lower() == "article-title" and not title:
                    val = normalize_ws("".join(sub.itertext()))
                    if val:
                        title = val
                        break
            if title:
                break

    for el in root.iter():
        t = local_tag(el.tag).lower()
        if t == "article-id":
            pub_type = (el.attrib.get("pub-id-type") or "").lower()
            val = normalize_ws("".join(el.itertext()))
            if pub_type == "doi" and val and not doi:
                doi = normalize_doi(val)
            elif pub_type in {"source-id", "manuscript", "publisher-id"} and val and not explicit_source_id:
                explicit_source_id = val
        elif t == "article-title" and not title:
            val = normalize_ws("".join(el.itertext()))
            if val:
                title = val
        elif t == "license" and not license_text:
            href = ""
            for k, v in el.attrib.items():
                if k.endswith("href"):
                    href = v
            txt = normalize_ws("".join(el.itertext()))
            license_text = f"{href} {txt}".strip() or None

    # Extract authors specifically from article-meta/contrib-group if present
    for meta in root.iter():
        if local_tag(meta.tag).lower() in {"article-meta", "front"}:
            for contrib in meta.iter():
                if local_tag(contrib.tag).lower() == "contrib":
                    ctype = (contrib.attrib.get("contrib-type") or "author").lower()
                    if ctype != "author":
                        continue
                    surname = ""
                    given = ""
                    string_name = ""
                    for sub in contrib.iter():
                        st = local_tag(sub.tag).lower()
                        if st == "surname":
                            surname = normalize_ws("".join(sub.itertext()))
                        elif st == "given-names":
                            given = normalize_ws("".join(sub.itertext()))
                        elif st == "string-name":
                            string_name = normalize_ws("".join(sub.itertext()))
                    full = f"{given} {surname}".strip() or string_name
                    if full and full not in authors:
                        authors.append(full)
            for pd in meta.iter():
                if local_tag(pd.tag).lower() == "pub-date" and not year:
                    for y in pd.iter():
                        if local_tag(y.tag).lower() == "year":
                            yv = normalize_ws("".join(y.itertext()))
                            if yv:
                                year = yv
                                break
            if authors:
                break

    paragraphs: list[dict[str, Any]] = []
    seen_pids: set[str] = set()

    def collect_paragraphs_from_container(container: ET.Element, default_sec_id: str, default_sec_title: str) -> None:
        p_counter = 0
        for child in container:
            ct = local_tag(child.tag).lower()
            if ct == "sec":
                sec_id = (
                    child.attrib.get("id")
                    or next((v for k, v in child.attrib.items() if k.endswith("id")), None)
                    or f"{default_sec_id}-sub"
                )
                sec_title = default_sec_title
                for sub in child:
                    if local_tag(sub.tag).lower() == "title":
                        sec_title = normalize_ws("".join(sub.itertext()))
                        break
                collect_paragraphs_from_container(child, sec_id, sec_title)
            elif ct == "p":
                p_counter += 1
                pid = (
                    child.attrib.get("id")
                    or next((v for k, v in child.attrib.items() if k.endswith("id")), None)
                    or f"{default_sec_id}-p{p_counter}"
                )
                while pid in seen_pids:
                    p_counter += 1
                    pid = f"{pid}_{p_counter}"
                seen_pids.add(pid)
                linear = render_jats_linear_text(child)
                rich = normalize_ws(render_jats_rich_text(child))
                if not linear:
                    continue
                has_markup = any(
                    local_tag(desc.tag).lower() in {"sub", "sup", "inline-formula", "disp-formula", "tex-math", "math"}
                    for desc in child.iter()
                )
                paragraphs.append(
                    {
                        "paragraph_id": pid,
                        "section_id": default_sec_id,
                        "section_title": default_sec_title,
                        "text": linear,
                        "xml_linear_text": linear,
                        "xml_rich_text": rich,
                        "has_inline_formula_or_sub_sup": has_markup,
                        "pdf_page": None,
                    }
                )
            elif ct in {"fig", "table-wrap", "caption", "list", "list-item", "boxed-text", "disp-quote"}:
                sub_id = child.attrib.get("id") or default_sec_id
                collect_paragraphs_from_container(child, sub_id, default_sec_title)

    for top in root.iter():
        tt = local_tag(top.tag).lower()
        if tt == "abstract":
            abs_id = top.attrib.get("id") or "abstract"
            collect_paragraphs_from_container(top, abs_id, "Abstract")
        elif tt == "body":
            collect_paragraphs_from_container(top, "body", "Body")

    return {
        "file": path.name,
        "format": "jats_xml",
        "sha256": sha256_bytes(raw_bytes),
        "explicit_source_id": explicit_source_id,
        "doi": doi,
        "title": title,
        "authors": authors,
        "year": year,
        "license": license_text,
        "has_authentic_pdf_pages": False,
        "paragraphs": paragraphs,
    }


def extract_paragraphs_from_json_obj(data: Any, default_source_id: str | None = None) -> list[dict[str, Any]]:
    """Extract normalized paragraphs from flexible Harbor JSON layouts."""
    paragraphs: list[dict[str, Any]] = []

    def add_para(item: Any, idx: int, sec_id: str = "", sec_title: str = "", inherited_sid: str | None = None) -> None:
        if isinstance(item, str):
            txt = normalize_ws(item)
            if txt:
                paragraphs.append(
                    {
                        "source_id_hint": inherited_sid,
                        "paragraph_id": f"{sec_id + '-' if sec_id else ''}p{idx}",
                        "section_id": sec_id or None,
                        "section_title": sec_title or None,
                        "text": txt,
                        "pdf_page": None,
                    }
                )
            return
        if not isinstance(item, dict):
            return
        txt = normalize_ws(
            str(
                item.get("text")
                or item.get("content")
                or item.get("body")
                or item.get("paragraph_text")
                or item.get("sentence")
                or ""
            )
        )
        if not txt:
            return
        pid = str(
            item.get("paragraph_id")
            or item.get("jats_id")
            or item.get("para_id")
            or item.get("id")
            or item.get("anchor")
            or f"{sec_id + '-' if sec_id else ''}p{idx}"
        ).strip()
        sid_hint = (
            item.get("source_id")
            or item.get("paper_id")
            or item.get("doc_id")
            or item.get("document_id")
            or item.get("role")
            or inherited_sid
        )
        paragraphs.append(
            {
                "source_id_hint": str(sid_hint).strip() if sid_hint else None,
                "doi_hint": normalize_doi(item.get("doi")),
                "paragraph_id": pid,
                "section_id": item.get("section_id") or sec_id or None,
                "section_title": item.get("section_title") or item.get("section") or item.get("heading") or sec_title or None,
                "text": txt,
                # Strictly ignore fabricated pdf_page in non-PDF JSON packages unless marked authentic_pdf=True
                "pdf_page": item.get("pdf_page") if item.get("has_authentic_pdf_pages") is True else None,
            }
        )

    if isinstance(data, list):
        for idx, item in enumerate(data, start=1):
            if isinstance(item, dict) and ("paragraphs" in item or "sections" in item):
                sub_sid = item.get("source_id") or item.get("paper_id") or item.get("id") or default_source_id
                paragraphs.extend(extract_paragraphs_from_json_obj(item, default_source_id=sub_sid))
            else:
                add_para(item, idx, inherited_sid=default_source_id)
        return paragraphs

    if isinstance(data, dict):
        top_sid = (
            data.get("source_id")
            or data.get("paper_id")
            or data.get("doc_id")
            or data.get("id")
            or default_source_id
        )
        # Case A: multi-paper map inside material.json, e.g. {"documents": [...]} or {"papers": [...]}
        for multi_key in ("documents", "papers", "sources", "materials"):
            if isinstance(data.get(multi_key), list):
                for doc in data[multi_key]:
                    if isinstance(doc, dict):
                        doc_sid = doc.get("source_id") or doc.get("paper_id") or doc.get("id") or top_sid
                        paragraphs.extend(extract_paragraphs_from_json_obj(doc, default_source_id=doc_sid))
                if paragraphs:
                    return paragraphs

        # Case B: direct paragraphs list or dict
        if isinstance(data.get("paragraphs"), list):
            for idx, p in enumerate(data["paragraphs"], start=1):
                add_para(p, idx, inherited_sid=top_sid)
        elif isinstance(data.get("paragraphs"), dict):
            for idx, (pid, pval) in enumerate(data["paragraphs"].items(), start=1):
                if isinstance(pval, str):
                    add_para({"paragraph_id": pid, "text": pval}, idx, inherited_sid=top_sid)
                elif isinstance(pval, dict):
                    merged = {"paragraph_id": pid, **pval}
                    add_para(merged, idx, inherited_sid=top_sid)

        # Case C: sections -> paragraphs
        if isinstance(data.get("sections"), list):
            for s_idx, sec in enumerate(data["sections"], start=1):
                if not isinstance(sec, dict):
                    continue
                sec_id = str(sec.get("section_id") or sec.get("id") or f"sec{s_idx}")
                sec_title = str(sec.get("title") or sec.get("heading") or sec.get("name") or "")
                sec_paras = sec.get("paragraphs") or sec.get("content") or []
                if isinstance(sec_paras, list):
                    for p_idx, p in enumerate(sec_paras, start=1):
                        add_para(p, p_idx, sec_id=sec_id, sec_title=sec_title, inherited_sid=top_sid)
                elif isinstance(sec_paras, str) and normalize_ws(sec_paras):
                    add_para(sec_paras, 1, sec_id=sec_id, sec_title=sec_title, inherited_sid=top_sid)

        # Case D: index/items list in material.json
        if not paragraphs:
            for list_key in ("index", "items", "entries", "chunks", "passages", "blocks"):
                if isinstance(data.get(list_key), list):
                    for idx, p in enumerate(data[list_key], start=1):
                        add_para(p, idx, inherited_sid=top_sid)
                    if paragraphs:
                        break

        # Case E: plain full_text / body string
        if not paragraphs and isinstance(data.get("text") or data.get("full_text") or data.get("body"), str):
            raw_txt = str(data.get("text") or data.get("full_text") or data.get("body"))
            chunks = [normalize_ws(c) for c in re.split(r"\n\s*\n", raw_txt) if normalize_ws(c)]
            for idx, chunk in enumerate(chunks, start=1):
                add_para(chunk, idx, inherited_sid=top_sid)

    return paragraphs


def parse_material_json_file(path: Path) -> dict[str, Any]:
    raw_bytes = path.read_bytes()
    data = loads_strict_json(raw_bytes.decode("utf-8-sig"))
    meta_block = data.get("metadata") if isinstance(data, dict) and isinstance(data.get("metadata"), dict) else {}
    top_dict = data if isinstance(data, dict) else {}

    explicit_sid = (
        top_dict.get("source_id")
        or top_dict.get("paper_id")
        or top_dict.get("doc_id")
        or meta_block.get("source_id")
        or meta_block.get("paper_id")
    )
    doi = normalize_doi(top_dict.get("doi") or meta_block.get("doi"))
    title = top_dict.get("title") or meta_block.get("title")
    authors = normalize_authors(top_dict.get("authors") or meta_block.get("authors"))
    year = top_dict.get("year") or meta_block.get("year")
    license_val = top_dict.get("license") or meta_block.get("license")
    declared_hash = (
        top_dict.get("source_hash")
        or top_dict.get("sha256")
        or meta_block.get("source_hash")
        or meta_block.get("sha256")
    )

    paragraphs = extract_paragraphs_from_json_obj(data, default_source_id=str(explicit_sid) if explicit_sid else None)
    return {
        "file": path.name,
        "format": "material_json",
        "sha256": sha256_bytes(raw_bytes),
        "declared_source_hash": declared_hash,
        "explicit_source_id": str(explicit_sid).strip() if explicit_sid else None,
        "doi": doi,
        "title": str(title).strip() if title else None,
        "authors": authors,
        "year": str(year).strip() if year else None,
        "license": str(license_val).strip() if license_val else None,
        "has_authentic_pdf_pages": False,
        "paragraphs": paragraphs,
    }


def parse_markdown_or_text_file(path: Path) -> dict[str, Any]:
    raw_bytes = path.read_bytes()
    text = raw_bytes.decode("utf-8-sig")
    lines = text.splitlines()
    title: str | None = None
    doi: str | None = None
    sec_title = "Body"
    sec_idx = 0
    p_idx = 0
    paragraphs: list[dict[str, Any]] = []
    buf: list[str] = []

    def flush_buf() -> None:
        nonlocal p_idx
        joined = normalize_ws(" ".join(buf))
        buf.clear()
        if not joined:
            return
        p_idx += 1
        pid = f"sec{sec_idx}-p{p_idx}" if sec_idx > 0 else f"p{p_idx}"
        paragraphs.append(
            {
                "paragraph_id": pid,
                "section_id": f"sec{sec_idx}" if sec_idx > 0 else "body",
                "section_title": sec_title,
                "text": joined,
                "pdf_page": None,
            }
        )

    for line in lines:
        s = line.strip()
        if not doi:
            m_doi = re.search(r"\b(10\.\d{4,9}/[-._;()/:A-Z0-9]+)\b", s, flags=re.IGNORECASE)
            if m_doi:
                doi = normalize_doi(m_doi.group(1))
        if s.startswith("#"):
            flush_buf()
            heading = s.lstrip("#").strip()
            if not title and line.startswith("# "):
                title = heading
            else:
                sec_idx += 1
                p_idx = 0
                sec_title = heading
        elif not s:
            flush_buf()
        else:
            buf.append(s)
    flush_buf()

    return {
        "file": path.name,
        "format": "markdown_or_text",
        "sha256": sha256_bytes(raw_bytes),
        "explicit_source_id": None,
        "doi": doi,
        "title": title,
        "authors": [],
        "year": None,
        "license": None,
        "has_authentic_pdf_pages": False,
        "paragraphs": paragraphs,
    }


def parse_pdf_file(path: Path) -> dict[str, Any]:
    """Optional authentic PDF fallback (records actual physical pdf_page integers)."""
    raw_bytes = path.read_bytes()
    paragraphs: list[dict[str, Any]] = []
    backend = None
    title: str | None = None
    doi: str | None = None

    def _pdf_error_result(exc: Exception) -> dict[str, Any]:
        return {
            "file": path.name,
            "format": "pdf_unparsed",
            "sha256": sha256_bytes(raw_bytes),
            "explicit_source_id": None,
            "doi": None,
            "title": None,
            "authors": [],
            "year": None,
            "license": None,
            "has_authentic_pdf_pages": True,
            "parse_error": f"{type(exc).__name__}: {exc}",
            "paragraphs": [],
        }

    try:
        import fitz  # type: ignore

        try:
            doc = fitz.open(str(path))
            backend = "pymupdf_fitz"
            meta = doc.metadata or {}
            if meta.get("title"):
                title = normalize_ws(str(meta["title"])) or None
            for page_idx in range(len(doc)):
                page_no = page_idx + 1
                blocks = doc[page_idx].get_text("blocks")
                p_counter = 0
                for b in blocks:
                    if len(b) >= 5 and (len(b) < 7 or b[6] == 0):
                        txt = normalize_ws(str(b[4]))
                        if len(txt) < 25:
                            continue
                        if not doi:
                            m = re.search(r"\b(10\.\d{4,9}/[-._;()/:A-Z0-9]+)\b", txt, flags=re.IGNORECASE)
                            if m:
                                doi = normalize_doi(m.group(1))
                        p_counter += 1
                        paragraphs.append(
                            {
                                "paragraph_id": f"pdf-p{page_no}-b{p_counter}",
                                "section_id": f"page-{page_no}",
                                "section_title": f"PDF Page {page_no}",
                                "text": txt,
                                "pdf_page": page_no,
                            }
                        )
            doc.close()
        except Exception as exc:
            return _pdf_error_result(exc)
    except ImportError:
        try:
            from pypdf import PdfReader  # type: ignore

            reader = PdfReader(str(path))
            backend = "pypdf"
            for page_idx, page in enumerate(reader.pages):
                page_no = page_idx + 1
                raw_txt = page.extract_text() or ""
                chunks = [normalize_ws(c) for c in re.split(r"\n\s*\n", raw_txt) if len(normalize_ws(c)) >= 25]
                if not chunks and len(normalize_ws(raw_txt)) >= 25:
                    chunks = [normalize_ws(raw_txt)]
                for p_counter, txt in enumerate(chunks, start=1):
                    if not doi:
                        m = re.search(r"\b(10\.\d{4,9}/[-._;()/:A-Z0-9]+)\b", txt, flags=re.IGNORECASE)
                        if m:
                            doi = normalize_doi(m.group(1))
                    paragraphs.append(
                        {
                            "paragraph_id": f"pdf-p{page_no}-b{p_counter}",
                            "section_id": f"page-{page_no}",
                            "section_title": f"PDF Page {page_no}",
                            "text": txt,
                            "pdf_page": page_no,
                        }
                    )
        except Exception as exc:
            return _pdf_error_result(exc)
    except Exception as exc:
        return {
            "file": path.name,
            "format": "pdf_unparsed",
            "sha256": sha256_bytes(raw_bytes),
            "explicit_source_id": None,
            "doi": None,
            "title": None,
            "authors": [],
            "year": None,
            "license": None,
            "has_authentic_pdf_pages": True,
            "parse_error": f"{type(exc).__name__}: {exc}",
            "paragraphs": [],
        }

    return {
        "file": path.name,
        "format": f"pdf ({backend})",
        "sha256": sha256_bytes(raw_bytes),
        "explicit_source_id": None,
        "doi": doi,
        "title": title,
        "authors": [],
        "year": None,
        "license": None,
        "has_authentic_pdf_pages": True,
        "paragraphs": paragraphs,
    }


def parse_manifest(manifest_path: Path) -> list[dict[str, Any]]:
    raw = loads_strict_json(manifest_path.read_text(encoding="utf-8-sig"))
    entries_raw: list[Any] = []
    if isinstance(raw, list):
        entries_raw = raw
    elif isinstance(raw, dict):
        for key in ("papers", "sources", "documents", "materials", "entries", "corpus", "items"):
            if isinstance(raw.get(key), list):
                entries_raw = raw[key]
                break
            if isinstance(raw.get(key), dict):
                for sid, val in raw[key].items():
                    if isinstance(val, dict):
                        entries_raw.append({"source_id": sid, **val})
                break
        if not entries_raw:
            # Maybe dict directly keyed by source_id or role ("primary": {...}, "secondary": {...})
            for sid, val in raw.items():
                if isinstance(val, dict) and any(k in val for k in ("doi", "title", "source_id", "authors", "source_hash", "files", "file")):
                    entries_raw.append({"source_id": val.get("source_id") or sid, "role_hint": sid, **val})

    parsed: list[dict[str, Any]] = []
    for idx, item in enumerate(entries_raw, start=1):
        if not isinstance(item, dict):
            continue
        sid = str(
            item.get("source_id")
            or item.get("id")
            or item.get("paper_id")
            or item.get("doc_id")
            or f"paper-{idx}"
        ).strip()
        role = str(item.get("role") or item.get("role_hint") or "").lower().strip()
        if role not in {"primary", "secondary"}:
            if "primary" in sid.lower() or idx == 1:
                role = "primary" if idx == 1 and not any(p["role"] == "primary" for p in parsed) else "additional"
            if "secondary" in sid.lower() or (idx == 2 and not any(p["role"] == "secondary" for p in parsed)):
                role = "secondary"

        bound_files: list[str] = []
        for fkey in ("files", "paths", "artifacts", "views"):
            fval = item.get(fkey)
            if isinstance(fval, list):
                for f in fval:
                    if isinstance(f, str):
                        bound_files.append(Path(f).name)
                    elif isinstance(f, dict) and (f.get("path") or f.get("file") or f.get("name")):
                        bound_files.append(Path(str(f.get("path") or f.get("file") or f.get("name"))).name)
            elif isinstance(fval, dict):
                for f in fval.values():
                    if isinstance(f, str):
                        bound_files.append(Path(f).name)
        for single_key in ("file", "path", "material_file", "json_file", "xml_file", "publisher_xml"):
            if isinstance(item.get(single_key), str):
                bound_files.append(Path(item[single_key]).name)

        hashes: list[str] = []
        for hkey in ("source_hash", "sha256", "content_hash", "hash"):
            if isinstance(item.get(hkey), str) and item[hkey].strip():
                hashes.append(item[hkey].strip())
        if isinstance(item.get("hashes"), dict):
            for hv in item["hashes"].values():
                if isinstance(hv, str) and hv.strip():
                    hashes.append(hv.strip())

        parsed.append(
            {
                "source_id": sid,
                "role": role or "additional",
                "doi": normalize_doi(item.get("doi")),
                "title": str(item.get("title")).strip() if item.get("title") else None,
                "authors": normalize_authors(item.get("authors")),
                "year": str(item.get("year")).strip() if item.get("year") else None,
                "venue": str(item.get("venue") or item.get("journal") or "").strip() or None,
                "license": str(item.get("license")).strip() if item.get("license") else None,
                "source_hash": hashes[0] if hashes else None,
                "all_hashes": hashes,
                "bound_files": list(dict.fromkeys(bound_files)),
            }
        )
    return parsed


def infer_role_from_filename(filename: str) -> str | None:
    low = filename.lower()
    if low.startswith("primary") or "primary-" in low or "_primary" in low:
        return "primary"
    if low.startswith("secondary") or "secondary-" in low or "_secondary" in low:
        return "secondary"
    return None


def ingest_directory(input_dir: Path, case_json_path: Path | None = None) -> dict[str, Any]:
    boundaries: list[dict[str, Any]] = []
    dedup_records: list[dict[str, Any]] = []

    # 1. Load optional case.json and isolate root metadata (ONLY allowed for primary!)
    resolved_case_path = case_json_path if case_json_path and case_json_path.exists() else (input_dir / "case.json")
    case_data: dict[str, Any] = {}
    root_case_metadata: dict[str, Any] = {
        "present": False,
        "scope": "primary_only_strictly_forbidden_on_secondary",
        "doi": None,
        "title": None,
        "authors": [],
    }
    if resolved_case_path.exists():
        loaded_case, ok_case = load_json_safe(resolved_case_path, boundaries, "invalid_case_json", severity="high")
        if ok_case and isinstance(loaded_case, dict):
            case_data = loaded_case
            c_meta = case_data.get("metadata") if isinstance(case_data.get("metadata"), dict) else {}
            r_doi = normalize_doi(case_data.get("doi") or c_meta.get("doi"))
            r_title = case_data.get("title") or c_meta.get("title")
            r_authors = normalize_authors(case_data.get("authors") or c_meta.get("authors"))
            if r_doi or r_title or r_authors:
                root_case_metadata = {
                    "present": True,
                    "scope": "primary_only_strictly_forbidden_on_secondary",
                    "doi": r_doi,
                    "title": str(r_title).strip() if r_title else None,
                    "authors": r_authors,
                }
        elif ok_case and loaded_case is not None:
            boundaries.append(
                {
                    "type": "invalid_case_json",
                    "severity": "high",
                    "file": resolved_case_path.name,
                    "detail": f"{resolved_case_path.name} must be a JSON object, got {type(loaded_case).__name__}.",
                }
            )

    # 2. Load corpus-manifest.json if present
    manifest_path = input_dir / "corpus-manifest.json"
    if not manifest_path.exists() and (input_dir / "manifest.json").exists():
        manifest_path = input_dir / "manifest.json"

    manifest_entries: list[dict[str, Any]] = []
    if manifest_path.exists():
        try:
            manifest_entries = parse_manifest(manifest_path)
        except (OSError, UnicodeDecodeError, ValueError, json.JSONDecodeError) as exc:
            boundaries.append(
                {
                    "type": "invalid_manifest_json",
                    "severity": "high",
                    "file": manifest_path.name,
                    "detail": f"Failed to parse {manifest_path.name}: {type(exc).__name__}: {exc}",
                }
            )
    else:
        boundaries.append(
            {
                "type": "missing_corpus_manifest",
                "severity": "low",
                "detail": "No corpus-manifest.json found; paper metadata and view grouping inferred from individual files.",
            }
        )

    # Canonical sources dictionary keyed by source_id
    sources: dict[str, dict[str, Any]] = {}
    for entry in manifest_entries:
        sid = entry["source_id"]
        sources[sid] = {
            "source_id": sid,
            "role": entry["role"],
            "doi": entry["doi"],
            "title": entry["title"],
            "authors": entry["authors"],
            "year": entry["year"],
            "venue": entry["venue"],
            "license": entry["license"],
            "source_hash": entry["source_hash"],
            "all_hashes": list(entry["all_hashes"]),
            "bound_files": list(entry["bound_files"]),
            "has_authentic_pdf_pages": False,
            "metadata_origin": "corpus-manifest.json",
            "alternate_views": [],
            "alias_ids": [sid, entry["role"]] if entry["role"] in {"primary", "secondary"} else [sid],
            "paragraphs_by_id": {},
            "paragraph_order": [],
        }

    def match_canonical_source(parsed_view: dict[str, Any]) -> str | None:
        fname = parsed_view["file"]
        fstem = Path(fname).stem
        v_sid = parsed_view.get("explicit_source_id")
        v_doi = normalize_doi(parsed_view.get("doi"))
        v_hash = parsed_view.get("sha256")
        v_decl_hash = parsed_view.get("declared_source_hash")
        v_tkey = normalize_title_key(parsed_view.get("title"))
        v_role = infer_role_from_filename(fname)

        # 1) Explicit source_id match
        if v_sid and v_sid in sources:
            return v_sid
        # 2) Bound filename in manifest
        for sid, s in sources.items():
            if fname in s["bound_files"]:
                return sid
        # 3) Hash match
        for sid, s in sources.items():
            known_hashes = set(s["all_hashes"])
            if v_hash in known_hashes or (v_decl_hash and v_decl_hash in known_hashes):
                return sid
        # 4) DOI match
        if v_doi:
            for sid, s in sources.items():
                if s["doi"] and normalize_doi(s["doi"]) == v_doi:
                    return sid
        # 5) Title match
        if v_tkey:
            for sid, s in sources.items():
                if s["title"] and normalize_title_key(s["title"]) == v_tkey:
                    return sid
        # 6) Role match (e.g. secondary-publisher.xml -> secondary source)
        if v_role:
            role_matches = [sid for sid, s in sources.items() if s["role"] == v_role]
            if len(role_matches) == 1:
                return role_matches[0]
        # 7) Stem alias match
        for sid, s in sources.items():
            if fstem in s["alias_ids"]:
                return sid
        return None

    # 3. Discover candidate corpus files recursively (skipping hidden dirs, skill/output artifacts, and instruction files)
    manifest_bound_names = {fname for s in sources.values() for fname in s["bound_files"]}
    all_files = sorted(
        [
            p
            for p in input_dir.rglob("*")
            if p.is_file()
            and not any(part.startswith(".") or part == "__pycache__" for part in p.relative_to(input_dir).parts)
        ],
        key=lambda p: p.relative_to(input_dir).as_posix().lower(),
    )
    specific_files: list[Path] = []
    xml_files: list[Path] = []
    combined_index_files: list[Path] = []

    for f in all_files:
        low = f.name.lower()
        if low in IGNORED_JSON_NAMES or low in IGNORED_MD_NAMES:
            continue
        if low.startswith("kg_") or low.endswith("_report.md") or low.endswith(".graphml") or low.endswith(".pyc"):
            continue
        if manifest_bound_names and f.suffix.lower() in {".md", ".txt"} and not low.endswith(".xml.txt") and f.name not in manifest_bound_names:
            boundaries.append(
                {
                    "type": "ignored_unlisted_text_file",
                    "severity": "low",
                    "file": f.relative_to(input_dir).as_posix(),
                    "detail": "Ignored unlisted .md/.txt file because corpus-manifest.json explicitly declares corpus files.",
                }
            )
            continue
        if low == "material.json":
            combined_index_files.append(f)
        elif f.suffix.lower() == ".xml" or low.endswith(".xml.txt"):
            xml_files.append(f)
        elif f.suffix.lower() in {".json", ".md", ".txt", ".pdf"}:
            specific_files.append(f)

    ordered_files = specific_files + xml_files + combined_index_files

    def register_or_merge_view(sid: str, view: dict[str, Any], paras: list[dict[str, Any]], view_note: str = "") -> None:
        src = sources[sid]
        fname = view["file"]
        fstem = Path(fname).stem
        for alias in (fname, fstem, view.get("explicit_source_id")):
            if alias and alias not in src["alias_ids"]:
                src["alias_ids"].append(alias)

        if view.get("has_authentic_pdf_pages") is True:
            src["has_authentic_pdf_pages"] = True
        if view.get("sha256") and view["sha256"] not in src["all_hashes"]:
            src["all_hashes"].append(view["sha256"])
        if not src["source_hash"]:
            src["source_hash"] = view.get("declared_source_hash") or view.get("sha256")

        # Fill missing metadata from THIS paper's own file view only (NEVER from root case.json for non-primary!)
        if not src["doi"] and view.get("doi"):
            src["doi"] = view["doi"]
        if not src["title"] and view.get("title"):
            src["title"] = view["title"]
        if not src["authors"] and view.get("authors"):
            src["authors"] = view["authors"]
        if not src["year"] and view.get("year"):
            src["year"] = view["year"]
        if not src["license"] and view.get("license"):
            src["license"] = view["license"]

        existing_view_files = [v["file"] for v in src["alternate_views"]]
        if existing_view_files and fname not in existing_view_files:
            dedup_records.append(
                {
                    "canonical_source_id": sid,
                    "primary_view": existing_view_files[0],
                    "merged_alternate_view": fname,
                    "format": view["format"],
                    "reason": view_note or "Matched same paper by manifest/DOI/hash/title/role; unified as single source_id.",
                }
            )
        if fname not in existing_view_files:
            src["alternate_views"].append(
                {
                    "file": fname,
                    "format": view["format"],
                    "sha256": view.get("sha256"),
                    "paragraph_count": len(paras),
                    "note": view_note or None,
                }
            )

        for p in paras:
            pid = p["paragraph_id"]
            pdf_page = p.get("pdf_page") if src["has_authentic_pdf_pages"] else None
            if pid not in src["paragraphs_by_id"]:
                src["paragraphs_by_id"][pid] = {
                    "paragraph_id": pid,
                    "section_id": p.get("section_id"),
                    "section_title": p.get("section_title"),
                    "text": p["text"],
                    "xml_linear_text": p.get("xml_linear_text"),
                    "xml_rich_text": p.get("xml_rich_text"),
                    "has_inline_formula_or_sub_sup": bool(p.get("has_inline_formula_or_sub_sup", False)),
                    "pdf_page": pdf_page,
                    "views_present": [fname],
                }
                src["paragraph_order"].append(pid)
            else:
                cur = src["paragraphs_by_id"][pid]
                if fname not in cur["views_present"]:
                    cur["views_present"].append(fname)
                if not cur.get("section_title") and p.get("section_title"):
                    cur["section_title"] = p["section_title"]
                if not cur.get("section_id") and p.get("section_id"):
                    cur["section_id"] = p["section_id"]
                if p.get("xml_rich_text"):
                    cur["xml_rich_text"] = p["xml_rich_text"]
                    cur["xml_linear_text"] = p.get("xml_linear_text") or p["text"]
                    cur["has_inline_formula_or_sub_sup"] = bool(
                        cur.get("has_inline_formula_or_sub_sup") or p.get("has_inline_formula_or_sub_sup")
                    )

    for fpath in ordered_files:
        ext = fpath.suffix.lower()
        low_name = fpath.name.lower()
        try:
            if ext == ".xml" or low_name.endswith(".xml.txt"):
                parsed_view = parse_jats_xml(fpath)
            elif ext == ".json":
                parsed_view = parse_material_json_file(fpath)
            elif ext in {".md", ".txt"}:
                parsed_view = parse_markdown_or_text_file(fpath)
            elif ext == ".pdf":
                parsed_view = parse_pdf_file(fpath)
            else:
                continue
        except Exception as exc:
            boundaries.append(
                {
                    "type": "file_parse_failure",
                    "severity": "high",
                    "file": fpath.relative_to(input_dir).as_posix(),
                    "detail": f"Failed to parse {fpath.name}: {type(exc).__name__}: {exc}",
                }
            )
            continue

        if parsed_view.get("parse_error"):
            boundaries.append(
                {
                    "type": "pdf_parse_error",
                    "severity": "high",
                    "file": fpath.name,
                    "detail": parsed_view["parse_error"],
                }
            )

        # Special handling for combined `material.json` (summary index of two papers' paragraphs)
        if low_name == "material.json":
            routed_groups: dict[str, list[dict[str, Any]]] = {}
            unrouted: list[dict[str, Any]] = []
            for p in parsed_view["paragraphs"]:
                hint = p.get("source_id_hint")
                doi_hint = p.get("doi_hint")
                target_sid: str | None = None
                if hint:
                    for sid, s in sources.items():
                        if hint == sid or hint in s["alias_ids"] or hint.lower() == s["role"]:
                            target_sid = sid
                            break
                if not target_sid and doi_hint:
                    for sid, s in sources.items():
                        if s["doi"] and normalize_doi(s["doi"]) == doi_hint:
                            target_sid = sid
                            break
                if not target_sid:
                    # Match by exact paragraph_id + text overlap against already ingested sources
                    for sid, s in sources.items():
                        existing_p = s["paragraphs_by_id"].get(p["paragraph_id"])
                        if existing_p and existing_p["text"][:60] == p["text"][:60]:
                            target_sid = sid
                            break
                if target_sid:
                    routed_groups.setdefault(target_sid, []).append(p)
                else:
                    unrouted.append(p)

            for target_sid, plist in routed_groups.items():
                register_or_merge_view(
                    target_sid,
                    parsed_view,
                    plist,
                    view_note="Combined summary index (material.json) routed to canonical source_id; not an independent paper.",
                )
            if unrouted and not sources:
                # Single-file fallback if only material.json was supplied without manifest
                fallback_sid = parsed_view.get("explicit_source_id") or "paper-primary"
                sources[fallback_sid] = {
                    "source_id": fallback_sid,
                    "role": "primary",
                    "doi": parsed_view.get("doi"),
                    "title": parsed_view.get("title"),
                    "authors": parsed_view.get("authors") or [],
                    "year": parsed_view.get("year"),
                    "venue": None,
                    "license": parsed_view.get("license"),
                    "source_hash": parsed_view.get("sha256"),
                    "all_hashes": [parsed_view["sha256"]],
                    "bound_files": [fpath.name],
                    "has_authentic_pdf_pages": False,
                    "metadata_origin": fpath.name,
                    "alternate_views": [],
                    "alias_ids": [fallback_sid, "primary"],
                    "paragraphs_by_id": {},
                    "paragraph_order": [],
                }
                register_or_merge_view(fallback_sid, parsed_view, unrouted)
            elif unrouted:
                boundaries.append(
                    {
                        "type": "unrouted_combined_index_paragraphs",
                        "severity": "low",
                        "file": fpath.name,
                        "detail": f"{len(unrouted)} paragraph(s) in material.json lacked source_id hint and did not match existing paragraphs.",
                    }
                )
            continue

        matched_sid = match_canonical_source(parsed_view)
        if not matched_sid:
            inferred_role = infer_role_from_filename(fpath.name)
            if not inferred_role:
                if not any(s["role"] == "primary" for s in sources.values()):
                    inferred_role = "primary"
                elif not any(s["role"] == "secondary" for s in sources.values()):
                    inferred_role = "secondary"
                else:
                    inferred_role = "additional"
            new_sid = (
                parsed_view.get("explicit_source_id")
                or (f"paper-{inferred_role}" if inferred_role in {"primary", "secondary"} else Path(fpath.name).stem)
            )
            if new_sid in sources:
                new_sid = f"{new_sid}-{len(sources) + 1}"
            sources[new_sid] = {
                "source_id": new_sid,
                "role": inferred_role,
                "doi": parsed_view.get("doi"),
                "title": parsed_view.get("title"),
                "authors": parsed_view.get("authors") or [],
                "year": parsed_view.get("year"),
                "venue": None,
                "license": parsed_view.get("license"),
                "source_hash": parsed_view.get("declared_source_hash") or parsed_view.get("sha256"),
                "all_hashes": [h for h in [parsed_view.get("declared_source_hash"), parsed_view.get("sha256")] if h],
                "bound_files": [fpath.name],
                "has_authentic_pdf_pages": bool(parsed_view.get("has_authentic_pdf_pages", False)),
                "metadata_origin": fpath.name,
                "alternate_views": [],
                "alias_ids": [new_sid, Path(fpath.name).stem] + ([inferred_role] if inferred_role in {"primary", "secondary"} else []),
                "paragraphs_by_id": {},
                "paragraph_order": [],
            }
            matched_sid = new_sid

        register_or_merge_view(matched_sid, parsed_view, parsed_view["paragraphs"])

    # 4. Apply root case.json metadata ONLY to primary (if primary is still missing fields),
    # and explicitly audit secondary sources against root metadata bleed!
    for sid, src in sources.items():
        if src["role"] == "primary" and root_case_metadata["present"]:
            if not src["doi"] and root_case_metadata["doi"]:
                src["doi"] = root_case_metadata["doi"]
                src["metadata_origin"] += "+case.json(primary_only)"
            if not src["title"] and root_case_metadata["title"]:
                src["title"] = root_case_metadata["title"]
            if not src["authors"] and root_case_metadata["authors"]:
                src["authors"] = list(root_case_metadata["authors"])
        elif src["role"] != "primary" and root_case_metadata["present"]:
            # Verify manifest/source didn't accidentally duplicate root primary DOI onto secondary
            if (
                src["doi"]
                and root_case_metadata["doi"]
                and normalize_doi(src["doi"]) == normalize_doi(root_case_metadata["doi"])
            ):
                boundaries.append(
                    {
                        "type": "upstream_duplicate_doi_warning",
                        "severity": "high",
                        "source_id": sid,
                        "detail": f"Non-primary source {sid} carries same DOI as root case.json ({src['doi']}). Verify whether upstream input accidentally duplicated primary DOI.",
                    }
                )
            if not src["doi"] and not src["title"]:
                boundaries.append(
                    {
                        "type": "secondary_missing_independent_metadata",
                        "severity": "medium",
                        "source_id": sid,
                        "detail": f"Source {sid} has no independent DOI/title in manifest or header; root case.json metadata was strictly withheld per Reading 15 rule.",
                    }
                )

    # 5. Finalize serializable sources list and alias lookup table
    alias_to_canonical: dict[str, str] = {}
    final_sources: list[dict[str, Any]] = []
    total_paragraphs = 0
    xml_formula_paragraphs = 0

    for sid, src in sources.items():
        ordered_paras = [src["paragraphs_by_id"][pid] for pid in src["paragraph_order"]]
        total_paragraphs += len(ordered_paras)
        for p in ordered_paras:
            if p.get("has_inline_formula_or_sub_sup"):
                xml_formula_paragraphs += 1
        for alias in src["alias_ids"]:
            alias_to_canonical[str(alias)] = sid
            alias_to_canonical[str(alias).lower()] = sid
        for v in src["alternate_views"]:
            alias_to_canonical[v["file"]] = sid
            alias_to_canonical[v["file"].lower()] = sid
            alias_to_canonical[Path(v["file"]).stem.lower()] = sid

        final_sources.append(
            {
                "source_id": sid,
                "role": src["role"],
                "doi": src["doi"],
                "title": src["title"],
                "authors": src["authors"],
                "year": src["year"],
                "venue": src["venue"],
                "license": src["license"],
                "source_hash": src["source_hash"],
                "has_authentic_pdf_pages": src["has_authentic_pdf_pages"],
                "metadata_origin": src["metadata_origin"],
                "alternate_views": src["alternate_views"],
                "alias_ids": src["alias_ids"],
                "paragraph_count": len(ordered_paras),
                "paragraphs": ordered_paras,
            }
        )

    if not final_sources:
        boundaries.append(
            {
                "type": "empty_corpus",
                "severity": "high",
                "detail": f"No valid scientific corpus files found in {input_dir.as_posix()}.",
            }
        )

    cross_paper_overlaps = compute_cross_paper_candidate_overlaps(final_sources)

    return {
        "case_id": case_data.get("case_id") or case_data.get("id") or "local-kg-case",
        "input_dir": input_dir.as_posix(),
        "manifest_used": manifest_path.name if manifest_path.exists() else None,
        "root_case_metadata": root_case_metadata,
        "canonical_source_count": len(final_sources),
        "total_paragraph_count": total_paragraphs,
        "xml_formula_enriched_paragraphs": xml_formula_paragraphs,
        "same_paper_multiformat_dedup_records": dedup_records,
        "cross_paper_candidate_overlaps": cross_paper_overlaps,
        "alias_to_canonical_source_id": alias_to_canonical,
        "sources": final_sources,
        "ingestion_boundaries": boundaries,
    }


OVERLAP_STOPWORDS = {
    "the", "and", "for", "with", "that", "this", "from", "were", "have", "been", "into", "over",
    "under", "between", "using", "used", "based", "high", "low", "also", "such", "more", "most",
    "than", "both", "each", "other", "these", "those", "their", "while", "where", "which", "when",
    "study", "paper", "work", "method", "methods", "results", "result", "data", "analysis",
    "figure", "table", "section", "model", "system", "approach", "experiment", "experimental",
    "performance", "different", "compared", "showed", "shown", "demonstrated", "proposed",
}
NUMERIC_UNIT_SNIPPET_RE = re.compile(
    r"\b\d+(?:\.\d+)?\s*(?:k?v|mv|kv|hz|khz|mhz|mm|cm|um|µm|nm|m/s|mm/s|kpa|mpa|pa|n|mn|g|kg|°c|k|%|ms|s|w|mw)\b",
    re.IGNORECASE,
)
ACRONYM_DEF_RE = re.compile(r"\b([A-Za-z][A-Za-z0-9\- ]{3,45}?)\s*\(([A-Z][A-Z0-9\-]{1,7})\)")


def compute_cross_paper_candidate_overlaps(final_sources: list[dict[str, Any]], max_items: int = 20) -> list[dict[str, Any]]:
    """Deterministically surface candidate shared scientific terms & acronyms appearing in >= 2 distinct papers,
    alongside per-paper paragraph anchors and nearby numeric/condition cues so the agent can separate shared abstract
    concepts from non-mergeable paper-specific instances."""
    if len(final_sources) < 2:
        return []

    term_hits: dict[str, dict[str, dict[str, Any]]] = {}
    acronym_map: dict[str, set[str]] = {}

    for src in final_sources:
        sid = src["source_id"]
        for para in src.get("paragraphs") or []:
            pid = para["paragraph_id"]
            text = para.get("text") or ""
            if not text:
                continue
            nums = NUMERIC_UNIT_SNIPPET_RE.findall(text)[:6]

            # 1. Parenthetical acronym definitions: Full Name (ABBR)
            for full_raw, abbr in ACRONYM_DEF_RE.findall(text):
                full_clean = " ".join(full_raw.strip().split()[-4:]).lower()
                if len(full_clean) >= 4:
                    acronym_map.setdefault(abbr, set()).add(full_clean)
                    key = f"{abbr.lower()}::{full_clean}"
                    bucket = term_hits.setdefault(abbr, {}).setdefault(sid, {"surface_forms": set(), "pids": [], "numeric_cues": set()})
                    bucket["surface_forms"].add(f"{full_clean} ({abbr})")
                    if pid not in bucket["pids"]:
                        bucket["pids"].append(pid)
                    bucket["numeric_cues"].update(nums)

            # 2. Significant domain bigrams and unigrams
            tokens = [t.lower() for t in re.findall(r"[A-Za-z][A-Za-z0-9\-]{2,}", text)]
            seen_in_para: set[str] = set()
            for i, tok in enumerate(tokens):
                if tok not in OVERLAP_STOPWORDS and len(tok) >= 5:
                    seen_in_para.add(tok)
                if i + 1 < len(tokens):
                    t2 = tokens[i + 1]
                    if tok not in OVERLAP_STOPWORDS and t2 not in OVERLAP_STOPWORDS and len(tok) >= 3 and len(t2) >= 3:
                        seen_in_para.add(f"{tok} {t2}")

            for cand in seen_in_para:
                bucket = term_hits.setdefault(cand, {}).setdefault(sid, {"surface_forms": set(), "pids": [], "numeric_cues": set()})
                bucket["surface_forms"].add(cand)
                if pid not in bucket["pids"]:
                    bucket["pids"].append(pid)
                bucket["numeric_cues"].update(nums)

    overlaps: list[dict[str, Any]] = []
    for term, by_sid in term_hits.items():
        if len(by_sid) < 2:
            continue
        is_bigram_or_abbr = (" " in term) or term.isupper()
        total_pids = sum(len(v["pids"]) for v in by_sid.values())
        per_paper_nums = [sorted(v["numeric_cues"]) for v in by_sid.values()]
        divergent_nums = len({tuple(x) for x in per_paper_nums if x}) >= 2

        score = (3 if is_bigram_or_abbr else 1) * min(total_pids, 8) + (2 if divergent_nums else 0)
        overlaps.append(
            {
                "candidate_term": term,
                "canonical_source_count": len(by_sid),
                "total_paragraph_hits": total_pids,
                "has_divergent_numeric_conditions": divergent_nums,
                "alignment_hint": (
                    "Candidate shared abstract concept — keep paper-specific numeric conditions/instances separate in non_merged_boundaries!"
                    if divergent_nums
                    else "Candidate shared domain term across papers — verify semantic equivalence before merging."
                ),
                "per_paper_anchors": {
                    sid: {
                        "paragraph_ids": info["pids"][:5],
                        "surface_forms": sorted(info["surface_forms"])[:4],
                        "nearby_numeric_cues": sorted(info["numeric_cues"])[:5],
                    }
                    for sid, info in by_sid.items()
                },
                "_score": score,
            }
        )

    # Prefer bigrams/acronyms over subsumed unigrams
    overlaps.sort(key=lambda x: (-x["_score"], -x["total_paragraph_hits"], x["candidate_term"]))
    selected: list[dict[str, Any]] = []
    chosen_terms: list[str] = []
    for item in overlaps:
        t = item["candidate_term"]
        if " " not in t and not t.isupper() and any(t in ct for ct in chosen_terms):
            continue
        item.pop("_score", None)
        selected.append(item)
        chosen_terms.append(t)
        if len(selected) >= max_items:
            break
    return selected


def render_corpus_summary_md(corpus: dict[str, Any]) -> str:
    lines = [
        "# Corpus Ingestion & Metadata Isolation Summary",
        "",
        f"- **Case ID**: `{corpus['case_id']}`",
        f"- **Manifest Used**: `{corpus['manifest_used'] or 'None (inferred from headers)'}`",
        f"- **Canonical Distinct Papers (`source_id`)**: `{corpus['canonical_source_count']}`",
        f"- **Total Indexed Paragraphs**: `{corpus['total_paragraph_count']}`",
        f"- **JATS XML Formula/Subscript-Enriched Paragraphs**: `{corpus['xml_formula_enriched_paragraphs']}`",
        "",
        "## 1. Isolated Per-Paper Metadata",
        "",
        "| `source_id` | Role | DOI | Title | Authors | Authentic PDF Pages? | Views Unified | Paragraphs |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for s in corpus["sources"]:
        views_str = ", ".join(f"`{v['file']}`" for v in s["alternate_views"])
        authors_str = ", ".join(s["authors"][:3]) + (" et al." if len(s["authors"]) > 3 else "")
        lines.append(
            f"| `{s['source_id']}` | `{s['role']}` | `{s['doi'] or 'N/A'}` | {s['title'] or 'N/A'} | {authors_str or 'N/A'} | `{s['has_authentic_pdf_pages']}` | {views_str} | {s['paragraph_count']} |"
        )

    if corpus["same_paper_multiformat_dedup_records"]:
        lines.extend(
            [
                "",
                "## 2. Multi-Format Same-Paper View Deduplication (Not Cross-Paper!)",
                "",
            ]
        )
        for d in corpus["same_paper_multiformat_dedup_records"]:
            lines.append(
                f"- **`{d['canonical_source_id']}`**: unified `{d['merged_alternate_view']}` (`{d['format']}`) with `{d['primary_view']}` — {d['reason']}"
            )

    if corpus.get("cross_paper_candidate_overlaps"):
        lines.extend(
            [
                "",
                "## 2.5 Cross-Paper Candidate Alignment & Boundary Signals (Pre-Computed)",
                "",
                "> **Candidate Only (Lexical Heuristic)**: Term overlaps and nearby numeric cues below are lexical prompts only — always verify semantic equivalence and experimental conditions against the actual source paragraphs before merging or separating.",
                "",
                "| Candidate Term | Papers | Divergent Numeric Conditions? | Per-Paper Anchors (`source_id: pids`) |",
                "|---|---:|---|---|",
            ]
        )
        for ov in corpus["cross_paper_candidate_overlaps"][:12]:
            anc = "; ".join(
                f"`{sid}`: {', '.join(info['paragraph_ids'][:3])}"
                + (f" [{', '.join(info['nearby_numeric_cues'][:2])}]" if info["nearby_numeric_cues"] else "")
                for sid, info in ov["per_paper_anchors"].items()
            )
            lines.append(
                f"| `{ov['candidate_term']}` | {ov['canonical_source_count']} | `{ov['has_divergent_numeric_conditions']}` | {anc} |"
            )

    lines.extend(["", "## 3. Paragraph Provenance Index Preview", ""])
    for s in corpus["sources"]:
        lines.append(f"### `{s['source_id']}` ({s['title'] or 'Untitled'})")
        for p in s["paragraphs"][:20]:
            page_tag = f"pdf_page={p['pdf_page']}" if p["pdf_page"] is not None else "pdf_page=null (JATS anchor)"
            xml_tag = " [XML formula/sub/sup available]" if p.get("has_inline_formula_or_sub_sup") else ""
            snippet = p["text"][:140] + ("..." if len(p["text"]) > 140 else "")
            lines.append(f"- **`{p['paragraph_id']}`** (`{p.get('section_title') or 'Body'}`, `{page_tag}`){xml_tag}: {snippet}")
        if len(s["paragraphs"]) > 20:
            lines.append(f"- *(... {len(s['paragraphs']) - 20} additional paragraphs indexed in `corpus_index.json`)*")
        lines.append("")

    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description="Ingest multi-paper / revised Harbor two-paper JATS corpus.")
    parser.add_argument("--input-dir", required=True, help="Directory containing corpus-manifest.json, *-material.json, *.xml, or papers.")
    parser.add_argument("--case-json", default=None, help="Optional explicit path to case.json.")
    parser.add_argument("--out", required=True, help="Output path for corpus_index.json.")
    parser.add_argument("--out-md", default=None, help="Optional output path for corpus_summary.md.")
    args = parser.parse_args()

    in_dir = Path(args.input_dir)
    if not in_dir.exists() or not in_dir.is_dir():
        print(json.dumps({"status": "error", "message": f"Input directory not found: {in_dir}"}, ensure_ascii=False), file=sys.stderr)
        return 2

    case_p = Path(args.case_json) if args.case_json else None
    corpus = ingest_directory(in_dir, case_json_path=case_p)

    out_path = Path(args.out)
    dump_strict_json(out_path, corpus)

    if args.out_md:
        write_text_lf(args.out_md, render_corpus_summary_md(corpus))

    print(
        json.dumps(
            {
                "status": "ok" if corpus["canonical_source_count"] > 0 else "empty",
                "out": out_path.as_posix(),
                "canonical_source_count": corpus["canonical_source_count"],
                "sources": [
                    {
                        "source_id": s["source_id"],
                        "role": s["role"],
                        "doi": s["doi"],
                        "paragraph_count": s["paragraph_count"],
                        "has_authentic_pdf_pages": s["has_authentic_pdf_pages"],
                        "views": [v["file"] for v in s["alternate_views"]],
                    }
                    for s in corpus["sources"]
                ],
                "deduped_views": len(corpus["same_paper_multiformat_dedup_records"]),
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    has_fatal_input_boundary = any(
        b.get("type") in {"invalid_case_json", "invalid_manifest_json", "empty_corpus"}
        for b in corpus.get("ingestion_boundaries", [])
    )
    has_usable_paragraphs = corpus["total_paragraph_count"] > 0
    return 0 if (corpus["canonical_source_count"] > 0 and has_usable_paragraphs and not any(
        b.get("type") in {"invalid_case_json", "invalid_manifest_json"} for b in corpus.get("ingestion_boundaries", [])
    )) else 1


if __name__ == "__main__":
    sys.exit(main())
