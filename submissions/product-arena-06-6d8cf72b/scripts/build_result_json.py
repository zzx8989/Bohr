#!/usr/bin/env python3
"""Assemble `/app/output/result.json` compliant with Harbor runtime contract for Reading 10 (Structured Notes)."""

from __future__ import annotations

import sys

sys.dont_write_bytecode = True

import argparse
import math
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from notes_common import (  # noqa: E402
    NotesDataError,
    atomic_write_text,
    require_dict,
    strict_json_dumps,
    strict_json_read,
)


def existing_posix(path: str | None) -> str | None:
    if not path:
        return None
    p = Path(path)
    return p.as_posix() if p.exists() else None


def _matches_schema_type(val: Any, schema_type: Any) -> bool:
    if not isinstance(schema_type, str):
        return True
    if schema_type == "string":
        return isinstance(val, str)
    if schema_type == "array":
        return isinstance(val, list)
    if schema_type == "object":
        return isinstance(val, dict)
    if schema_type == "integer":
        return isinstance(val, int) and not isinstance(val, bool)
    if schema_type == "number":
        return isinstance(val, (int, float)) and not isinstance(val, bool) and math.isfinite(val)
    if schema_type == "boolean":
        return isinstance(val, bool)
    if schema_type == "null":
        return val is None
    return True


def _empty_for_schema_type(schema_type: Any) -> Any:
    if schema_type == "array":
        return []
    if schema_type == "object":
        return {}
    return None


def _neutral_placeholder_for_spec(spec: Any) -> Any:
    if isinstance(spec, dict) and "type" in spec:
        return _empty_for_schema_type(spec.get("type"))
    if isinstance(spec, list):
        return []
    if isinstance(spec, dict):
        return {}
    return None


def populate_output_contract(
    contract: Any,
    pool: dict[str, Any],
    overrides: dict[str, Any] | None = None,
) -> tuple[dict[str, Any], list[dict[str, str]]]:
    """Safely populate case output_contract keys without stuffing summaries or unanswered templates."""
    populated: dict[str, Any] = {}
    unfulfilled: list[dict[str, str]] = []
    ov = overrides or {}

    def _resolve_field(key: str, spec: Any) -> Any:
        schema_type = spec.get("type") if isinstance(spec, dict) and "type" in spec else None

        if key in ov:
            cand = ov[key]
            if schema_type and not _matches_schema_type(cand, schema_type):
                unfulfilled.append({"field": key, "reason": f"override_type_mismatch: expected {schema_type}"})
                return _empty_for_schema_type(schema_type)
            return cand

        if key in pool:
            cand = pool[key]
            if schema_type and not _matches_schema_type(cand, schema_type):
                unfulfilled.append({"field": key, "reason": f"pool_type_mismatch: expected {schema_type}"})
                return _empty_for_schema_type(schema_type)
            if isinstance(spec, list) and not isinstance(cand, list):
                unfulfilled.append({"field": key, "reason": "pool_type_mismatch: expected array"})
                return []
            if isinstance(spec, dict) and "type" not in spec and spec and not isinstance(cand, dict):
                unfulfilled.append({"field": key, "reason": "pool_type_mismatch: expected object"})
                return {}
            return cand

        unfulfilled.append({"field": key, "reason": "missing_case_specific_value"})
        return _neutral_placeholder_for_spec(spec)

    if contract is None:
        return populated, unfulfilled

    if isinstance(contract, dict):
        props = contract.get("properties") if isinstance(contract.get("properties"), dict) else contract
        for key, spec in props.items():
            populated[key] = _resolve_field(str(key), spec)
    elif isinstance(contract, list):
        for key in contract:
            if isinstance(key, str):
                populated[key] = _resolve_field(key, None)
            else:
                unfulfilled.append({"field": str(key), "reason": "invalid_contract_key_entry"})
    else:
        unfulfilled.append({"field": "<output_contract>", "reason": f"unsupported_contract_type:{type(contract).__name__}"})

    return populated, unfulfilled


def _collect_manual_items(notes_data: dict[str, Any]) -> list[dict[str, Any]]:
    manual: list[dict[str, Any]] = []
    card = notes_data.get("paper_card") or {}
    if isinstance(card, dict):
        for field in (
            "research_question",
            "data_or_specimens",
            "method_and_setup",
            "validity_preconditions",
            "key_quantitative_findings",
            "concrete_limitations",
        ):
            val = card.get(field)
            items = [val] if isinstance(val, dict) else (val if isinstance(val, list) else [])
            for idx, it in enumerate(items, start=1):
                if isinstance(it, dict) and it.get("verification_status") == "needs_manual_check":
                    manual.append(
                        {
                            "target": f"paper_card.{field}" if isinstance(val, dict) else f"paper_card.{field}[{idx}]",
                            "anchors": it.get("anchors") or [],
                            "statement": it.get("statement") or it.get("precondition") or it.get("limitation") or "",
                        }
                    )
    for ku in notes_data.get("knowledge_units") or []:
        if isinstance(ku, dict) and ku.get("verification_status") == "needs_manual_check":
            manual.append(
                {
                    "target": f"knowledge_units[{ku.get('unit_id') or ''}]",
                    "anchors": ku.get("anchors") or [],
                    "statement": ku.get("definition_or_claim") or "",
                }
            )
    for qa in notes_data.get("task_answers") or []:
        if isinstance(qa, dict) and qa.get("verification_status") == "needs_manual_check":
            manual.append(
                {
                    "target": f"task_answers[{qa.get('question') or ''}]",
                    "anchors": qa.get("anchors") or [],
                    "statement": qa.get("answer") or "",
                }
            )
    return manual


def main() -> int:
    parser = argparse.ArgumentParser(description="Build Harbor-compliant result.json for structured literature notes.")
    parser.add_argument("--case-json", default=None, help="Optional path to /input/case.json.")
    parser.add_argument("--skeleton", nargs="+", required=True, help="Path(s) to paper_skeleton.json.")
    parser.add_argument("--notes", default=None, help="Optional path to literature_notes.json (omit only for failed runs).")
    parser.add_argument("--audit", default=None, help="Optional path to notes_audit.json.")
    parser.add_argument("--notes-md", default=None, help="Optional path to literature_notes.md.")
    parser.add_argument("--jsonl", default=None, help="Optional path to knowledge_units.jsonl.")
    parser.add_argument("--csv", default=None, help="Optional path to comparable_card.csv.")
    parser.add_argument("--audit-md", default=None, help="Optional path to notes_audit.md.")
    parser.add_argument("--overrides-json", default=None, help="Optional JSON overrides.")
    parser.add_argument("--out", default="result.json", help="Output path for result.json.")
    parser.add_argument("--status", choices=["completed", "partial", "failed"], default=None)
    args = parser.parse_args()

    try:
        case_data: dict[str, Any] = {}
        if args.case_json:
            case_data = require_dict(strict_json_read(args.case_json), "case_json", source=args.case_json)

        skeletons: list[dict[str, Any]] = [
            require_dict(strict_json_read(sp), "skeleton", source=sp) for sp in args.skeleton
        ]
        notes_data: dict[str, Any] = {}
        if args.notes and Path(args.notes).exists():
            notes_data = require_dict(strict_json_read(args.notes), "notes", source=args.notes)
        elif args.notes and args.status != "failed":
            raise NotesDataError("FILE_NOT_FOUND", f"Notes file not found: {args.notes}", source=args.notes)

        audit_data: dict[str, Any] = {}
        if args.audit and Path(args.audit).exists():
            audit_data = require_dict(strict_json_read(args.audit), "audit", source=args.audit)
        elif args.audit and args.status != "failed":
            raise NotesDataError("FILE_NOT_FOUND", f"Audit file not found: {args.audit}", source=args.audit)

        cli_overrides: dict[str, Any] = {}
        if args.overrides_json:
            cli_overrides = require_dict(strict_json_read(args.overrides_json), "overrides", source=args.overrides_json)
    except NotesDataError as exc:
        print(strict_json_dumps({"status": "error", "error": exc.to_dict()}), file=sys.stderr)
        return 1

    notes_overrides = notes_data.get("contract_overrides") if isinstance(notes_data.get("contract_overrides"), dict) else {}
    overrides = {**notes_overrides, **cli_overrides}

    # Preserve falsy valid IDs such as 0 while detecting missing IDs when --case-json is provided
    case_id_missing = False
    if args.case_json:
        if "case_id" in case_data and case_data["case_id"] is not None:
            case_id = case_data["case_id"]
        elif "id" in case_data and case_data["id"] is not None:
            case_id = case_data["id"]
        elif "case_id" in notes_data and notes_data["case_id"] is not None:
            case_id = notes_data["case_id"]
        else:
            case_id = "missing-case-id"
            case_id_missing = True
        if case_id == "":
            case_id_missing = True
    else:
        if "case_id" in notes_data and notes_data["case_id"] is not None and notes_data["case_id"] != "":
            case_id = notes_data["case_id"]
        else:
            case_id = "local-notes-case"

    all_skel_warnings: list[dict[str, Any]] = []
    all_page_map: list[dict[str, Any]] = []
    sources: list[dict[str, Any]] = []
    extract_records: list[dict[str, Any]] = []
    for sk in skeletons:
        sources.append({"source_file": sk.get("source_file"), "backend": sk.get("backend"), "status": sk.get("status")})
        all_skel_warnings.extend([w for w in (sk.get("skeleton_warnings") or []) if isinstance(w, dict)])
        for pm in sk.get("page_map") or []:
            if isinstance(pm, dict):
                all_page_map.append({"source_file": sk.get("source_file"), **pm})
        extract_records.append(
            {
                "stage": "structure_extraction",
                "source_file": sk.get("source_file"),
                "backend": sk.get("backend"),
                "status": sk.get("status"),
                "sections_extracted": len(sk.get("sections") or []),
                "paragraphs_anchored": len(sk.get("paragraphs") or []),
            }
        )

    audit_status = audit_data.get("status", "not_run" if not audit_data else "needs_revision")
    skel_failed = any(sk.get("status") == "failed" for sk in skeletons)
    skel_partial = any(sk.get("status") == "partial" for sk in skeletons)
    high_skel_warn = any(w.get("severity") == "high" for w in all_skel_warnings)
    med_skel_warn = any(w.get("severity") == "medium" for w in all_skel_warnings)
    has_sections = bool(notes_data.get("section_summaries"))

    metrics = audit_data.get("metrics") or {}
    unrep = (notes_data.get("paper_card") or {}).get("unreported_items") or []
    manual_items = _collect_manual_items(notes_data)

    artifacts = {
        "literature_notes_json": existing_posix(args.notes),
        "literature_notes_md": existing_posix(args.notes_md),
        "knowledge_units_jsonl": existing_posix(args.jsonl),
        "comparable_card_csv": existing_posix(args.csv),
        "paper_skeleton_json": existing_posix(args.skeleton[0]) if len(args.skeleton) == 1 else [existing_posix(s) for s in args.skeleton],
        "notes_audit_json": existing_posix(args.audit),
        "notes_audit_md": existing_posix(args.audit_md),
    }

    missing_requested_artifacts = [
        name
        for name, arg_val, resolved in (
            ("literature_notes_md", args.notes_md, artifacts["literature_notes_md"]),
            ("knowledge_units_jsonl", args.jsonl, artifacts["knowledge_units_jsonl"]),
            ("comparable_card_csv", args.csv, artifacts["comparable_card_csv"]),
            ("notes_audit_md", args.audit_md, artifacts["notes_audit_md"]),
        )
        if arg_val and not resolved
    ]

    src_label = ", ".join(str(sk.get("source_file")) for sk in skeletons)
    if skel_failed or not has_sections:
        summary_text = (
            f"Extraction/structuring incomplete or failed for '{src_label}' "
            f"(skeleton_statuses={[sk.get('status') for sk in skeletons]}, warnings={len(all_skel_warnings)})."
        )
    else:
        summary_text = (
            f"Generated section-aligned structured literature notes for '{src_label}' "
            f"({len(notes_data.get('section_summaries') or [])} sections, "
            f"{len(notes_data.get('knowledge_units') or [])} searchable knowledge units, "
            f"{len(unrep)} unreported item(s)). "
            f"SectionCoverage={metrics.get('core_section_coverage_rate', 0)*100:.1f}%, "
            f"AnchorNumericGrounding={metrics.get('anchor_and_numeric_grounding_rate', 0)*100:.1f}%, "
            f"PreconditionBinding={metrics.get('precondition_binding_rate', 0)*100:.1f}%."
        )

    reading_result = {
        "paper_metadata": notes_data.get("paper_metadata", {}),
        "paper_card": notes_data.get("paper_card", {}),
        "claim_precondition_matrix": notes_data.get("claim_precondition_matrix", []),
        "section_summaries": notes_data.get("section_summaries", []),
        "knowledge_units": notes_data.get("knowledge_units", []),
        "task_answers": notes_data.get("task_answers", []),
        "metrics": metrics,
    }
    evidence_and_boundaries = {
        "page_map": all_page_map,
        "skeleton_warnings": all_skel_warnings,
        "unreported_items": unrep,
        "audit_findings": audit_data.get("findings", []),
    }

    manual_conf: list[dict[str, Any]] = [
        f for f in (audit_data.get("findings") or []) if isinstance(f, dict) and f.get("severity") in {"error", "warning"}
    ]
    manual_conf.extend({"kind": "needs_manual_check", **m} for m in manual_items)

    change_records = extract_records + [
        {
            "stage": "notes_audit_and_render",
            "audit_status": audit_status,
            "error_count": audit_data.get("error_count", 0),
            "warning_count": audit_data.get("warning_count", 0),
        }
    ]

    pool: dict[str, Any] = {
        "case_id": case_id,
        "sources": sources,
        "reading_result": reading_result,
        "notes": reading_result,
        "structured_notes": reading_result,
        "paper_card": notes_data.get("paper_card", {}),
        "claim_precondition_matrix": notes_data.get("claim_precondition_matrix", []),
        "section_summaries": notes_data.get("section_summaries", []),
        "knowledge_units": notes_data.get("knowledge_units", []),
        "evidence_and_boundaries": evidence_and_boundaries,
        "evidence": evidence_and_boundaries,
        "change_records": change_records,
        "artifacts": artifacts,
        "deliverables": artifacts,
        "audit_summary": audit_data,
    }
    if notes_data.get("task_answers"):
        ta = notes_data["task_answers"]
        pool["task_answers"] = ta
        pool["answers"] = ta
        pool["qa"] = ta
        pool["qa_pairs"] = ta
        pool["questions_and_answers"] = ta

    # Compute base status before populating status/summary/uncertainty into contract
    base_contract_probe, unfulfilled_contract_fields = populate_output_contract(
        case_data.get("output_contract"),
        {**pool, "status": "pending", "summary": summary_text, "uncertainty": {}, "run_status": {}},
        overrides,
    )

    if args.status == "failed" or skel_failed or not has_sections:
        honest_status = "failed"
    elif (
        args.status == "partial"
        or skel_partial
        or high_skel_warn
        or med_skel_warn
        or audit_status != "pass"
        or bool(unfulfilled_contract_fields)
        or bool(missing_requested_artifacts)
        or case_id_missing
    ):
        honest_status = "partial"
    else:
        honest_status = "completed"

    for uf in unfulfilled_contract_fields:
        manual_conf.append({"kind": "unfulfilled_contract_field", **uf})
    if missing_requested_artifacts:
        manual_conf.append({"kind": "missing_artifacts", "fields": missing_requested_artifacts})
    if case_id_missing:
        manual_conf.append({"kind": "missing_case_id", "detail": "case.json lacked a valid non-empty case_id/id."})

    uncertainty = {
        "unreported_items": unrep,
        "manual_confirmation_needed": manual_conf,
        "skeleton_warnings": all_skel_warnings,
        "unfulfilled_contract_fields": unfulfilled_contract_fields,
    }
    run_status = {
        "status": honest_status,
        "audit_status": audit_status,
        "manual_takeover_needed": honest_status != "completed" or len(manual_conf) > 0,
        "reason": (
            "All native section order, paper card fields, anchor bindings, numeric/unit checks, and case contract fields passed."
            if honest_status == "completed"
            else f"Status is '{honest_status}'; inspect evidence_and_boundaries and uncertainty (unfulfilled_contract_fields={len(unfulfilled_contract_fields)})."
        ),
    }

    pool["status"] = honest_status
    pool["summary"] = summary_text
    pool["uncertainty"] = uncertainty
    pool["run_status"] = run_status

    result, unfulfilled_contract_fields = populate_output_contract(case_data.get("output_contract"), pool, overrides)
    contract_props = (
        (case_data.get("output_contract") or {}).get("properties")
        if isinstance(case_data.get("output_contract"), dict)
        and isinstance((case_data.get("output_contract") or {}).get("properties"), dict)
        else (case_data.get("output_contract") if isinstance(case_data.get("output_contract"), dict) else {})
    )

    core_envelope = {
        "case_id": case_id,
        "status": honest_status,
        "summary": summary_text,
        "sources": sources,
        "reading_result": reading_result,
        "evidence_and_boundaries": evidence_and_boundaries,
        "uncertainty": uncertainty,
        "change_records": change_records,
        "artifacts": artifacts,
        "run_status": run_status,
    }
    for k, v in core_envelope.items():
        if k in {"case_id", "status", "uncertainty", "run_status", "evidence_and_boundaries"}:
            result[k] = v
        elif k in contract_props and isinstance(contract_props[k], dict) and "type" in contract_props[k]:
            if _matches_schema_type(v, contract_props[k]["type"]):
                result[k] = v
        else:
            result[k] = v

    for k, v in overrides.items():
        if k not in {"status", "case_id"}:
            result[k] = v

    out_path = Path(args.out)
    atomic_write_text(out_path, strict_json_dumps(result))

    print(
        strict_json_dumps(
            {
                "status": "written",
                "out": out_path.as_posix(),
                "case_id": case_id,
                "honest_status": honest_status,
                "knowledge_units": len(notes_data.get("knowledge_units") or []),
                "audit_status": audit_status,
                "unfulfilled_contract_fields": unfulfilled_contract_fields,
            }
        )
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
