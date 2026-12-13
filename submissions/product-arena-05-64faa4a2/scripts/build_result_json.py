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


RESERVED_KEYS = {
    "case_id",
    "status",
    "sources",
    "fact_source_mapping",
    "version_and_boundaries",
    "uncertainty",
    "change_records",
    "artifacts",
    "audit_summary",
}


def load_json_strict(path: str, label: str) -> dict[str, Any]:
    p = Path(path)
    if not p.exists():
        raise ValueError(f"Missing required {label} file: {path}")
    try:
        data = json.loads(p.read_text(encoding="utf-8-sig"))
    except json.JSONDecodeError as exc:
        raise ValueError(f"Invalid JSON in {label} ({path}): {exc}") from exc
    if not isinstance(data, dict):
        raise ValueError(f"Expected JSON object in {label} ({path}), got {type(data).__name__}")
    return data


def load_json_optional_strict(path: str | None, label: str) -> dict[str, Any]:
    if not path:
        return {}
    return load_json_strict(path, label)


def existing_posix(path: str | None) -> str | None:
    if not path:
        return None
    p = Path(path)
    return p.as_posix() if p.exists() else None


def read_text_optional(path: str | None) -> str:
    if not path:
        return ""
    p = Path(path)
    return p.read_text(encoding="utf-8-sig") if p.exists() else ""


def populate_output_contract(
    contract: Any,
    pool: dict[str, Any],
    *,
    draft_text: str,
    checklist_text: str,
    audit_md_text: str,
    summary_text: str,
    audit_passed: bool,
    overrides: dict[str, Any],
) -> tuple[dict[str, Any], list[str]]:
    populated: dict[str, Any] = {}
    unmapped_required: list[str] = []

    def smart_value(key: str, spec: Any) -> tuple[Any, bool]:
        if key in overrides:
            return overrides[key], True
        if key in pool:
            return pool[key], True
        klow = key.lower()
        schema_type = spec.get("type") if isinstance(spec, dict) else None
        if schema_type == "string" or (schema_type is None and not isinstance(spec, (dict, list))):
            if any(t in klow for t in ("manuscript", "draft", "section", "markdown", "latex", "content", "text")):
                return draft_text, bool(draft_text.strip())
            if any(t in klow for t in ("checklist", "clarification", "question")):
                return checklist_text or summary_text, bool(checklist_text.strip())
            if any(t in klow for t in ("audit", "report", "review")):
                return audit_md_text or summary_text, bool(audit_md_text.strip())
            return summary_text, False
        if schema_type == "integer":
            if "word" in klow:
                return len(draft_text.split()), True
            if "char" in klow:
                return len(draft_text), True
            return 0, False
        if schema_type == "number":
            return 0.0, False
        if schema_type == "boolean":
            if any(t in klow for t in ("pass", "valid", "ok", "success")):
                return audit_passed, True
            return False, False
        if schema_type == "array" or isinstance(spec, list):
            return [], False
        if schema_type == "object" or isinstance(spec, dict):
            return {}, False
        return summary_text, False

    if isinstance(contract, dict):
        props = contract.get("properties") if isinstance(contract.get("properties"), dict) else contract
        required_keys = set(contract.get("required", [])) if isinstance(contract.get("required"), list) else set()
        for key, spec in props.items():
            val, mapped = smart_value(key, spec)
            populated[key] = val
            if not mapped and (key in required_keys or not required_keys):
                unmapped_required.append(key)
    elif isinstance(contract, list):
        for key in contract:
            if isinstance(key, str):
                val, mapped = smart_value(key, None)
                populated[key] = val
                if not mapped:
                    unmapped_required.append(key)
    return populated, unmapped_required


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

    try:
        case_data = load_json_optional_strict(args.case_json, "case-json")
        evidence_data = load_json_strict(args.evidence, "evidence")
        audit_data = load_json_strict(args.audit, "audit")
        overrides = load_json_optional_strict(args.overrides_json, "overrides-json")
    except ValueError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2

    forbidden = sorted(set(overrides.keys()) & RESERVED_KEYS)
    if forbidden:
        print(
            f"ERROR: --overrides-json cannot modify reserved keys: {', '.join(forbidden)}",
            file=sys.stderr,
        )
        return 2

    draft_path = Path(args.draft)
    if not draft_path.exists():
        print(f"ERROR: Missing required draft file: {args.draft}", file=sys.stderr)
        return 2
    draft_text = draft_path.read_text(encoding="utf-8-sig")
    audit_md_text = read_text_optional(args.audit_md)
    checklist_text = read_text_optional(args.checklist_md)

    case_id = case_data.get("case_id") or case_data.get("id") or "local-case"
    gaps = evidence_data.get("gaps", [])
    conflicts = evidence_data.get("conflicts", [])
    parse_errors = evidence_data.get("parse_errors", [])
    ev_items = evidence_data.get("evidence_items", [])
    primary_raw = [item for item in ev_items if item.get("source_kind") not in {"draft", "case"}]
    mapping_pool = primary_raw if primary_raw else ev_items
    mapped_ev = [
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
        for item in mapping_pool
    ]

    artifacts = {
        "draft": existing_posix(args.draft),
        "evidence_inventory_json": existing_posix(args.evidence),
        "audit_report_json": existing_posix(args.audit),
        "audit_report_md": existing_posix(args.audit_md),
        "clarification_checklist_md": existing_posix(args.checklist_md),
    }

    summary_text = (
        f"Drafted editable Method & Experiments manuscript ({len(draft_text)} chars) grounded in "
        f"{len(mapped_ev)} evidence items across {len(evidence_data.get('scanned_files', []))} scanned files. "
        f"Audit={audit_data.get('status')}, ungrounded_claims={len(audit_data.get('ungrounded_unit_claims', []))}, "
        f"conflicts={len(conflicts)}, gaps={len(gaps)}, parse_errors={len(parse_errors)}."
    )

    target_artifact = {
        "draft_path": draft_path.as_posix(),
        "format": draft_path.suffix.lstrip(".") or "md",
        "char_count": len(draft_text),
        "six_elements_coverage": audit_data.get("six_elements_coverage", {}),
    }

    pool = {
        "case_id": case_id,
        "summary": summary_text,
        "sources": evidence_data.get("scanned_files", []),
        "target_artifact": target_artifact,
        "fact_source_mapping": mapped_ev,
        "artifacts": artifacts,
        "audit_summary": audit_data,
    }

    audit_passed = audit_data.get("status") == "pass"
    result, unmapped_required = populate_output_contract(
        case_data.get("output_contract"),
        pool,
        draft_text=draft_text,
        checklist_text=checklist_text,
        audit_md_text=audit_md_text,
        summary_text=summary_text,
        audit_passed=audit_passed,
        overrides=overrides,
    )

    downgrade_reasons: list[str] = []
    if not draft_text.strip():
        inferred_status = "failed"
        downgrade_reasons.append("empty_draft")
    else:
        if not audit_passed:
            downgrade_reasons.append(f"audit_status={audit_data.get('status')}")
        if any(g.get("severity") == "high" for g in gaps):
            downgrade_reasons.append("high_severity_gaps")
        if conflicts:
            downgrade_reasons.append(f"unresolved_conflicts={len(conflicts)}")
        if parse_errors:
            downgrade_reasons.append(f"parse_errors={len(parse_errors)}")
        if unmapped_required:
            downgrade_reasons.append(f"unmapped_contract_fields={','.join(unmapped_required)}")

        if args.status == "failed":
            inferred_status = "failed"
        elif downgrade_reasons:
            inferred_status = "partial"
        else:
            inferred_status = args.status or "completed"

    version_and_boundaries = {
        "conflicts": conflicts,
        "gaps_and_confirmations": gaps,
        "parse_errors": parse_errors,
        "unmapped_contract_fields": unmapped_required,
        "status_downgrade_reasons": downgrade_reasons,
        "uncertainty_count": len(conflicts) + len(gaps) + len(parse_errors),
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

    result.update(overrides)
    result.update(
        {
            "case_id": case_id,
            "status": inferred_status,
            "summary": summary_text,
            "sources": pool["sources"],
            "target_artifact": target_artifact,
            "fact_source_mapping": mapped_ev,
            "version_and_boundaries": version_and_boundaries,
            "uncertainty": {
                "conflicts": conflicts,
                "gaps_and_confirmations": gaps,
                "parse_errors": parse_errors,
                "ungrounded_unit_claims": audit_data.get("ungrounded_unit_claims", []),
            },
            "change_records": version_and_boundaries["change_records"],
            "artifacts": artifacts,
            "audit_summary": audit_data,
        }
    )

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
                "sources_mapped": len(mapped_ev),
                "conflicts": len(conflicts),
                "gaps": len(gaps),
                "parse_errors": len(parse_errors),
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
