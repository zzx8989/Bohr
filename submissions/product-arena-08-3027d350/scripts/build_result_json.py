#!/usr/bin/env python3
"""Assemble `/app/output/result.json` compliant with Harbor runtime contract for Reading 01."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any


def load_json_optional(path: str | None) -> dict[str, Any]:
    if not path:
        return {}
    p = Path(path)
    if not p.exists():
        return {}
    return json.loads(p.read_text(encoding="utf-8-sig"))


def existing_posix(path: str | None) -> str | None:
    if not path:
        return None
    p = Path(path)
    return p.as_posix() if p.exists() else None


def populate_output_contract(contract: Any, pool: dict[str, Any], summary_text: str) -> dict[str, Any]:
    populated: dict[str, Any] = {}
    if isinstance(contract, dict):
        props = contract.get("properties") if isinstance(contract.get("properties"), dict) else contract
        for key, spec in props.items():
            if key in pool:
                populated[key] = pool[key]
            elif isinstance(spec, dict) and spec.get("type") == "array":
                populated[key] = []
            elif isinstance(spec, dict) and spec.get("type") == "object":
                populated[key] = {}
            elif isinstance(spec, dict) and spec.get("type") == "string":
                populated[key] = summary_text
            elif isinstance(spec, dict):
                populated[key] = dict(spec) if "type" not in spec else {}
            elif isinstance(spec, list):
                populated[key] = list(spec)
            else:
                populated[key] = summary_text
    elif isinstance(contract, list):
        for key in contract:
            if isinstance(key, str):
                populated[key] = pool.get(key, summary_text)
    return populated


def main() -> int:
    parser = argparse.ArgumentParser(description="Build Harbor-compliant result.json for PDF parsing.")
    parser.add_argument("--case-json", default=None, help="Optional path to /input/case.json.")
    parser.add_argument("--parsed", required=True, help="Path to parsed_document.json.")
    parser.add_argument("--parsed-md", default=None, help="Optional path to parsed_document.md.")
    parser.add_argument("--audit", default=None, help="Optional path to audit_report.json.")
    parser.add_argument("--overrides-json", default=None, help="Optional JSON overrides.")
    parser.add_argument("--out", default="result.json", help="Output path for result.json.")
    parser.add_argument(
        "--status",
        choices=["completed", "partial", "failed"],
        default=None,
        help="Override honest status; otherwise inferred from parsed_document.json.",
    )
    args = parser.parse_args()

    case_data = load_json_optional(args.case_json)
    parsed_doc = load_json_optional(args.parsed)
    audit_data = load_json_optional(args.audit)
    overrides = load_json_optional(args.overrides_json)

    case_id = case_data.get("case_id") or case_data.get("id") or "local-case"
    honest_status = args.status or parsed_doc.get("status") or "failed"
    if honest_status not in {"completed", "partial", "failed"}:
        honest_status = "partial"

    md_path = Path(args.parsed_md) if args.parsed_md else None
    boundaries = parsed_doc.get("boundaries_and_uncertainty", [])
    summary_text = (
        f"Parsed '{parsed_doc.get('source_file')}' ({parsed_doc.get('page_count', 0)} pages) via "
        f"backend '{parsed_doc.get('backend')}': {len(parsed_doc.get('sections', []))} sections, "
        f"{len(parsed_doc.get('paragraphs', []))} paragraphs, {len(parsed_doc.get('tables', []))} tables, "
        f"{len(parsed_doc.get('equations', []))} equations, {len(parsed_doc.get('references', []))} references, "
        f"{len(boundaries)} boundary item(s)."
    )

    reading_result = {
        "source_file": parsed_doc.get("source_file"),
        "backend": parsed_doc.get("backend"),
        "metadata": parsed_doc.get("metadata", {}),
        "page_count": parsed_doc.get("page_count", 0),
        "parsed_json_path": Path(args.parsed).as_posix(),
        "parsed_markdown_path": md_path.as_posix() if md_path and md_path.exists() else None,
        "section_count": len(parsed_doc.get("sections", [])),
        "paragraph_count": len(parsed_doc.get("paragraphs", [])),
        "table_count": len(parsed_doc.get("tables", [])),
        "equation_count": len(parsed_doc.get("equations", [])),
        "figure_count": len(parsed_doc.get("figures", [])),
        "reference_count": len(parsed_doc.get("references", [])),
    }
    evidence_and_boundaries = {
        "page_map": parsed_doc.get("page_map", []),
        "boundaries_and_uncertainty": boundaries,
        "repair_stats": parsed_doc.get("repair_stats", {}),
        "encryption": parsed_doc.get("encryption", {}),
    }
    run_status = {
        "status": honest_status,
        "backend": parsed_doc.get("backend"),
        "manual_takeover_needed": any(
            b.get("severity") in {"high", "medium"} for b in boundaries if isinstance(b, dict)
        ),
    }
    artifacts = {
        "parsed_document_json": existing_posix(args.parsed),
        "parsed_document_md": md_path.as_posix() if md_path and md_path.exists() else None,
        "audit_report_json": existing_posix(args.audit),
    }

    md_text = md_path.read_text(encoding="utf-8-sig") if md_path and md_path.exists() else ""
    pool = {
        "case_id": case_id,
        "status": honest_status,
        "summary": summary_text,
        "sources": [{"source_file": parsed_doc.get("source_file"), "backend": parsed_doc.get("backend")}],
        "reading_result": reading_result,
        "metadata": parsed_doc.get("metadata", {}),
        "page_map": parsed_doc.get("page_map", []),
        "sections": parsed_doc.get("sections", []),
        "paragraphs": parsed_doc.get("paragraphs", []),
        "tables": parsed_doc.get("tables", []),
        "equations": parsed_doc.get("equations", []),
        "figures": parsed_doc.get("figures", []),
        "references": parsed_doc.get("references", []),
        "visual_crops": parsed_doc.get("visual_crops", []),
        "markdown": md_text,
        "evidence_and_boundaries": evidence_and_boundaries,
        "uncertainty": {"boundaries_and_uncertainty": boundaries},
        "change_records": [{"stage": "layout_aware_pdf_parse", "repair_stats": parsed_doc.get("repair_stats", {})}],
        "artifacts": artifacts,
        "run_status": run_status,
        "audit_summary": audit_data,
    }

    result = populate_output_contract(case_data.get("output_contract"), pool, summary_text)
    result.update(
        {
            "case_id": case_id,
            "status": honest_status,
            "summary": summary_text,
            "sources": pool["sources"],
            "reading_result": reading_result,
            "evidence_and_boundaries": evidence_and_boundaries,
            "uncertainty": pool["uncertainty"],
            "change_records": pool["change_records"],
            "artifacts": artifacts,
            "run_status": run_status,
            "audit_summary": audit_data,
        }
    )
    if overrides:
        result.update(overrides)

    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")

    print(
        json.dumps(
            {
                "status": "written",
                "out": out_path.as_posix(),
                "case_id": case_id,
                "honest_status": honest_status,
                "boundaries": len(boundaries),
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
