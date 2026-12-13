#!/usr/bin/env python3
"""Assemble `/app/output/result.json` compliant with Harbor runtime contract for Writing 08 (Intro & Related Work)."""

from __future__ import annotations

import sys

sys.dont_write_bytecode = True

import argparse
import json
import math
from pathlib import Path
from typing import Any


RESERVED_RESULT_KEYS = {
    "case_id",
    "status",
    "sources",
    "target_artifact",
    "fact_source_mapping",
    "version_and_boundaries",
    "uncertainty",
    "change_records",
    "artifacts",
    "audit_summary",
}
STATUS_RANK = {"failed": 0, "partial": 1, "completed": 2}


def _reject_non_finite(token: str) -> Any:
    raise ValueError(f"Non-standard JSON numeric constant '{token}' is not allowed.")


def _parse_finite_float(token: str) -> float:
    val = float(token)
    if not math.isfinite(val):
        raise ValueError(f"Non-finite JSON float '{token}' (overflow to infinity) is not allowed.")
    return val


def _assert_json_finite(obj: Any, path: str = "$") -> None:
    if isinstance(obj, float):
        if not math.isfinite(obj):
            raise ValueError(f"Non-finite float at {path} is not allowed.")
    elif isinstance(obj, dict):
        for k, v in obj.items():
            _assert_json_finite(v, f"{path}.{k}")
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            _assert_json_finite(v, f"{path}[{i}]")


def load_json_optional(path: str | None) -> dict[str, Any]:
    if not path:
        return {}
    p = Path(path)
    if not p.exists():
        return {}
    data = json.loads(
        p.read_text(encoding="utf-8-sig"),
        parse_constant=_reject_non_finite,
        parse_float=_parse_finite_float,
    )
    return data if isinstance(data, dict) else {}


def load_strict_json_object(path: str | None, label: str = "json") -> dict[str, Any]:
    """Strictly load and validate an explicitly provided JSON object file (rejects missing, non-file, OSError, NaN/Infinity/1e999, non-object)."""
    if path is None or str(path).strip() == "":
        return {}
    p = Path(path)
    try:
        if not p.exists() or not p.is_file():
            raise ValueError(f"{label} file not found or not a regular file: '{path}'")
        raw = p.read_text(encoding="utf-8-sig")
    except (OSError, UnicodeDecodeError) as exc:
        raise ValueError(f"Cannot read {label} '{path}': {type(exc).__name__}: {exc}") from exc
    try:
        data = json.loads(raw, parse_constant=_reject_non_finite, parse_float=_parse_finite_float)
    except (json.JSONDecodeError, ValueError) as exc:
        raise ValueError(f"Malformed JSON in {label} '{path}': {exc}") from exc
    if not isinstance(data, dict):
        raise ValueError(f"{label} '{path}' must be a JSON object, got {type(data).__name__}.")
    _assert_json_finite(data)
    return data


def load_overrides_strict(path: str | None) -> dict[str, Any]:
    return load_strict_json_object(path, label="overrides-json")


def extract_case_id(case_data: dict[str, Any]) -> str | None:
    """Return the first non-empty stripped identifier from `case_id` or `id`."""
    for key in ("case_id", "id"):
        val = case_data.get(key)
        if isinstance(val, str) and val.strip():
            return val.strip()
    return None


def existing_posix(path: str | None) -> str | None:
    if not path:
        return None
    p = Path(path)
    return p.as_posix() if p.exists() else None


def _default_for_schema(key: str, spec: Any, summary_text: str) -> Any:
    if isinstance(spec, dict):
        stype = spec.get("type")
        if stype == "array":
            return []
        if stype == "object":
            return {}
        if stype == "integer":
            return 0
        if stype == "number":
            return 0.0
        if stype == "boolean":
            return False
        if stype == "string":
            return summary_text if any(w in key.lower() for w in ("summary", "overview", "abstract", "description")) else ""
        return dict(spec) if "type" not in spec else None
    if isinstance(spec, list):
        return list(spec)
    return summary_text if any(w in key.lower() for w in ("summary", "overview", "abstract", "description")) else ""


def populate_output_contract(
    contract: Any,
    pool: dict[str, Any],
    summary_text: str,
    overrides: dict[str, Any] | None = None,
) -> tuple[dict[str, Any], list[str], list[str]]:
    populated: dict[str, Any] = {}
    missing_fields: list[str] = []
    missing_required: list[str] = []
    ov = overrides or {}
    if isinstance(contract, dict):
        props = contract.get("properties") if isinstance(contract.get("properties"), dict) else {
            k: v for k, v in contract.items() if k not in {"type", "required", "additionalProperties", "$schema", "title", "description"}
        }
        req_keys = set(contract.get("required") or []) if isinstance(contract.get("required"), list) else set()
        all_keys = list(props.keys()) + [k for k in req_keys if k not in props]
        for key in all_keys:
            spec = props.get(key)
            if key in ov:
                populated[key] = ov[key]
            elif key in pool:
                populated[key] = pool[key]
            else:
                populated[key] = _default_for_schema(key, spec, summary_text)
                missing_fields.append(key)
                if key in req_keys:
                    missing_required.append(key)
    elif isinstance(contract, list):
        for key in contract:
            if isinstance(key, str):
                if key in ov:
                    populated[key] = ov[key]
                elif key in pool:
                    populated[key] = pool[key]
                else:
                    populated[key] = _default_for_schema(key, None, summary_text)
                    missing_fields.append(key)
                    missing_required.append(key)
    return populated, missing_fields, missing_required


def _value_matches_schema(val: Any, spec: Any, is_required: bool) -> bool:
    if not isinstance(spec, dict):
        if val is None and is_required:
            return False
        return True
    if "const" in spec and val != spec["const"]:
        return False
    if "enum" in spec and isinstance(spec["enum"], list) and val not in spec["enum"]:
        return False
    stype = spec.get("type")
    if stype is None:
        if val is None and is_required:
            return False
        if isinstance(val, dict) and ("properties" in spec or "additionalProperties" in spec or "required" in spec):
            stype = "object"
        else:
            return True
    if isinstance(stype, list):
        return any(_value_matches_schema(val, {**spec, "type": t}, is_required) for t in stype)
    if val is None:
        return stype == "null"
    if stype == "string":
        if not isinstance(val, str):
            return False
        if is_required and not val.strip():
            return False
        min_len = spec.get("minLength")
        if isinstance(min_len, int) and len(val) < min_len:
            return False
        return True
    if stype == "boolean":
        return isinstance(val, bool)
    if stype == "integer":
        return isinstance(val, int) and not isinstance(val, bool)
    if stype == "number":
        return isinstance(val, (int, float)) and not isinstance(val, bool) and math.isfinite(float(val))
    if stype == "array":
        if not isinstance(val, list):
            return False
        min_items = spec.get("minItems")
        if isinstance(min_items, int) and len(val) < min_items:
            return False
        max_items = spec.get("maxItems")
        if isinstance(max_items, int) and len(val) > max_items:
            return False
        item_spec = spec.get("items")
        if isinstance(item_spec, dict):
            return all(_value_matches_schema(elem, item_spec, is_required=False) for elem in val)
        return True
    if stype == "object":
        if not isinstance(val, dict):
            return False
        nested_props = spec.get("properties") if isinstance(spec.get("properties"), dict) else {}
        nested_req = set(spec.get("required") or []) if isinstance(spec.get("required"), list) else set()
        for rk in nested_req:
            if rk not in val:
                return False
        for k, kspec in nested_props.items():
            if k in val and not _value_matches_schema(val[k], kspec, is_required=(k in nested_req)):
                return False
        add_props = spec.get("additionalProperties", True)
        if add_props is False:
            extra_keys = [k for k in val.keys() if k not in nested_props]
            if extra_keys:
                return False
        elif isinstance(add_props, dict):
            for k, v in val.items():
                if k not in nested_props and not _value_matches_schema(v, add_props, is_required=False):
                    return False
        return True
    if stype == "null":
        return val is None
    return True


def validate_contract_values(contract: Any, result: dict[str, Any]) -> tuple[list[str], list[str]]:
    """Validate final merged result values against output_contract schema; returns (invalid_fields, invalid_required)."""
    invalid_fields: list[str] = []
    invalid_required: list[str] = []
    if isinstance(contract, dict):
        props = contract.get("properties") if isinstance(contract.get("properties"), dict) else {
            k: v for k, v in contract.items() if k not in {"type", "required", "additionalProperties", "$schema", "title", "description"}
        }
        req_keys = set(contract.get("required") or []) if isinstance(contract.get("required"), list) else set()
        all_keys = list(props.keys()) + [k for k in req_keys if k not in props]
        for key in all_keys:
            spec = props.get(key)
            is_req = key in req_keys
            if key not in result or not _value_matches_schema(result[key], spec, is_req):
                invalid_fields.append(key)
                if is_req:
                    invalid_required.append(key)
    elif isinstance(contract, list):
        for key in contract:
            if isinstance(key, str):
                val = result.get(key)
                if val is None or (isinstance(val, str) and not val.strip()):
                    invalid_fields.append(key)
                    invalid_required.append(key)
    return invalid_fields, invalid_required


def assemble_result_json(
    case_json_path: str | None,
    catalog_path: str,
    blueprint_path: str | None,
    audit_path: str,
    draft_path_str: str,
    audit_md_path: str | None = None,
    traceability_md_path: str | None = None,
    tex_path_str: str | None = None,
    bib_path_str: str | None = None,
    overrides_json_path: str | None = None,
    out_path: str = "result.json",
    explicit_status: str | None = None,
    case_data_obj: dict[str, Any] | None = None,
    overrides_obj: dict[str, Any] | None = None,
) -> dict[str, Any]:
    case_data = case_data_obj if case_data_obj is not None else load_strict_json_object(case_json_path, label="case-json")
    _assert_json_finite(case_data, "case_json")
    cat_data = load_json_optional(catalog_path)
    bp_data = load_json_optional(blueprint_path)
    audit_data = load_json_optional(audit_path)
    raw_overrides = overrides_obj if overrides_obj is not None else load_strict_json_object(overrides_json_path, label="overrides-json")
    _assert_json_finite(raw_overrides, "overrides_json")
    ignored_reserved_overrides = sorted(k for k in raw_overrides if k in RESERVED_RESULT_KEYS)
    overrides = {k: v for k, v in raw_overrides.items() if k not in RESERVED_RESULT_KEYS}

    explicit_case_mode = bool(case_json_path) or (case_data_obj is not None)
    resolved_cid = extract_case_id(case_data)
    missing_explicit_case_id = explicit_case_mode and resolved_cid is None
    case_id = resolved_cid if resolved_cid is not None else ("missing-case-id" if explicit_case_mode else "local-intro-case")
    draft_path = Path(draft_path_str)
    draft_text = draft_path.read_text(encoding="utf-8-sig") if draft_path.exists() else ""
    audit_status = audit_data.get("status", "needs_revision")
    mat_gaps = cat_data.get("material_gaps") or []
    high_gap = any(g.get("severity") == "high" for g in mat_gaps if isinstance(g, dict))

    if not draft_text.strip():
        computed_status = "failed"
    elif audit_status != "pass" or high_gap:
        computed_status = "partial"
    else:
        computed_status = "completed"
    honest_status = computed_status
    if explicit_status and STATUS_RANK[explicit_status] < STATUS_RANK[honest_status]:
        honest_status = explicit_status

    metrics = audit_data.get("metrics") or {}
    artifacts: dict[str, Any] = {
        "intro_and_related_work_draft": existing_posix(draft_path_str),
        "material_catalog_json": existing_posix(catalog_path),
        "argument_blueprint_json": existing_posix(blueprint_path),
        "evidence_traceability_map_md": existing_posix(traceability_md_path),
        "intro_audit_json": existing_posix(audit_path),
        "intro_audit_md": existing_posix(audit_md_path),
    }
    if existing_posix(tex_path_str):
        artifacts["intro_and_related_work_tex"] = existing_posix(tex_path_str)
    if existing_posix(bib_path_str):
        artifacts["references_bib"] = existing_posix(bib_path_str)

    own_facts = cat_data.get("own_work_facts") or []
    verified_own_cnt = sum(1 for item in own_facts if item.get("status") == "verified_fact")
    pending_own_cnt = sum(1 for item in own_facts if item.get("status") != "verified_fact")
    summary_text = (
        f"Drafted taxonomy-grouped Introduction & Related Work ({len(draft_text)} chars) grounded in "
        f"{verified_own_cnt} verified own-work facts ({pending_own_cnt} planned/pending excluded) and "
        f"{metrics.get('cited_literature_count', 0)}/{metrics.get('readable_corpus_count', 0)} verified literature records. "
        f"Pillars={audit_data.get('pillar_status', {})}, hallucinated_citations={metrics.get('hallucinated_or_unverified_citations', 0)}."
    )

    target_artifact = {
        "draft_path": draft_path.as_posix(),
        "format": draft_path.suffix.lstrip(".") or "md",
        "char_count": len(draft_text),
        "pillar_status": audit_data.get("pillar_status", {}),
        "tex_path": artifacts.get("intro_and_related_work_tex"),
        "bib_path": artifacts.get("references_bib"),
    }
    fact_source_mapping = {
        "own_work_facts": cat_data.get("own_work_facts", []),
        "literature_corpus": cat_data.get("literature_corpus", []),
        "argument_blueprint": bp_data,
        "cited_lit_ids": metrics.get("cited_lit_ids", []),
    }
    version_and_boundaries = {
        "material_gaps": mat_gaps,
        "audit_issues": audit_data.get("issues", []),
        "hallucinated_or_unverified_citations": metrics.get("hallucinated_or_unverified_citations", 0),
        "pending_own_items_excluded": pending_own_cnt,
    }
    change_records = [
        {
            "stage": "material_cataloging",
            "own_verified_facts": verified_own_cnt,
            "own_pending_excluded": pending_own_cnt,
            "literature_entries": len(cat_data.get("literature_corpus") or []),
            "material_gaps": len(mat_gaps),
        },
        {
            "stage": "pack_compilation_and_rendering",
            "taxonomy_groups": len(bp_data.get("taxonomy_groups") or []),
            "research_gaps": len(bp_data.get("research_gaps") or []),
            "contributions": len(bp_data.get("contributions") or bp_data.get("contributions_map") or []),
        },
        {
            "stage": "four_pillar_verification",
            "audit_status": audit_status,
            "error_count": audit_data.get("error_count", 0),
            "warning_count": audit_data.get("warning_count", 0),
        },
    ]

    pool = {
        "case_id": case_id,
        "status": honest_status,
        "summary": summary_text,
        "sources": cat_data.get("scanned_files", []),
        "draft": draft_text,
        "manuscript": draft_text,
        "introduction": draft_text,
        "argument_blueprint": bp_data,
        "target_artifact": target_artifact,
        "fact_source_mapping": fact_source_mapping,
        "version_and_boundaries": version_and_boundaries,
        "uncertainty": {
            "material_gaps": mat_gaps,
            "audit_issues": audit_data.get("issues", []),
            "pending_own_items_excluded": pending_own_cnt,
        },
        "change_records": change_records,
        "artifacts": artifacts,
        "audit_summary": audit_data,
    }

    contract_spec = case_data.get("output_contract")
    result, unmapped_fields, unmapped_required = populate_output_contract(
        contract_spec, pool, summary_text, overrides
    )
    if overrides:
        result.update(overrides)
    result.update(
        {
            "case_id": case_id,
            "status": honest_status,
            "summary": summary_text,
            "sources": pool["sources"],
            "target_artifact": target_artifact,
            "fact_source_mapping": fact_source_mapping,
            "version_and_boundaries": version_and_boundaries,
            "uncertainty": pool["uncertainty"],
            "change_records": change_records,
            "artifacts": artifacts,
            "audit_summary": audit_data,
        }
    )
    def _run_contract_check() -> tuple[list[str], list[str], bool]:
        inv, inv_req = validate_contract_values(contract_spec, result)
        if missing_explicit_case_id:
            if "case_id" not in inv:
                inv.append("case_id")
            if "case_id" not in inv_req:
                inv_req.append("case_id")
        return inv, inv_req, not (unmapped_required or inv)

    # Pass 1: detect contract violations and downgrade completed -> partial if needed
    invalid_fields, invalid_required, contract_valid = _run_contract_check()
    if not contract_valid and honest_status == "completed":
        honest_status = "partial"

    version_and_boundaries["unmapped_output_contract_fields"] = unmapped_fields
    if ignored_reserved_overrides:
        version_and_boundaries["ignored_reserved_override_keys"] = ignored_reserved_overrides
    pool["uncertainty"]["unmapped_output_contract_fields"] = unmapped_fields
    result["case_id"] = case_id
    result["status"] = honest_status

    # Pass 2: authoritative re-validation on the exact final object before serialization
    invalid_fields, invalid_required, contract_valid = _run_contract_check()
    version_and_boundaries["invalid_output_contract_fields"] = invalid_fields
    pool["uncertainty"]["invalid_output_contract_fields"] = invalid_fields

    out_p = Path(out_path)
    out_p.parent.mkdir(parents=True, exist_ok=True)
    out_p.write_text(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False), encoding="utf-8")

    return {
        "status": "written",
        "out": out_p.as_posix(),
        "case_id": case_id,
        "honest_status": honest_status,
        "audit_status": audit_status,
        "cited_literature": f"{metrics.get('cited_literature_count', 0)}/{metrics.get('readable_corpus_count', 0)}",
        "contract_valid": contract_valid,
        "unmapped_output_contract_fields": unmapped_fields,
        "invalid_output_contract_fields": invalid_fields,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Build Harbor-compliant result.json for Intro & Related Work.")
    parser.add_argument("--case-json", default=None, help="Optional path to /input/case.json.")
    parser.add_argument("--catalog", required=True, help="Path to material_catalog.json.")
    parser.add_argument("--blueprint", default=None, help="Optional path to argument_blueprint.json.")
    parser.add_argument("--audit", required=True, help="Path to intro_audit.json.")
    parser.add_argument("--draft", required=True, help="Path to drafted Intro & Related Work (.md/.tex).")
    parser.add_argument("--audit-md", default=None, help="Optional path to intro_audit.md.")
    parser.add_argument("--traceability-md", default=None, help="Optional path to evidence_traceability_map.md.")
    parser.add_argument("--tex", default=None, help="Optional path to LaTeX .tex version.")
    parser.add_argument("--bib", default=None, help="Optional path to references.bib.")
    parser.add_argument("--overrides-json", default=None, help="Optional JSON overrides.")
    parser.add_argument("--out", default="result.json", help="Output path for result.json.")
    parser.add_argument("--status", choices=["completed", "partial", "failed"], default=None)
    args = parser.parse_args()

    res = assemble_result_json(
        case_json_path=args.case_json,
        catalog_path=args.catalog,
        blueprint_path=args.blueprint,
        audit_path=args.audit,
        draft_path_str=args.draft,
        audit_md_path=args.audit_md,
        traceability_md_path=args.traceability_md,
        tex_path_str=args.tex,
        bib_path_str=args.bib,
        overrides_json_path=args.overrides_json,
        out_path=args.out,
        explicit_status=args.status,
    )
    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
