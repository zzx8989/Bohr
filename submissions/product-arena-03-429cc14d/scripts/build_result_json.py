#!/usr/bin/env python3
"""Assemble `/app/output/result.json` compliant with Harbor runtime contract for Writing 04 (Citation Management)."""

from __future__ import annotations

import sys

sys.dont_write_bytecode = True

import argparse
import json
import math
import shutil
from pathlib import Path
from typing import Any

from citation_common import (
    assert_json_finite,
    extract_case_id,
    load_strict_json_object,
    sha256_file,
    sha256_text,
)


RESERVED_RESULT_KEYS = {
    "case_id",
    "status",
    "summary",
    "sources",
    "target_artifact",
    "fact_source_mapping",
    "version_and_boundaries",
    "uncertainty",
    "change_records",
    "artifacts",
    "audit_summary",
    "output_contract_status",
}
STATUS_RANK = {"failed": 0, "partial": 1, "completed": 2}
_SCHEMA_META_KEYS = {"type", "required", "additionalProperties", "$schema", "title", "description"}


def existing_posix(path: str | None) -> str | None:
    if not path:
        return None
    p = Path(path)
    return p.as_posix() if p.exists() else None


def maybe_promote_artifact(path_str: str | None, out_dir: Path) -> str | None:
    """If an artifact lives in a sibling `work/` dir and result.json is in `output/`, copy it to `output/`."""
    if not path_str:
        return None
    src = Path(path_str)
    if not src.exists() or not src.is_file():
        return None
    if out_dir.name == "output" and src.parent.name == "work":
        dst = out_dir / src.name
        if src.resolve() != dst.resolve():
            out_dir.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dst)
        return dst.as_posix()
    return src.as_posix()


def _extract_declared_type(spec: Any) -> Any:
    if isinstance(spec, str) and spec.lower() in {"string", "array", "object", "integer", "number", "boolean", "null"}:
        return spec.lower()
    if isinstance(spec, dict):
        return spec.get("type")
    return None


def _default_for_schema(key: str, spec: Any, summary_text: str) -> Any:
    stype = _extract_declared_type(spec)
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
    if isinstance(spec, dict):
        return dict(spec) if "type" not in spec else None
    if isinstance(spec, list):
        return list(spec)
    return summary_text if any(w in key.lower() for w in ("summary", "overview", "abstract", "description")) else ""


def _adapt_value_for_spec(val: Any, spec: Any, is_required: bool = False) -> Any:
    """Coerce a structured pool value only when output_contract explicitly demands a different JSON type."""
    stype = _extract_declared_type(spec)
    if stype is None:
        return val
    if isinstance(stype, list):
        for t in stype:
            if _value_matches_schema(val, {"type": t}, is_required):
                return val
        stype = stype[0] if stype else None
    if stype == "string":
        if isinstance(val, str):
            return val
        if isinstance(val, list):
            if not val:
                return "None" if is_required else ""
            return "; ".join(str(x) if isinstance(x, str) else json.dumps(x, ensure_ascii=False) for x in val)
        if isinstance(val, dict):
            if not val:
                return "None" if is_required else ""
            return json.dumps(val, ensure_ascii=False)
        return str(val) if val is not None else ""
    if stype == "array":
        if isinstance(val, list):
            return val
        if isinstance(val, dict):
            return [{"key": k, "value": v} for k, v in val.items()]
        return [val] if val is not None else []
    if stype == "object":
        if isinstance(val, dict):
            return val
        if isinstance(val, list):
            return {"items": val}
        return {"value": val} if val is not None else {}
    return val


def _contract_props_and_req(contract: Any) -> tuple[dict[str, Any], set[str]]:
    if not isinstance(contract, dict):
        return {}, set()
    props = (
        contract.get("properties")
        if isinstance(contract.get("properties"), dict)
        else {k: v for k, v in contract.items() if k not in _SCHEMA_META_KEYS}
    )
    req_keys = set(contract.get("required") or []) if isinstance(contract.get("required"), list) else set()
    return props, req_keys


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
        props, req_keys = _contract_props_and_req(contract)
        all_keys = list(props.keys()) + [k for k in req_keys if k not in props]
        for key in all_keys:
            spec = props.get(key)
            is_req = key in req_keys
            if key in ov:
                populated[key] = ov[key]
            elif key in pool:
                populated[key] = _adapt_value_for_spec(pool[key], spec, is_required=is_req)
            else:
                populated[key] = _default_for_schema(key, spec, summary_text)
                missing_fields.append(key)
                if is_req:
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
    if isinstance(spec, str):
        spec = {"type": spec.lower()} if spec.lower() in {"string", "array", "object", "integer", "number", "boolean", "null"} else {}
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
            if any(k not in nested_props for k in val.keys()):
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
    invalid_fields: list[str] = []
    invalid_required: list[str] = []
    if isinstance(contract, dict):
        props, req_keys = _contract_props_and_req(contract)
        all_keys = list(props.keys()) + [k for k in req_keys if k not in props]
        for key in all_keys:
            spec = props.get(key)
            is_req = key in req_keys
            if key not in result or not _value_matches_schema(result[key], spec, is_req):
                invalid_fields.append(key)
                if is_req:
                    invalid_required.append(key)
        add_props = contract.get("additionalProperties", True)
        if add_props is False:
            for k in result.keys():
                if k not in props and k not in req_keys:
                    invalid_fields.append(f"$additional:{k}")
                    invalid_required.append(f"$additional:{k}")
        elif isinstance(add_props, dict):
            for k, v in result.items():
                if k not in props and not _value_matches_schema(v, add_props, is_required=False):
                    invalid_fields.append(k)
    elif isinstance(contract, list):
        for key in contract:
            if isinstance(key, str):
                val = result.get(key)
                if val is None or (isinstance(val, str) and not val.strip()):
                    invalid_fields.append(key)
                    invalid_required.append(key)
    return invalid_fields, invalid_required


def main() -> int:
    parser = argparse.ArgumentParser(description="Build Harbor-compliant result.json for reference & citation management.")
    parser.add_argument("--case-json", default=None, help="Optional path to /input/case.json.")
    parser.add_argument("--library", required=True, help="Path to clean_library.json.")
    parser.add_argument("--mapping", default=None, help="Path to renumber_mapping.json (required unless --early-partial).")
    parser.add_argument("--audit", default=None, help="Path to citation_audit.json (required unless --early-partial).")
    parser.add_argument("--draft", default=None, help="Path to updated manuscript (required unless --early-partial).")
    parser.add_argument("--bib", default=None, help="Optional path to clean_library.bib.")
    parser.add_argument("--refs", default=None, help="Optional path to formatted_references.txt.")
    parser.add_argument("--dedup-report", default=None, help="Optional path to dedup_report.md.")
    parser.add_argument("--audit-md", default=None, help="Optional path to citation_audit.md.")
    parser.add_argument("--links", default=None, help="Optional path to claim_citation_links.json.")
    parser.add_argument("--prescan-json", default=None, help="Optional path to prescan_report.json.")
    parser.add_argument("--prescan-md", default=None, help="Optional path to prescan_report.md.")
    parser.add_argument("--overrides-json", default=None, help="Optional JSON overrides.")
    parser.add_argument("--out", default="result.json", help="Output path for result.json.")
    parser.add_argument("--status", choices=["completed", "partial", "failed"], default=None)
    parser.add_argument("--early-partial", action="store_true", help="Write an honest partial checkpoint before sync/audit completes.")
    args = parser.parse_args()

    try:
        case_data = load_strict_json_object(args.case_json, label="case-json")
        lib_data = load_strict_json_object(args.library, label="library")
        if not args.early_partial:
            if not args.mapping or not args.audit or not args.draft:
                raise ValueError("--mapping, --audit, and --draft are required unless --early-partial is specified.")
        map_data = load_strict_json_object(args.mapping, label="mapping") if args.mapping else {}
        audit_data = load_strict_json_object(args.audit, label="audit") if args.audit else {}
        raw_overrides = load_strict_json_object(args.overrides_json, label="overrides-json")
    except ValueError as exc:
        print(json.dumps({"status": "error", "error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 2

    overrides = {k: v for k, v in raw_overrides.items() if k not in RESERVED_RESULT_KEYS}
    explicit_case_mode = bool(args.case_json)
    resolved_cid = extract_case_id(case_data)
    missing_explicit_case_id = explicit_case_mode and resolved_cid is None
    case_id = resolved_cid if resolved_cid is not None else ("missing-case-id" if explicit_case_mode else "local-citation-case")

    draft_path = Path(args.draft) if args.draft else None
    draft_text = draft_path.read_text(encoding="utf-8-sig") if draft_path and draft_path.exists() else ""
    refs_path = Path(args.refs) if args.refs else None
    refs_text = refs_path.read_text(encoding="utf-8-sig") if refs_path and refs_path.exists() else ""
    dedup_text = Path(args.dedup_report).read_text(encoding="utf-8-sig") if args.dedup_report and Path(args.dedup_report).exists() else ""
    audit_md_text = Path(args.audit_md).read_text(encoding="utf-8-sig") if args.audit_md and Path(args.audit_md).exists() else ""

    lib_sum = lib_data.get("summary") or {}
    map_sum = map_data.get("summary") or {}
    audit_status = audit_data.get("status", "needs_revision")
    audit_metrics = audit_data.get("metrics") or {}
    entries = lib_data.get("entries") or []

    # Verify optional deliverables and content hashes
    missing_declared_artifacts: list[str] = []
    for label_name, p_str in (
        ("draft", args.draft),
        ("refs", args.refs),
        ("bib", args.bib),
        ("dedup_report", args.dedup_report),
        ("audit_md", args.audit_md),
        ("links", args.links),
    ):
        if p_str and not Path(p_str).exists():
            missing_declared_artifacts.append(f"{label_name}:{p_str}")
    if args.refs and refs_path and refs_path.exists() and map_sum.get("final_bibliography_count", 0) > 0 and not refs_text.strip():
        missing_declared_artifacts.append(f"refs_empty:{args.refs}")

    stale_artifacts: list[str] = []
    if not args.early_partial:
        draft_sha = sha256_text(draft_text) if draft_text else ""
        lib_sha = sha256_file(Path(args.library))
        map_sha = sha256_file(Path(args.mapping)) if args.mapping else ""
        map_out_sha = (map_data.get("integrity") or {}).get("output_draft_sha256")
        if map_out_sha and map_out_sha != draft_sha:
            stale_artifacts.append("mapping.output_draft_sha256!=draft")
        aud_hashes = audit_data.get("integrity_hashes") or {}
        if aud_hashes.get("draft_sha256") and aud_hashes["draft_sha256"] != draft_sha:
            stale_artifacts.append("audit.draft_sha256!=draft")
        if aud_hashes.get("library_sha256") and aud_hashes["library_sha256"] != lib_sha:
            stale_artifacts.append("audit.library_sha256!=library")
        if aud_hashes.get("mapping_sha256") and map_sha and aud_hashes["mapping_sha256"] != map_sha:
            stale_artifacts.append("audit.mapping_sha256!=mapping")

    if len(entries) == 0:
        computed_status = "failed"
    elif args.early_partial:
        computed_status = "partial"
    elif not draft_text.strip() or map_sum.get("empty_draft"):
        computed_status = "failed"
    elif (
        audit_status != "pass"
        or audit_metrics.get("claim_links_insufficient", 0) > 0
        or len(map_data.get("unresolved_tokens") or []) > 0
        or bool(missing_declared_artifacts)
        or bool(stale_artifacts)
    ):
        computed_status = "partial"
    else:
        computed_status = "completed"

    honest_status = computed_status
    if args.status and STATUS_RANK[args.status] < STATUS_RANK[honest_status]:
        honest_status = args.status

    out_path = Path(args.out)
    out_dir = out_path.parent
    artifacts: dict[str, Any] = {
        "updated_manuscript": existing_posix(args.draft),
        "clean_library_json": maybe_promote_artifact(args.library, out_dir),
        "clean_library_bib": existing_posix(args.bib),
        "formatted_references": existing_posix(args.refs),
        "renumber_mapping_json": maybe_promote_artifact(args.mapping, out_dir),
        "dedup_report_md": existing_posix(args.dedup_report),
        "citation_audit_json": maybe_promote_artifact(args.audit, out_dir),
        "citation_audit_md": existing_posix(args.audit_md),
    }
    if args.links:
        artifacts["claim_citation_links_json"] = maybe_promote_artifact(args.links, out_dir)
    if args.prescan_json:
        artifacts["prescan_report_json"] = maybe_promote_artifact(args.prescan_json, out_dir)
    if args.prescan_md:
        artifacts["prescan_report_md"] = maybe_promote_artifact(args.prescan_md, out_dir)

    summary_text = (
        f"Deduplicated {lib_sum.get('raw_entry_count', 0)} raw records into "
        f"{lib_sum.get('canonical_entry_count', 0)} canonical entries (blocked {lib_sum.get('near_miss_count', 0)} near-misses), "
        f"synchronized {map_sum.get('in_text_citation_groups_updated', 0)} in-text citation groups in "
        f"'{map_data.get('style')}' ({map_data.get('mode')}) format, audit={audit_status}."
    )

    target_artifact = {
        "updated_manuscript_path": draft_path.as_posix() if draft_path else None,
        "style": map_data.get("style"),
        "mode": map_data.get("mode"),
        "bibliography_count": map_sum.get("final_bibliography_count", 0),
        "char_count": len(draft_text),
    }
    fact_source_mapping = {
        "canonical_bibliography": entries,
        "bibliography_ledger": map_data.get("bibliography_ledger", []),
        "in_text_occurrences": map_data.get("occurrences", []),
    }
    version_and_boundaries: dict[str, Any] = {
        "dedup_near_miss_guards": lib_data.get("near_miss_non_merged", []),
        "unresolved_phantom_tokens": map_data.get("unresolved_tokens", []),
        "uncited_library_entries": map_data.get("uncited_entries", []),
        "audit_findings": audit_data.get("findings", []),
        "missing_declared_artifacts": missing_declared_artifacts,
        "stale_artifacts": stale_artifacts,
    }
    uncertainty_obj: dict[str, Any] = {
        "unresolved_phantom_tokens": map_data.get("unresolved_tokens", []),
        "audit_findings": audit_data.get("findings", []),
        "claim_links_insufficient": audit_metrics.get("claim_links_insufficient", 0),
        "missing_declared_artifacts": missing_declared_artifacts,
        "stale_artifacts": stale_artifacts,
    }
    change_records = [
        {"stage": "ingest_and_dedup", **lib_sum},
        {"stage": "cascade_sync_and_format", **map_sum},
        {"stage": "citation_alignment_audit", "status": audit_status, **audit_metrics},
    ]

    pool: dict[str, Any] = {
        "case_id": case_id,
        "status": honest_status,
        "summary": summary_text,
        "sources": lib_sum.get("source_files", []),
        "target_artifact": target_artifact,
        "updated_manuscript": draft_text,
        "edited_manuscript": draft_text,
        "manuscript": draft_text,
        "manuscript_text": draft_text,
        "formatted_references": refs_text,
        "references_text": refs_text,
        "references": map_data.get("bibliography_ledger", []),
        "bibliography": entries,
        "citations": map_data.get("occurrences", []),
        "citation_mapping": map_data.get("occurrences", []),
        "dedup_report": dedup_text,
        "citation_audit": audit_md_text,
        "fact_source_mapping": fact_source_mapping,
        "version_and_boundaries": version_and_boundaries,
        "uncertainty": uncertainty_obj,
        "change_records": change_records,
        "artifacts": artifacts,
        "audit_summary": audit_data,
    }

    contract_spec = case_data.get("output_contract")
    contract_props, contract_req = _contract_props_and_req(contract_spec)
    closed_root = isinstance(contract_spec, dict) and contract_spec.get("additionalProperties") is False
    result, unmapped_fields, unmapped_required = populate_output_contract(
        contract_spec, pool, summary_text, overrides
    )
    if overrides:
        for ok, ov_val in overrides.items():
            if not closed_root or ok in contract_props or ok in contract_req:
                result[ok] = ov_val

    standard_fields = {
        "case_id": case_id,
        "status": honest_status,
        "summary": summary_text,
        "sources": pool["sources"],
        "target_artifact": target_artifact,
        "fact_source_mapping": fact_source_mapping,
        "version_and_boundaries": version_and_boundaries,
        "uncertainty": uncertainty_obj,
        "change_records": change_records,
        "artifacts": artifacts,
        "audit_summary": audit_data,
    }
    for k, v in standard_fields.items():
        if k in contract_props or k in contract_req:
            result[k] = _adapt_value_for_spec(v, contract_props.get(k), is_required=(k in contract_req))
        elif not closed_root:
            result[k] = v

    if unmapped_fields and honest_status == "completed":
        honest_status = "partial"
        if "status" in result:
            result["status"] = _adapt_value_for_spec(honest_status, contract_props.get("status"), is_required=("status" in contract_req))

    def _run_contract_check() -> tuple[list[str], list[str], bool]:
        inv, inv_req = validate_contract_values(contract_spec, result)
        if missing_explicit_case_id:
            if "case_id" not in inv:
                inv.append("case_id")
            if "case_id" not in inv_req:
                inv_req.append("case_id")
        return inv, inv_req, not (unmapped_required or inv)

    invalid_fields, invalid_required, contract_valid = _run_contract_check()
    if not contract_valid and honest_status == "completed":
        honest_status = "partial"
        if "status" in result:
            result["status"] = _adapt_value_for_spec(honest_status, contract_props.get("status"), is_required=("status" in contract_req))

    version_and_boundaries["unmapped_output_contract_fields"] = unmapped_fields
    version_and_boundaries["invalid_output_contract_fields"] = invalid_fields
    uncertainty_obj["unmapped_output_contract_fields"] = unmapped_fields
    if "version_and_boundaries" in result:
        result["version_and_boundaries"] = _adapt_value_for_spec(
            version_and_boundaries, contract_props.get("version_and_boundaries"), is_required=("version_and_boundaries" in contract_req)
        )
    if "uncertainty" in result:
        result["uncertainty"] = _adapt_value_for_spec(
            uncertainty_obj, contract_props.get("uncertainty"), is_required=("uncertainty" in contract_req)
        )
    if not closed_root:
        result["output_contract_status"] = {
            "contract_valid": contract_valid,
            "unmapped_fields": unmapped_fields,
            "invalid_fields": invalid_fields,
        }

    invalid_fields, invalid_required, contract_valid = _run_contract_check()
    if not closed_root and "output_contract_status" in result:
        result["output_contract_status"]["contract_valid"] = contract_valid
        result["output_contract_status"]["invalid_fields"] = invalid_fields

    assert_json_finite(result, "result")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False), encoding="utf-8")

    print(
        json.dumps(
            {
                "status": "written",
                "out": out_path.as_posix(),
                "case_id": case_id,
                "honest_status": honest_status,
                "canonical_entries": lib_sum.get("canonical_entry_count", 0),
                "audit_status": audit_status,
                "contract_valid": contract_valid,
                "unmapped_output_contract_fields": unmapped_fields,
                "invalid_output_contract_fields": invalid_fields,
                "missing_declared_artifacts": missing_declared_artifacts,
                "stale_artifacts": stale_artifacts,
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    if honest_status == "failed" or not contract_valid:
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
