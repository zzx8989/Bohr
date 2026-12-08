#!/usr/bin/env python3
"""Assemble `/app/output/result.json` compliant with Harbor output_contract and task.md.

Preserves and populates original `output_contract` fields from `/input/case.json`
(flat dict, JSON Schema properties, or field list) without leaving null placeholders,
and records honest status, source mappings, conflicts, gaps, and change records.
"""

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
    parser = argparse.ArgumentParser(description="Build structured result.json for Harbor / local runs.")
    parser.add_argument("--case-json", default=None, help="Optional path to /input/case.json.")
    parser.add_argument("--evidence", required=True, help="Path to evidence_inventory.json.")
    parser.add_argument("--audit", required=True, help="Path to audit_report.json.")
    parser.add_argument("--draft", required=True, help="Path to generated editable draft (.md/.tex).")
    parser.add_argument("--audit-md", default=None, help="Optional path to audit_report.md.")
    parser.add_argument("--checklist-md", default=None, help="Optional path to clarification_checklist.md.")
    parser.add_argument("--overrides-json", default=None, help="Optional JSON overrides.")
    parser.add_argument("--out", default="result.json", help="Output path for result.json.")
    parser.add_argument(
        "--status",
        choices=["completed", "partial", "failed"],
        default=None,
        help="Override honest status; otherwise inferred from audit & gaps.",
    )
    args = parser.parse_args()

    case_data = load_json_optional(args.case_json)
    evidence_data = load_json_optional(args.evidence)
    audit_data = load_json_optional(args.audit)
    overrides = load_json_optional(args.overrides_json)
    draft_path = Path(args.draft)
    draft_text = draft_path.read_text(encoding="utf-8-sig") if draft_path.exists() else ""

    case_id = case_data.get("case_id") or case_data.get("id") or "local-case"
    gaps = evidence_data.get("gaps", [])
    conflicts = evidence_data.get("conflicts", [])
    ev_items = evidence_data.get("evidence_items", [])
    primary_ev = [
        {
            "id": item.get("id"),
            "category": item.get("category"),
            "key": item.get("key"),
            "value": item.get("value"),
            "unit": item.get("unit", ""),
            "source_file": item.get("source_file"),
            "locator": item.get("locator"),
            "confidence": item.get("confidence", "observed"),
        }
        for item in ev_items
        if item.get("source_kind") != "draft"
    ]

    inferred_status = args.status
    if inferred_status is None:
        if not draft_text.strip():
            inferred_status = "failed"
        elif (
            audit_data.get("status") != "pass"
            or any(g.get("severity") == "high" for g in gaps)
            or bool(conflicts)
        ):
            inferred_status = "partial"
        else:
            inferred_status = "completed"

    artifacts = {
        "draft": existing_posix(args.draft),
        "evidence_inventory_json": existing_posix(args.evidence),
        "audit_report_json": existing_posix(args.audit),
        "audit_report_md": existing_posix(args.audit_md),
        "clarification_checklist_md": existing_posix(args.checklist_md),
    }

    summary_text = (
        f"Drafted editable Method & Experiments manuscript ({len(draft_text)} chars) grounded in "
        f"{len(primary_ev)} primary evidence items across {len(evidence_data.get('scanned_files', []))} scanned files. "
        f"Audit={audit_data.get('status')}, ungrounded_claims={len(audit_data.get('ungrounded_unit_claims', []))}, "
        f"conflicts={len(conflicts)}, gaps={len(gaps)}."
    )

    target_artifact = {
        "draft_path": draft_path.as_posix(),
        "format": draft_path.suffix.lstrip(".") or "md",
        "char_count": len(draft_text),
        "six_elements_coverage": audit_data.get("six_elements_coverage", {}),
    }
    version_and_boundaries = {
        "conflicts": conflicts,
        "gaps_and_confirmations": gaps,
        "uncertainty_count": len(conflicts) + len(gaps),
        "change_records": [
            {
                "action": "evidence_extraction_and_alignment",
                "evidence_items": len(ev_items),
                "audit_status": audit_data.get("status"),
                "ungrounded_claims": len(audit_data.get("ungrounded_unit_claims", [])),
                "table_issues": len(audit_data.get("table_issues", [])),
            }
        ],
    }

    pool = {
        "case_id": case_id,
        "status": inferred_status,
        "summary": summary_text,
        "sources": evidence_data.get("scanned_files", []),
        "target_artifact": target_artifact,
        "fact_source_mapping": primary_ev,
        "version_and_boundaries": version_and_boundaries,
        "uncertainty": {
            "conflicts": conflicts,
            "gaps_and_confirmations": gaps,
            "ungrounded_unit_claims": audit_data.get("ungrounded_unit_claims", []),
        },
        "change_records": version_and_boundaries["change_records"],
        "artifacts": artifacts,
        "audit_summary": audit_data,
    }

    result = populate_output_contract(case_data.get("output_contract"), pool, summary_text)
    result.update(
        {
            "case_id": case_id,
            "status": inferred_status,
            "summary": summary_text,
            "sources": pool["sources"],
            "target_artifact": target_artifact,
            "fact_source_mapping": primary_ev,
            "version_and_boundaries": version_and_boundaries,
            "uncertainty": pool["uncertainty"],
            "change_records": version_and_boundaries["change_records"],
            "artifacts": artifacts,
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
                "honest_status": inferred_status,
                "sources_mapped": len(primary_ev),
                "conflicts": len(conflicts),
                "gaps": len(gaps),
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
