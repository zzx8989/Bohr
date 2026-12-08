#!/usr/bin/env python3
"""Assemble `/app/output/result.json` compliant with Harbor runtime contract for Reading 10 (Structured Notes)."""

from __future__ import annotations

import sys

sys.dont_write_bytecode = True

import argparse
import json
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
    parser = argparse.ArgumentParser(description="Build Harbor-compliant result.json for structured literature notes.")
    parser.add_argument("--case-json", default=None, help="Optional path to /input/case.json.")
    parser.add_argument("--skeleton", required=True, help="Path to paper_skeleton.json.")
    parser.add_argument("--notes", required=True, help="Path to literature_notes.json.")
    parser.add_argument("--audit", required=True, help="Path to notes_audit.json.")
    parser.add_argument("--notes-md", default=None, help="Optional path to literature_notes.md.")
    parser.add_argument("--jsonl", default=None, help="Optional path to knowledge_units.jsonl.")
    parser.add_argument("--csv", default=None, help="Optional path to comparable_card.csv.")
    parser.add_argument("--audit-md", default=None, help="Optional path to notes_audit.md.")
    parser.add_argument("--overrides-json", default=None, help="Optional JSON overrides.")
    parser.add_argument("--out", default="result.json", help="Output path for result.json.")
    parser.add_argument("--status", choices=["completed", "partial", "failed"], default=None)
    args = parser.parse_args()

    case_data = load_json_optional(args.case_json)
    skel_data = load_json_optional(args.skeleton)
    notes_data = load_json_optional(args.notes)
    audit_data = load_json_optional(args.audit)
    overrides = load_json_optional(args.overrides_json)

    case_id = case_data.get("case_id") or case_data.get("id") or notes_data.get("case_id") or "local-notes-case"
    audit_status = audit_data.get("status", "needs_revision")
    skel_warnings = skel_data.get("skeleton_warnings") or []
    high_skel_warn = any(w.get("severity") == "high" for w in skel_warnings if isinstance(w, dict))

    if args.status:
        honest_status = args.status
    elif skel_data.get("status") == "failed" or not (notes_data.get("section_summaries") or []):
        honest_status = "failed"
    elif audit_status != "pass" or high_skel_warn:
        honest_status = "partial"
    else:
        honest_status = "completed"

    metrics = audit_data.get("metrics") or {}
    unrep = (notes_data.get("paper_card") or {}).get("unreported_items") or []

    artifacts = {
        "literature_notes_json": existing_posix(args.notes),
        "literature_notes_md": existing_posix(args.notes_md),
        "knowledge_units_jsonl": existing_posix(args.jsonl),
        "comparable_card_csv": existing_posix(args.csv),
        "paper_skeleton_json": existing_posix(args.skeleton),
        "notes_audit_json": existing_posix(args.audit),
        "notes_audit_md": existing_posix(args.audit_md),
    }

    summary_text = (
        f"Generated section-aligned structured literature notes for '{skel_data.get('source_file')}' "
        f"({len(notes_data.get('section_summaries') or [])} sections, "
        f"{len(notes_data.get('knowledge_units') or [])} searchable knowledge units, "
        f"{len(unrep)} unreported item(s)). "
        f"SectionCoverage={metrics.get('core_section_coverage_rate', 0)*100:.1f}%, "
        f"AnchorNumericGrounding={metrics.get('anchor_and_numeric_grounding_rate', 0)*100:.1f}%, "
        f"PreconditionBinding={metrics.get('precondition_binding_rate', 1.0)*100:.1f}%."
    )

    reading_result = {
        "paper_metadata": notes_data.get("paper_metadata", {}),
        "paper_card": notes_data.get("paper_card", {}),
        "claim_precondition_matrix": notes_data.get("claim_precondition_matrix", []),
        "section_summaries": notes_data.get("section_summaries", []),
        "knowledge_units": notes_data.get("knowledge_units", []),
        "metrics": metrics,
    }
    evidence_and_boundaries = {
        "page_map": skel_data.get("page_map", []),
        "skeleton_warnings": skel_warnings,
        "unreported_items": unrep,
        "audit_findings": audit_data.get("findings", []),
    }
    uncertainty = {
        "unreported_items": unrep,
        "manual_confirmation_needed": [
            f for f in (audit_data.get("findings") or []) if f.get("severity") in {"error", "warning"}
        ],
        "skeleton_warnings": skel_warnings,
    }
    change_records = [
        {
            "stage": "structure_extraction",
            "backend": skel_data.get("backend"),
            "sections_extracted": len(skel_data.get("sections") or []),
            "paragraphs_anchored": len(skel_data.get("paragraphs") or []),
        },
        {
            "stage": "notes_audit_and_render",
            "audit_status": audit_status,
            "error_count": audit_data.get("error_count", 0),
            "warning_count": audit_data.get("warning_count", 0),
        },
    ]
    run_status = {
        "status": honest_status,
        "audit_status": audit_status,
        "manual_takeover_needed": honest_status != "completed" or len(unrep) > 0,
        "reason": "All native section order, paper card fields, anchor bindings, and numeric checks passed."
        if honest_status == "completed"
        else f"Status is '{honest_status}'; inspect evidence_and_boundaries and audit_findings.",
    }

    pool = {
        "case_id": case_id,
        "status": honest_status,
        "summary": summary_text,
        "sources": [{"source_file": skel_data.get("source_file"), "backend": skel_data.get("backend")}],
        "reading_result": reading_result,
        "notes": reading_result,
        "paper_card": notes_data.get("paper_card", {}),
        "claim_precondition_matrix": notes_data.get("claim_precondition_matrix", []),
        "section_summaries": notes_data.get("section_summaries", []),
        "knowledge_units": notes_data.get("knowledge_units", []),
        "evidence_and_boundaries": evidence_and_boundaries,
        "uncertainty": uncertainty,
        "change_records": change_records,
        "artifacts": artifacts,
        "deliverables": artifacts,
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
            "uncertainty": uncertainty,
            "change_records": change_records,
            "artifacts": artifacts,
            "run_status": run_status,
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
                "knowledge_units": len(notes_data.get("knowledge_units") or []),
                "audit_status": audit_status,
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
