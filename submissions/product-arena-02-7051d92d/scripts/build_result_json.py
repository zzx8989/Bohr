#!/usr/bin/env python3
"""Assemble `/app/output/result.json` compliant with Harbor runtime contract for Writing 02 (Academic Polishing).

SSOT contract engine:
- Strict JSON loading for required and explicitly passed optional files (no silent fallback).
- Single unified recursive JSON Schema validator (`_validate_value`) run on the EXACT final
  serialized root object (supporting `anyOf`, `oneOf`, `allOf`, `not`, `const`, `enum`,
  `minLength`, `minItems`, `maxItems`, `additionalProperties`, full un-truncated arrays, and all
  `required` keys).
- Single source of truth for `status`: disk `result["status"]` and stdout `honest_status` never
  diverge; if `honest_status` conflicts with a contract `status.enum`, `honest_status` is preserved
  and the contract mismatch is honestly recorded in `invalid_fields` (`contract_valid=False`).
- Distinguishes immutable core keys from shape-adaptable fields for `--overrides-json`.
- Collects `author_confirmation_items` from ALL ledger entries (both modified and unchanged).
"""

from __future__ import annotations

import sys

sys.dont_write_bytecode = True

import argparse
import json
import math
from pathlib import Path
from typing import Any

IMMUTABLE_CORE_KEYS = {
    "case_id",
    "status",
    "audit_summary",
    "contract_valid",
    "unmapped_required",
    "invalid_fields",
    "artifacts",
    "fact_source_mapping",
    "version_and_boundaries",
    "change_records",
    "author_confirmations",
    "uncertainty",
}

UNSUPPORTED_SCHEMA_KEYWORDS = {
    "$ref",
    "patternProperties",
    "dependencies",
    "dependentRequired",
    "dependentSchemas",
    "if",
    "then",
    "else",
    "exclusiveMinimum",
    "exclusiveMaximum",
    "multipleOf",
    "uniqueItems",
    "contains",
}


def _emit_error(code: str, detail: str) -> int:
    print(json.dumps({"status": "error", "error": code, "detail": detail}, ensure_ascii=False, indent=2), file=sys.stderr)
    return 2


def load_json_strict(path: str, label: str) -> dict[str, Any]:
    p = Path(path)
    if not p.exists():
        raise ValueError(f"Missing required {label} file: {path}")
    if p.is_dir():
        raise ValueError(f"Expected JSON file for {label}, got directory: {path}")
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


def existing_posix(path: str | None, public_path: str | None = None) -> str | None:
    if not path:
        return None
    p = Path(path)
    if not p.exists():
        return None
    return Path(public_path).as_posix() if public_path else p.as_posix()


def _matches_schema_type(val: Any, expected: Any) -> bool:
    if expected is None:
        return True
    if isinstance(expected, list):
        return any(_matches_schema_type(val, t) for t in expected)
    if expected == "string":
        return isinstance(val, str)
    if expected == "integer":
        return isinstance(val, int) and not isinstance(val, bool)
    if expected == "number":
        return isinstance(val, (int, float)) and not isinstance(val, bool) and math.isfinite(float(val))
    if expected == "boolean":
        return isinstance(val, bool)
    if expected == "array":
        return isinstance(val, list)
    if expected == "object":
        return isinstance(val, dict)
    if expected == "null":
        return val is None
    return True


def _validate_value(path: str, val: Any, spec: Any, invalid_fields: list[str]) -> None:
    """Unified recursive JSON Schema validator (handles boolean schemas, root, nested, combinators, and full arrays)."""
    if isinstance(spec, bool):
        if spec is False:
            invalid_fields.append(f"{path}: value disallowed by boolean schema 'false'")
        return
    if not isinstance(spec, dict):
        return

    for kw in UNSUPPORTED_SCHEMA_KEYWORDS:
        if kw in spec:
            invalid_fields.append(f"{path}: unsupported schema keyword '{kw}'")

    # Combinators: anyOf / oneOf / allOf / not
    if isinstance(spec.get("anyOf"), list):
        branches = spec["anyOf"]
        ok_any = False
        for sub in branches:
            sub_errs: list[str] = []
            _validate_value(path, val, sub, sub_errs)
            if not sub_errs:
                ok_any = True
                break
        if not ok_any:
            invalid_fields.append(f"{path}: value failed all branches of anyOf")

    if isinstance(spec.get("oneOf"), list):
        branches = spec["oneOf"]
        pass_cnt = 0
        for sub in branches:
            sub_errs = []
            _validate_value(path, val, sub, sub_errs)
            if not sub_errs:
                pass_cnt += 1
        if pass_cnt != 1:
            invalid_fields.append(f"{path}: value matched {pass_cnt} branches of oneOf (expected exactly 1)")

    if isinstance(spec.get("allOf"), list):
        for idx, sub in enumerate(spec["allOf"]):
            _validate_value(f"{path}<allOf[{idx}]>", val, sub, invalid_fields)

    if isinstance(spec.get("not"), dict):
        sub_errs = []
        _validate_value(path, val, spec["not"], sub_errs)
        if not sub_errs:
            invalid_fields.append(f"{path}: value matched disallowed 'not' schema")

    if "const" in spec and val != spec["const"]:
        invalid_fields.append(f"{path}: value {val!r} != const {spec['const']!r}")
        return

    schema_type = spec.get("type")
    if schema_type is not None and not _matches_schema_type(val, schema_type):
        invalid_fields.append(f"{path}: expected {schema_type}, got {type(val).__name__}")
        return

    enum_vals = spec.get("enum")
    if isinstance(enum_vals, list) and enum_vals and val not in enum_vals:
        invalid_fields.append(f"{path}: value {val!r} not in enum {enum_vals}")

    if isinstance(val, str):
        if isinstance(spec.get("minLength"), int) and len(val) < spec["minLength"]:
            invalid_fields.append(f"{path}: string length {len(val)} < minLength {spec['minLength']}")
        if isinstance(spec.get("maxLength"), int) and len(val) > spec["maxLength"]:
            invalid_fields.append(f"{path}: string length {len(val)} > maxLength {spec['maxLength']}")
        if isinstance(spec.get("pattern"), str):
            import re as _re
            if not _re.search(spec["pattern"], val):
                invalid_fields.append(f"{path}: string {val!r} does not match pattern {spec['pattern']!r}")

    if isinstance(val, (int, float)) and not isinstance(val, bool):
        if isinstance(spec.get("minimum"), (int, float)) and val < spec["minimum"]:
            invalid_fields.append(f"{path}: value {val} < minimum {spec['minimum']}")
        if isinstance(spec.get("maximum"), (int, float)) and val > spec["maximum"]:
            invalid_fields.append(f"{path}: value {val} > maximum {spec['maximum']}")

    if isinstance(val, list):
        if isinstance(spec.get("minItems"), int) and len(val) < spec["minItems"]:
            invalid_fields.append(f"{path}: array length {len(val)} < minItems {spec['minItems']}")
        if isinstance(spec.get("maxItems"), int) and len(val) > spec["maxItems"]:
            invalid_fields.append(f"{path}: array length {len(val)} > maxItems {spec['maxItems']}")
        if isinstance(spec.get("items"), dict):
            for idx, item in enumerate(val):
                _validate_value(f"{path}[{idx}]", item, spec["items"], invalid_fields)

    if isinstance(val, dict):
        props = spec.get("properties") if isinstance(spec.get("properties"), dict) else {}
        req = set(spec.get("required") or []) if isinstance(spec.get("required"), list) else set()
        for rk in sorted(req):
            if rk not in val:
                invalid_fields.append(f"{path}.{rk}: missing required field")
        for k, subspec in props.items():
            if k in val:
                _validate_value(f"{path}.{k}", val[k], subspec, invalid_fields)
        if spec.get("additionalProperties") is False:
            extra = sorted(k for k in val if k not in props)
            if extra:
                invalid_fields.append(f"{path}: disallowed additionalProperties {extra}")


def validate_final_contract(final_obj: dict[str, Any], contract: Any) -> list[str]:
    """Validate the EXACT final serialized root object against `output_contract`."""
    invalid_fields: list[str] = []
    if contract is None:
        return invalid_fields
    if isinstance(contract, dict):
        # Normalize flat property-map contracts vs full JSON Schema object contracts
        if isinstance(contract.get("properties"), dict) or any(
            k in contract for k in ("type", "required", "anyOf", "oneOf", "allOf", "additionalProperties")
        ):
            _validate_value("$", final_obj, contract, invalid_fields)
        else:
            for key, spec in contract.items():
                if key in final_obj:
                    _validate_value(f"$.{key}", final_obj[key], spec, invalid_fields)
                else:
                    invalid_fields.append(f"$.{key}: missing required field")
    elif isinstance(contract, list):
        for key in contract:
            if isinstance(key, str) and key not in final_obj:
                invalid_fields.append(f"$.{key}: missing required contract key")
    else:
        invalid_fields.append(f"output_contract: unsupported schema container type {type(contract).__name__}")
    return invalid_fields


def populate_output_contract(
    contract: Any,
    pool: dict[str, Any],
    *,
    overrides: dict[str, Any],
    ms_text: str,
    ms_path_str: str,
    summary_text: str,
    metrics: dict[str, Any],
    audit_passed: bool,
) -> tuple[dict[str, Any], list[str]]:
    """Populate Harbor `output_contract` fields before final assembly & validation."""
    populated: dict[str, Any] = {}
    unmapped_required: list[str] = []

    def resolve_field(key: str, spec: Any, prefix: str = "") -> tuple[Any, bool]:
        full_key = f"{prefix}.{key}" if prefix else key
        if not prefix and key in overrides:
            return overrides[key], True
        if key in pool:
            val = pool[key]
            if isinstance(spec, dict) and spec.get("type") is not None and not _matches_schema_type(val, spec.get("type")):
                pass
            else:
                return val, True
        if key in metrics:
            val = metrics[key]
            if isinstance(spec, dict) and spec.get("type") is not None and not _matches_schema_type(val, spec.get("type")):
                pass
            else:
                return val, True

        schema_type = spec.get("type") if isinstance(spec, dict) else None
        if isinstance(schema_type, list):
            non_null = [t for t in schema_type if t != "null"]
            schema_type = non_null[0] if non_null else None

        klow = key.lower()
        enum_vals = spec.get("enum") if isinstance(spec, dict) and isinstance(spec.get("enum"), list) else None

        if schema_type == "object" or (schema_type is None and isinstance(spec, dict) and isinstance(spec.get("properties"), dict)):
            if isinstance(spec, dict) and isinstance(spec.get("properties"), dict):
                sub_obj: dict[str, Any] = {}
                sub_req = set(spec.get("required") or []) if isinstance(spec.get("required"), list) else set()
                any_mapped = False
                for sk, sspec in spec["properties"].items():
                    sv, smapped = resolve_field(sk, sspec, prefix=full_key)
                    sub_obj[sk] = sv
                    if smapped:
                        any_mapped = True
                    elif sk in sub_req:
                        unmapped_required.append(f"{full_key}.{sk}")
                for rk in sorted(sub_req):
                    if rk not in sub_obj:
                        unmapped_required.append(f"{full_key}.{rk}")
                return sub_obj, any_mapped or not sub_req
            return {}, False

        if schema_type == "string" or (schema_type is None and not isinstance(spec, (dict, list))):
            if enum_vals:
                if pool.get("status") in enum_vals:
                    return pool["status"], True
                return enum_vals[0], False
            if "path" in klow and any(t in klow for t in ("manuscript", "polished", "draft", "file", "output")):
                return ms_path_str, bool(ms_path_str)
            if any(t in klow for t in ("polished", "manuscript", "draft", "content", "text")):
                return ms_text, bool(ms_text.strip())
            if any(t in klow for t in ("summary", "notes", "overview")):
                return summary_text, True
            return summary_text, False

        if schema_type == "integer":
            if "modified" in klow or "edit" in klow or "change" in klow:
                return int(metrics.get("modified_sentences", 0)), True
            if "total" in klow or "sentence" in klow:
                return int(metrics.get("total_sentences", 0)), True
            if "char" in klow:
                return len(ms_text), True
            if "word" in klow:
                return len(ms_text.split()), True
            if "error" in klow:
                return int(pool.get("audit_summary", {}).get("error_count", 0)), True
            return 0, False

        if schema_type == "number":
            if "anchor" in klow:
                return float(metrics.get("anchor_conservation_rate", 0.0)), True
            if "terminology" in klow or "term" in klow:
                return float(metrics.get("terminology_consistency_rate", 0.0)), True
            if "rationale" in klow:
                return float(metrics.get("rationale_completeness_rate", 0.0)), True
            if "edit_ratio" in klow:
                return float(metrics.get("mean_edit_ratio_modified", 0.0)), True
            return 0.0, False

        if schema_type == "boolean":
            if any(t in klow for t in ("pass", "valid", "ok", "success")):
                return bool(audit_passed), True
            return False, False

        if schema_type == "array" or isinstance(spec, list):
            if any(t in klow for t in ("edit", "change", "ledger")):
                return list(pool.get("change_records") or []), True
            if any(t in klow for t in ("confirm", "uncertainty", "question")):
                return list(pool.get("author_confirmations") or []), True
            if any(t in klow for t in ("source",)):
                return list(pool.get("sources") or []), True
            return [], False

        return summary_text, False

    if isinstance(contract, dict):
        props = contract.get("properties") if isinstance(contract.get("properties"), dict) else contract
        required_keys = set(contract.get("required") or []) if isinstance(contract.get("required"), list) else set()
        for key, spec in props.items():
            val, mapped = resolve_field(key, spec)
            populated[key] = val
            if not mapped and (key in required_keys or (not required_keys and "properties" not in contract)):
                unmapped_required.append(key)
        for rk in sorted(required_keys):
            if rk not in populated:
                if rk in overrides:
                    populated[rk] = overrides[rk]
                elif rk in pool:
                    populated[rk] = pool[rk]
                else:
                    unmapped_required.append(rk)
    elif isinstance(contract, list):
        for key in contract:
            if isinstance(key, str):
                val, mapped = resolve_field(key, None)
                populated[key] = val
                if not mapped:
                    unmapped_required.append(key)

    return populated, sorted(set(unmapped_required))


def _serialize_entry(e: dict[str, Any]) -> dict[str, Any]:
    return {
        "sentence_id": e.get("sentence_id"),
        "section": e.get("section"),
        "action": e.get("action"),
        "original": e.get("original"),
        "polished": e.get("polished"),
        "edit_ratio": e.get("edit_ratio"),
        "inline_diff": e.get("inline_diff", ""),
        "edit_types": e.get("edit_types", []),
        "rationale": e.get("rationale", ""),
        "requires_author_confirmation": bool(e.get("requires_author_confirmation", False)),
        "author_confirmation_note": e.get("author_confirmation_note", ""),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Build Harbor-compliant result.json for academic language polishing.")
    parser.add_argument("--case-json", default=None, help="Optional path to /input/case.json.")
    parser.add_argument("--profile", required=True, help="Path to manuscript_profile.json.")
    parser.add_argument("--ledger", required=True, help="Path to polish_ledger.json.")
    parser.add_argument("--audit", required=True, help="Path to polish_audit.json.")
    parser.add_argument("--manuscript", required=True, help="Path to polished manuscript output.")
    parser.add_argument("--ledger-md", default=None, help="Optional path to sentence_edit_ledger.md.")
    parser.add_argument("--term-md", default=None, help="Optional path to terminology_sheet.md.")
    parser.add_argument("--confirm-md", default=None, help="Optional path to author_confirmation_list.md.")
    parser.add_argument("--audit-md", default=None, help="Optional path to polish_audit.md.")
    parser.add_argument("--public-dir", default=None, help="Optional final output dir for atomic staged builds.")
    parser.add_argument("--public-manuscript", default=None, help="Optional final manuscript path for atomic staged builds.")
    parser.add_argument("--public-ledger", default=None, help="Optional final ledger path for atomic staged builds.")
    parser.add_argument("--overrides-json", default=None, help="Optional JSON overrides.")
    parser.add_argument("--out", default="result.json", help="Output path for result.json.")
    parser.add_argument("--status", choices=["completed", "partial", "failed"], default=None)
    args = parser.parse_args()

    try:
        case_data = load_json_optional_strict(args.case_json, "case-json")
        profile = load_json_strict(args.profile, "profile")
        ledger = load_json_strict(args.ledger, "ledger")
        audit = load_json_strict(args.audit, "audit")
        overrides = load_json_optional_strict(args.overrides_json, "overrides-json")
    except ValueError as exc:
        return _emit_error("INVALID_INPUT_JSON", str(exc))

    forbidden = sorted(set(overrides.keys()) & IMMUTABLE_CORE_KEYS)
    if forbidden:
        return _emit_error(
            "FORBIDDEN_OVERRIDE_KEYS",
            f"--overrides-json cannot modify immutable core/evidence keys: {', '.join(forbidden)}",
        )
    if "sources" in overrides:
        ov_src = overrides["sources"]
        if not isinstance(ov_src, list) or not ov_src:
            return _emit_error(
                "FORBIDDEN_EMPTY_SOURCES_OVERRIDE",
                "--overrides-json cannot replace 'sources' with an empty or non-list value.",
            )

    if args.case_json:
        raw_cid = case_data.get("case_id") or case_data.get("id")
        if not isinstance(raw_cid, str) or not raw_cid.strip():
            return _emit_error("MISSING_CASE_ID", f"Explicit --case-json ({args.case_json}) must contain a non-empty 'case_id' or 'id'.")
        case_id = raw_cid.strip()
    else:
        case_id = "local-polish-case"

    ms_path = Path(args.manuscript)
    if not ms_path.exists():
        return _emit_error("MISSING_MANUSCRIPT", f"Polished manuscript file not found: {args.manuscript}")
    ms_text = ms_path.read_text(encoding="utf-8-sig")
    audit_status = audit.get("status", "needs_revision")
    metrics = audit.get("metrics") or {}

    pub_dir = Path(args.public_dir) if args.public_dir else None
    pub_ms = Path(args.public_manuscript).as_posix() if args.public_manuscript else (
        (pub_dir / ms_path.name).as_posix() if pub_dir else ms_path.as_posix()
    )
    pub_ledger = Path(args.public_ledger).as_posix() if args.public_ledger else Path(args.ledger).as_posix()

    def _pub_artifact(local_path: str | None) -> str | None:
        if not local_path:
            return None
        lp = Path(local_path)
        if not lp.exists():
            return None
        return (pub_dir / lp.name).as_posix() if pub_dir else lp.as_posix()

    entries = [e for e in (ledger.get("entries") or []) if isinstance(e, dict)]
    changed_entries = [
        _serialize_entry(e)
        for e in entries
        if (
            e.get("action") == "modified"
            or str(e.get("polished") or "").strip() != str(e.get("original") or "").strip()
        )
    ]
    confirmation_entries = [_serialize_entry(e) for e in entries if e.get("requires_author_confirmation")]

    artifacts = {
        "polished_manuscript": pub_ms if ms_path.exists() else None,
        "polish_ledger_json": pub_ledger if Path(args.ledger).exists() else None,
        "sentence_edit_ledger_md": _pub_artifact(args.ledger_md),
        "terminology_sheet_md": _pub_artifact(args.term_md),
        "author_confirmation_list_md": _pub_artifact(args.confirm_md),
        "polish_audit_json": _pub_artifact(args.audit),
        "polish_audit_md": _pub_artifact(args.audit_md),
    }

    ba = audit.get("before_after_diagnostics") or {}
    default_summary_text = (
        f"Polished academic manuscript '{profile.get('source_file')}' in '{audit.get('target_register')}' register "
        f"({metrics.get('modified_sentences', 0)}/{metrics.get('total_sentences', 0)} sentences modified, "
        f"mean_edit_ratio={metrics.get('mean_edit_ratio_modified', 0.0)*100:.1f}%). "
        f"AnchorConservation={metrics.get('anchor_conservation_rate', 0)*100:.1f}%, "
        f"TerminologyConsistency={metrics.get('terminology_consistency_rate', 0)*100:.1f}%, "
        f"RationaleCompleteness={metrics.get('rationale_completeness_rate', 0)*100:.1f}%, "
        f"StyleIssues={ba.get('style_issues_before', 0)}->{ba.get('style_issues_after', 0)}, "
        f"VariantDrift={ba.get('variant_clusters_before', 0)}->{ba.get('variant_clusters_after', 0)}."
    )
    summary_text = str(overrides["summary"]) if "summary" in overrides else default_summary_text

    target_artifact = {
        "polished_manuscript_path": pub_ms,
        "format": profile.get("format"),
        "target_register": audit.get("target_register"),
        "char_count": len(ms_text),
        "mean_edit_ratio_modified": metrics.get("mean_edit_ratio_modified", 0.0),
    }
    fact_source_mapping = {
        "protected_anchors_conserved": metrics.get("anchors_conserved", 0),
        "protected_anchors_total": metrics.get("anchors_total", 0),
        "before_after_diagnostics": ba,
        "sentence_edit_records": changed_entries,
    }
    version_and_boundaries = {
        "audit_status": audit_status,
        "author_confirmation_items": confirmation_entries,
        "audit_findings": audit.get("findings", []),
        "change_records": changed_entries,
    }

    audit_passed = audit_status == "pass" and bool(ms_text.strip()) and int(metrics.get("total_sentences", 0)) > 0
    provisional_status = "failed" if (not ms_text.strip() or int(metrics.get("total_sentences", 0)) == 0) else ("completed" if audit_passed else "partial")

    pool = {
        "case_id": case_id,
        "status": provisional_status,
        "summary": summary_text,
        "sources": [{"source_file": profile.get("source_file"), "language": profile.get("language")}],
        "target_artifact": target_artifact,
        "polished_manuscript": pub_ms,
        "polished_manuscript_path": pub_ms,
        "polished_text": ms_text,
        "fact_source_mapping": fact_source_mapping,
        "version_and_boundaries": version_and_boundaries,
        "uncertainty": {
            "author_confirmations_flagged": len(confirmation_entries),
            "findings": audit.get("findings", []),
        },
        "change_records": changed_entries,
        "edits": changed_entries,
        "edit_ledger": changed_entries,
        "author_confirmations": confirmation_entries,
        "before_after_diagnostics": ba,
        "artifacts": artifacts,
        "deliverables": artifacts,
        "audit_summary": audit,
        "contract_valid": True,
        "unmapped_required": [],
        "invalid_fields": [],
    }

    contract = case_data.get("output_contract")
    contract_result, unmapped_required = populate_output_contract(
        contract,
        pool,
        overrides=overrides,
        ms_text=ms_text,
        ms_path_str=pub_ms,
        summary_text=summary_text,
        metrics=metrics,
        audit_passed=audit_passed,
    )

    # Assemble full candidate root object before final validation
    result: dict[str, Any] = dict(contract_result)
    core_fields = {
        "case_id": case_id,
        "status": args.status or provisional_status,
        "summary": summary_text,
        "sources": pool["sources"],
        "target_artifact": target_artifact,
        "fact_source_mapping": fact_source_mapping,
        "version_and_boundaries": version_and_boundaries,
        "uncertainty": pool["uncertainty"],
        "change_records": changed_entries,
        "author_confirmations": confirmation_entries,
        "artifacts": artifacts,
        "audit_summary": audit,
        "contract_valid": True,
        "unmapped_required": unmapped_required,
        "invalid_fields": [],
    }
    result.update(core_fields)
    if overrides:
        # Overrides can adapt shape-adaptable fields (immutable keys were already blocked above)
        result.update(overrides)

    # Validate the EXACT final object against `output_contract`
    invalid_fields = validate_final_contract(result, contract)
    contract_valid = (len(unmapped_required) == 0) and (len(invalid_fields) == 0)

    # SSOT honest status: NEVER allow `--status` to upgrade a failed/partial run into `completed`
    if not ms_text.strip() or int(metrics.get("total_sentences", 0)) == 0:
        computed_status = "failed"
    elif audit_status != "pass" or not contract_valid:
        computed_status = "partial"
    else:
        computed_status = "completed"

    rank = {"failed": 0, "partial": 1, "completed": 2}
    if args.status:
        if rank[args.status] > rank[computed_status]:
            return _emit_error(
                "FORBIDDEN_STATUS_UPGRADE",
                f"Cannot override status to '{args.status}' when honest computed status is '{computed_status}'.",
            )
        honest_status = args.status
    else:
        honest_status = computed_status

    result["status"] = honest_status
    result["contract_valid"] = contract_valid
    result["unmapped_required"] = unmapped_required
    result["invalid_fields"] = invalid_fields

    # Final validation after injecting `status` & diagnostic keys (never clear self-referential failures back to [])
    post_invalid = validate_final_contract(result, contract)
    if post_invalid:
        merged_invalid = list(dict.fromkeys([*invalid_fields, *post_invalid]))
        result["invalid_fields"] = merged_invalid
        result["contract_valid"] = False
        if not args.status and result["status"] == "completed":
            result["status"] = "partial"
            honest_status = "partial"

    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_bytes(json.dumps(result, ensure_ascii=False, indent=2).encode("utf-8"))

    print(
        json.dumps(
            {
                "status": "written",
                "out": out_path.as_posix(),
                "case_id": case_id,
                "honest_status": honest_status,
                "contract_valid": contract_valid,
                "unmapped_required": unmapped_required,
                "invalid_fields": invalid_fields,
                "modified_sentences": metrics.get("modified_sentences", 0),
                "audit_status": audit_status,
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
