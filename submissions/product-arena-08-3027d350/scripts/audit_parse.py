#!/usr/bin/env python3
"""Audit parsed_document.json against naive baseline PDF text extraction.

Measures real, verifiable gains without fabricating scores:
- Running header/footer/watermark leakage removed
- De-hyphenations, ligature normalizations, PUA symbol recoveries, sub/superscripts
- Mid-sentence floating caption/table interruptions in naive text vs isolated structures
- Structured coverage (sections, paragraphs, text tables, non-text table flags, equations, references)
- Honest boundaries & unparsed regions
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from contract_guard import (  # noqa: E402
    assert_safe_io_paths,
    canonical_json_sha256,
    compute_file_sha256,
    dump_strict_json,
    dump_text_atomic,
    load_strict_json_object,
)

_CAPTION_LINE_RE = re.compile(
    r"^(?:Fig(?:ure)?\.?\s*[SA]?\d+|TABLE\s+(?:[IVXLCDM]+|[SA]?\d+)|Table\s+(?:[IVXLCDM]+|[SA]?\d+)|图\s*[SA]?\d+|表\s*[SA]?\d+)\b"
)
_PUA_RE = re.compile(r"[\ue000-\uf8ff]")
_LIG_RE = re.compile(r"[\ufb00-\ufb06\u00a0]")
_SOFT_HYPHEN_BREAK_RE = re.compile(r"[a-z]{2}-\s*\n\s*[a-z]")


def _iter_block_texts(parsed_doc: dict[str, Any]) -> list[str]:
    """Collect all user-visible text strings across sections, paragraphs, tables, equations, figures, and refs."""
    texts: list[str] = []
    for sec in parsed_doc.get("sections", []):
        if isinstance(sec, dict) and sec.get("title"):
            texts.append(str(sec["title"]))
    for para in parsed_doc.get("paragraphs", []):
        if isinstance(para, dict) and para.get("text"):
            texts.append(str(para["text"]))
    for tab in parsed_doc.get("tables", []):
        if not isinstance(tab, dict):
            continue
        if tab.get("caption"):
            texts.append(str(tab["caption"]))
        for row in tab.get("rows", []):
            if isinstance(row, list):
                for cell in row:
                    if cell:
                        texts.append(str(cell))
    for eq in parsed_doc.get("equations", []):
        if isinstance(eq, dict) and eq.get("text"):
            texts.append(str(eq["text"]))
    for fig in parsed_doc.get("figures", []):
        if isinstance(fig, dict) and fig.get("caption"):
            texts.append(str(fig["caption"]))
    for ref in parsed_doc.get("references", []):
        if isinstance(ref, dict) and ref.get("text"):
            texts.append(str(ref["text"]))
    return texts


def _extract_naive_baseline(pdf_path: Path, password: str = "") -> dict[str, Any]:
    """Run naive page-by-page pypdf extract_text() as a reproducible raw baseline."""
    try:
        import pypdf
    except Exception as exc:
        return {"available": False, "error": f"pypdf unavailable: {exc}"}

    try:
        reader = pypdf.PdfReader(str(pdf_path))
        if reader.is_encrypted:
            reader.decrypt(password)
        page_texts = [p.extract_text() or "" for p in reader.pages]
    except Exception as exc:
        return {"available": False, "error": f"{type(exc).__name__}: {exc}"}

    full_raw = "\n".join(page_texts)
    raw_lines = [ln.strip() for ln in full_raw.splitlines() if ln.strip()]

    pua_chars = len(_PUA_RE.findall(full_raw))
    lig_chars = len(_LIG_RE.findall(full_raw))
    hyphen_breaks = len(re.findall(r"[a-z]{2}-\n[a-z]", full_raw))

    # Count mid-sentence caption interruptions (caption line immediately after line without terminal punctuation)
    mid_sentence_interruptions = 0
    for idx in range(1, len(raw_lines)):
        if _CAPTION_LINE_RE.match(raw_lines[idx]):
            prev = raw_lines[idx - 1]
            if prev and prev[-1] not in ".!?。！？:：":
                mid_sentence_interruptions += 1

    return {
        "available": True,
        "pages": len(page_texts),
        "raw_chars": len(full_raw),
        "raw_lines": len(raw_lines),
        "raw_pua_chars": pua_chars,
        "raw_ligature_or_nbsp_chars": lig_chars,
        "raw_hyphen_linebreaks": hyphen_breaks,
        "mid_sentence_caption_interruptions": mid_sentence_interruptions,
    }


def compute_audit(pdf_path: Path, parsed_doc: dict[str, Any], password: str = "") -> dict[str, Any]:
    """Compute quantitative audit comparing naive baseline vs parsed_document.json."""
    baseline = _extract_naive_baseline(pdf_path, password=password)
    stats = parsed_doc.get("repair_stats", {})
    boundaries = parsed_doc.get("boundaries_and_uncertainty", [])
    tables = parsed_doc.get("tables", [])

    extracted_tables = sum(
        1 for t in tables if t.get("extraction_status") in {"extracted_text_table", "extracted_fitz_table"}
    )
    flagged_non_text_tables = sum(1 for t in tables if t.get("extraction_status") == "unparsed_non_text_table")
    ocr_tables = sum(1 for t in tables if t.get("extraction_status") == "ocr_extracted_table")

    # Scan paragraphs AND all structured blocks for residual PUA, ligatures, soft-hyphens, and caption leaks
    para_texts = [str(p.get("text", "")) for p in parsed_doc.get("paragraphs", []) if isinstance(p, dict)]
    body_text = "\n".join(para_texts)
    all_block_texts = _iter_block_texts(parsed_doc)
    all_text = "\n".join(all_block_texts)

    residual_pua_para = len(_PUA_RE.findall(body_text))
    residual_lig_para = len(_LIG_RE.findall(body_text))
    residual_pua_total = len(_PUA_RE.findall(all_text))
    residual_lig_total = len(_LIG_RE.findall(all_text))
    residual_hyphen_breaks = len(_SOFT_HYPHEN_BREAK_RE.findall(all_text))

    residual_caption_interruptions = 0
    for pt in para_texts:
        lines_pt = [ln.strip() for ln in pt.splitlines() if ln.strip()]
        for idx in range(1, len(lines_pt)):
            if _CAPTION_LINE_RE.match(lines_pt[idx]):
                prev = lines_pt[idx - 1]
                if prev and prev[-1] not in ".!?。！？:：":
                    residual_caption_interruptions += 1
        if re.search(r"[^\.\!\?。！？:\n]\s+(?:Fig(?:ure)?\.?\s*[SA]?\d+|TABLE\s+(?:[IVXLCDM]+|[SA]?\d+))\b", pt):
            residual_caption_interruptions += 1

    # Verify source PDF identity & SHA-256 binding
    actual_pdf_sha256: str | None = None
    try:
        actual_pdf_sha256 = compute_file_sha256(pdf_path)
    except Exception:
        actual_pdf_sha256 = None
    parsed_source_sha256 = parsed_doc.get("source_sha256")
    parsed_source_file = parsed_doc.get("source_file")
    source_pdf_verified = (
        actual_pdf_sha256 is not None
        and isinstance(parsed_source_sha256, str)
        and len(parsed_source_sha256) == 64
        and parsed_source_sha256 == actual_pdf_sha256
    )
    if not source_pdf_verified:
        boundaries = list(boundaries)
        boundaries.append(
            {
                "kind": "source_pdf_mismatch",
                "severity": "high",
                "detail": (
                    f"Source PDF '{pdf_path.name}' SHA-256 ({str(actual_pdf_sha256)[:12]}) does not match "
                    f"parsed_document.json source_sha256 ({str(parsed_source_sha256)[:12]} / {parsed_source_file})."
                ),
            }
        )

    status = parsed_doc.get("status", "failed")
    page_count = int(parsed_doc.get("page_count") or 0)

    # Check every output block has valid bounded integer pdf_page provenance
    missing_provenance = 0
    for kind in ("sections", "paragraphs", "tables", "equations", "figures", "references"):
        for item in parsed_doc.get(kind, []):
            if not isinstance(item, dict):
                missing_provenance += 1
                continue
            pp = item.get("pdf_page")
            if not isinstance(pp, int) or isinstance(pp, bool) or pp < 1 or (page_count > 0 and pp > page_count):
                missing_provenance += 1
                continue
            ep = item.get("end_pdf_page")
            if ep is not None and (not isinstance(ep, int) or isinstance(ep, bool) or ep < pp or (page_count > 0 and ep > page_count)):
                missing_provenance += 1

    if not source_pdf_verified:
        audit_status = "failed"
    elif status == "completed" and missing_provenance == 0 and page_count > 0:
        audit_status = "pass"
    elif status == "partial" and missing_provenance == 0 and page_count > 0:
        audit_status = "partial_with_boundaries"
    else:
        audit_status = "failed"

    return {
        "source_file": parsed_doc.get("source_file", pdf_path.name),
        "source_pdf_sha256": actual_pdf_sha256,
        "parsed_source_sha256": parsed_source_sha256,
        "source_pdf_verified": source_pdf_verified,
        "parsed_sha256": canonical_json_sha256(parsed_doc),
        "audit_status": audit_status,
        "parser_status": status,
        "backend": parsed_doc.get("backend"),
        "baseline_comparison": baseline,
        "skill_extraction_summary": {
            "page_count": page_count,
            "sections": len(parsed_doc.get("sections", [])),
            "paragraphs": len(parsed_doc.get("paragraphs", [])),
            "tables_total": len(tables),
            "tables_extracted_text": extracted_tables,
            "tables_ocr": ocr_tables,
            "tables_flagged_non_text": flagged_non_text_tables,
            "equations": len(parsed_doc.get("equations", [])),
            "figures": len(parsed_doc.get("figures", [])),
            "references": len(parsed_doc.get("references", [])),
        },
        "quality_improvements": {
            "headers_footers_watermarks_isolated": stats.get("headers_footers_filtered", 0),
            "dehyphenations": stats.get("dehyphenations", 0),
            "pua_symbols_recovered": stats.get("pua_replaced", 0),
            "sub_super_reconstructed": stats.get("sub_super_reconstructed", 0),
            "residual_pua_in_paragraphs": residual_pua_para,
            "residual_pua_total": residual_pua_total,
            "residual_ligatures_in_paragraphs": residual_lig_para,
            "residual_ligatures_total": residual_lig_total,
            "residual_hyphen_linebreaks": residual_hyphen_breaks,
            "residual_caption_interruptions": residual_caption_interruptions,
            "items_missing_page_provenance": missing_provenance,
        },
        "boundaries_and_uncertainty": boundaries,
    }


def render_audit_md(audit: dict[str, Any]) -> str:
    """Render audit_report.md cleanly without hardcoded residual metrics."""
    lines: list[str] = []
    lines.append(f"# PDF Parsing Audit Report: `{audit.get('source_file')}`\n")
    lines.append(
        f"- **Audit Status (Structural & Provenance Check)**: `{audit.get('audit_status')}` | "
        f"**Parser Status**: `{audit.get('parser_status')}` | "
        f"**Backend**: `{audit.get('backend')}` | "
        f"**Source PDF Verified**: `{audit.get('source_pdf_verified')}`\n"
    )

    base = audit.get("baseline_comparison", {})
    sk = audit.get("skill_extraction_summary", {})
    qi = audit.get("quality_improvements", {})

    lines.append("## Baseline (`pypdf` naive) vs Skill Comparison\n")
    lines.append("| Metric | Naive Baseline | Skill Output |")
    lines.append("|---|---:|---:|")
    res_pua = qi.get("residual_pua_total", qi.get("residual_pua_in_paragraphs", 0))
    res_lig = qi.get("residual_ligatures_total", qi.get("residual_ligatures_in_paragraphs", 0))
    res_hy = qi.get("residual_hyphen_linebreaks", 0)
    res_cap = qi.get("residual_caption_interruptions", 0)
    if base.get("available"):
        lines.append(f"| Raw PUA symbol glyphs | {base['raw_pua_chars']} | {res_pua} (recovered: {qi['pua_symbols_recovered']}) |")
        lines.append(f"| Ligatures / NBSP quirks | {base['raw_ligature_or_nbsp_chars']} | {res_lig} |")
        lines.append(f"| Soft-hyphen line breaks | {base['raw_hyphen_linebreaks']} | {res_hy} (rejoined: {qi['dehyphenations']}) |")
        lines.append(f"| Mid-sentence caption interruptions | {base['mid_sentence_caption_interruptions']} | {res_cap} (isolated into typed blocks) |")
    else:
        lines.append(f"| Baseline status | failed (`{base.get('error', '')}`) | `{audit.get('parser_status')}` |")
    lines.append(f"| Running headers/footers/watermarks isolated | 0 | {qi['headers_footers_watermarks_isolated']} |")
    lines.append(f"| Inline sub/superscript reconstructions | 0 | {qi['sub_super_reconstructed']} |")
    lines.append(f"| Structured sections / tables / equations / refs | unstructured | {sk['sections']} / {sk['tables_total']} / {sk['equations']} / {sk['references']} |")
    lines.append("")

    lines.append("## Provenance & Boundary Integrity\n")
    lines.append(f"- Items missing PDF page provenance: `{qi['items_missing_page_provenance']}`")
    lines.append(f"- Extracted text tables: `{sk['tables_extracted_text']}` | Flagged non-text tables: `{sk['tables_flagged_non_text']}` | OCR tables: `{sk['tables_ocr']}`\n")

    if audit.get("boundaries_and_uncertainty"):
        lines.append("### Reported Boundaries & Uncertainties\n")
        for b in audit["boundaries_and_uncertainty"]:
            lines.append(f"- **[{b.get('severity', 'info').upper()}] `{b.get('kind')}`**: {b.get('detail', '')}")
    return "\n".join(lines).strip() + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(description="Audit Skill PDF parse against naive baseline.")
    parser.add_argument("--pdf", required=True, help="Path to original PDF.")
    parser.add_argument("--parsed", required=True, help="Path to parsed_document.json.")
    parser.add_argument("--out-json", required=True, help="Output path for audit_report.json.")
    parser.add_argument("--out-md", default=None, help="Optional output path for audit_report.md.")
    parser.add_argument("--password", default="", help="Optional PDF password.")
    args = parser.parse_args()

    pdf_path = Path(args.pdf)
    parsed_path = Path(args.parsed)
    out_json = Path(args.out_json)
    out_md = Path(args.out_md) if args.out_md else None
    assert_safe_io_paths([pdf_path, parsed_path], [out_json, out_md])

    parsed_doc = load_strict_json_object(parsed_path, label="parsed_document.json")
    audit = compute_audit(pdf_path, parsed_doc, password=args.password)

    dump_strict_json(out_json, audit)
    if out_md is not None:
        dump_text_atomic(out_md, render_audit_md(audit))

    print(json.dumps({"audit_status": audit["audit_status"], "source_file": audit["source_file"]}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
