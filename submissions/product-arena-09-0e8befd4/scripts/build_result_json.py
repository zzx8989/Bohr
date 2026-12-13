#!/usr/bin/env python3
"""Assemble `/app/output/result.json` compliant with Harbor runtime contract for Reading 14 (Nanopublication).

Guarantees:
- Never fabricates values for unmapped `output_contract` fields or copies schema meta-keys verbatim.
- Never defaults missing audit or failed exports to `status="completed"`.
- Protects `case_id` and honest `status` against unsafe overrides or malformed JSON inputs.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

_SCRIPT_DIR = str(Path(__file__).resolve().parent)
if _SCRIPT_DIR not in sys.path:
    sys.path.insert(0, _SCRIPT_DIR)

from nanopub_common import deep_merge_dicts

STATUS_RANK: dict[str, int] = {"failed": 0, "partial": 1, "completed": 2}

META_CONTRACT_KEYS = {
    "$schema",
    "additionalProperties",
    "allOf",
    "description",
    "fields",
    "format",
    "notes",
    "optional",
    "properties",
    "required",
    "required_fields",
    "required_files",
    "schema_version",
    "title",
    "type",
}


def load_json_dict(path: str | None, label: str) -> tuple[dict[str, Any], str | None]:
    if not path:
        return {}, None
    p = Path(path)
    if not p.exists():
        return {}, f"Missing {label} file: {p.as_posix()}"
    try:
        obj = json.loads(p.read_text(encoding="utf-8-sig"))
    except Exception as exc:
        return {}, f"Malformed JSON in {label} ({p.as_posix()}): {type(exc).__name__}: {exc}"
    if not isinstance(obj, dict):
        return {}, f"Expected JSON object in {label} ({p.as_posix()}), got {type(obj).__name__}"
    return obj, None


def existing_posix(path: str | None) -> str | None:
    if not path:
        return None
    p = Path(path)
    return p.as_posix() if p.exists() else None


def verify_export_files(
    jsonld_path: str | None,
    trig_path: str | None,
    nq_path: str | None,
    export_summary: dict[str, Any],
    np_count: int,
) -> list[str]:
    issues: list[str] = []
    if export_summary:
        if export_summary.get("status") != "ok":
            issues.append(f"export_summary status is '{export_summary.get('status')}'")
        rdf_chk = export_summary.get("rdf_roundtrip_check") or {}
        if rdf_chk and not rdf_chk.get("valid"):
            issues.append("export_summary rdf_roundtrip_check.valid is false")

    if np_count > 0:
        if jsonld_path:
            p = Path(jsonld_path)
            if not p.exists() or p.stat().st_size == 0:
                issues.append("missing or empty nanopubs.jsonld")
            else:
                try:
                    j = json.loads(p.read_text(encoding="utf-8-sig"))
                    if not isinstance(j, dict) or not isinstance(j.get("@graph"), list) or len(j["@graph"]) == 0:
                        issues.append("nanopubs.jsonld lacks non-empty @graph")
                except Exception as exc:
                    issues.append(f"invalid nanopubs.jsonld: {type(exc).__name__}")
        if trig_path:
            p = Path(trig_path)
            if not p.exists() or p.stat().st_size == 0 or "{" not in p.read_text(encoding="utf-8-sig"):
                issues.append("missing or invalid nanopubs.trig")
        if nq_path:
            p = Path(nq_path)
            if not p.exists() or p.stat().st_size == 0:
                issues.append("missing or empty nanopubs.nq")
    return issues


def _has_nested_schema(spec: Any) -> bool:
    if not isinstance(spec, dict):
        return False
    return (
        isinstance(spec.get("properties"), dict)
        or isinstance(spec.get("fields"), dict)
        or isinstance(spec.get("allOf"), list)
    )


def resolve_contract_schema(
    contract: Any,
    pool: dict[str, Any],
    prefix: str = "",
) -> tuple[dict[str, Any], list[str], list[str]]:
    """Recursively evaluate flat/nested/JSON-Schema/Harbor `output_contract` distinguishing required vs optional."""
    populated: dict[str, Any] = {}
    unmapped_required: list[str] = []
    unmapped_optional: list[str] = []

    if contract is None:
        return populated, unmapped_required, unmapped_optional

    if isinstance(contract, list):
        for item in contract:
            if isinstance(item, str) and item.strip():
                k = item.strip()
                p = f"{prefix}.{k}" if prefix else k
                if k in pool:
                    populated[k] = pool[k]
                else:
                    populated[k] = None
                    unmapped_required.append(p)
        return populated, unmapped_required, unmapped_optional

    if not isinstance(contract, dict):
        return populated, unmapped_required, unmapped_optional

    if isinstance(contract.get("allOf"), list):
        for branch in contract["allOf"]:
            b_pop, b_req, b_opt = resolve_contract_schema(branch, pool, prefix=prefix)
            populated.update(b_pop)
            unmapped_required.extend(b_req)
            unmapped_optional.extend(b_opt)

    props = contract.get("properties") if isinstance(contract.get("properties"), dict) else None
    fields = contract.get("fields") if isinstance(contract.get("fields"), dict) else None
    explicit_req_list = [
        r.strip()
        for r in ((contract.get("required") or []) + (contract.get("required_fields") or []))
        if isinstance(r, str) and r.strip()
    ]
    explicit_req_set = set(explicit_req_list)

    # Determine keys and whether each is required at this schema level
    entries: list[tuple[str, Any, bool]] = []
    seen_keys: set[str] = set()

    if props is not None:
        has_req_decl = "required" in contract or "required_fields" in contract
        for k, spec in props.items():
            if not isinstance(k, str):
                continue
            seen_keys.add(k)
            is_req = (k in explicit_req_set) if has_req_decl else bool(isinstance(spec, dict) and spec.get("required") is True)
            entries.append((k, spec, is_req))

    if fields is not None:
        for k, spec in fields.items():
            if not isinstance(k, str) or k in seen_keys:
                continue
            seen_keys.add(k)
            is_opt = isinstance(spec, dict) and (spec.get("optional") is True or spec.get("required") is False)
            is_req = (k in explicit_req_set) if explicit_req_set else (not is_opt)
            entries.append((k, spec, is_req))

    # Any keys listed in required / required_fields not already in properties/fields
    for k in explicit_req_list:
        if k not in seen_keys:
            seen_keys.add(k)
            entries.append((k, contract.get(k), True))

    # Direct Harbor flat/sibling keys on contract root (skipping JSON Schema meta keywords)
    is_pure_json_schema = "$schema" in contract or (props is not None and contract.get("type") == "object")
    if not is_pure_json_schema:
        for k, spec in contract.items():
            if not isinstance(k, str) or k in META_CONTRACT_KEYS or k in seen_keys:
                continue
            seen_keys.add(k)
            is_opt = isinstance(spec, dict) and (spec.get("optional") is True or spec.get("required") is False)
            entries.append((k, spec, not is_opt))

    for k, spec, is_req in entries:
        path = f"{prefix}.{k}" if prefix else k
        if k in pool:
            val = pool[k]
            if isinstance(val, dict) and _has_nested_schema(spec):
                sub_pop, sub_req, sub_opt = resolve_contract_schema(spec, val, prefix=path)
                merged = dict(val)
                merged.update(sub_pop)
                populated[k] = merged
                unmapped_required.extend(sub_req)
                unmapped_optional.extend(sub_opt)
            else:
                populated[k] = val
        elif _has_nested_schema(spec):
            sub_pop, sub_req, sub_opt = resolve_contract_schema(spec, {}, prefix=path)
            if is_req:
                if sub_req:
                    unmapped_required.extend(sub_req)
                else:
                    unmapped_required.append(path)
                populated[k] = sub_pop if sub_pop else None
            else:
                unmapped_optional.append(path)
                unmapped_optional.extend(sub_opt)
        else:
            if is_req:
                populated[k] = None
                unmapped_required.append(path)
            else:
                unmapped_optional.append(path)

    return (
        populated,
        list(dict.fromkeys(unmapped_required)),
        list(dict.fromkeys(unmapped_optional)),
    )


def main() -> int:
    parser = argparse.ArgumentParser(description="Build Harbor-compliant result.json for Nanopublication.")
    parser.add_argument("--case-json", default=None, help="Optional path to /input/case.json.")
    parser.add_argument("--passages", default=None, help="Optional path to source_passages.json.")
    parser.add_argument("--nanopubs", default=None, help="Optional path to nanopubs.json.")
    parser.add_argument("--audit", default=None, help="Optional path to nanopub_audit.json.")
    parser.add_argument("--export-summary", default=None, help="Optional path to export_summary.json.")
    parser.add_argument("--jsonld", default=None, help="Optional path to nanopubs.jsonld.")
    parser.add_argument("--trig", default=None, help="Optional path to nanopubs.trig.")
    parser.add_argument("--nq", default=None, help="Optional path to nanopubs.nq (W3C N-Quads).")
    parser.add_argument("--report-md", default=None, help="Optional path to nanopubs_report.md.")
    parser.add_argument("--overrides-json", default=None, help="Optional JSON overrides to merge (cannot forge status/case_id).")
    parser.add_argument("--out", default="result.json", help="Output path for result.json.")
    parser.add_argument(
        "--status",
        choices=["completed", "partial", "failed"],
        default=None,
        help="Explicit honest status override.",
    )
    args = parser.parse_args()

    stage_errors: list[str] = []
    case_data, err = load_json_dict(args.case_json, "case_json")
    if err:
        stage_errors.append(err)
    pas_data, err = load_json_dict(args.passages, "passages")
    if err:
        stage_errors.append(err)
    np_data, err = load_json_dict(args.nanopubs, "nanopubs")
    if err:
        stage_errors.append(err)
    audit_data, err = load_json_dict(args.audit, "audit")
    if err:
        stage_errors.append(err)
    export_summary, err = load_json_dict(args.export_summary, "export_summary")
    if err:
        stage_errors.append(err)
    overrides, err = load_json_dict(args.overrides_json, "overrides_json")
    if err:
        stage_errors.append(err)

    raw_case_id = case_data.get("case_id") or case_data.get("id") or pas_data.get("case_id") or np_data.get("case_id")
    if args.case_json and not raw_case_id:
        stage_errors.append("case.json provided without case_id/id")
        case_id = "missing-case-id"
    else:
        case_id = str(raw_case_id or "local-nanopub-case")

    nps_raw = np_data.get("nanopublications") or []
    nps: list[dict[str, Any]] = [dict(n) for n in nps_raw if isinstance(n, dict)]
    unresolved = np_data.get("unresolved_or_rejected_claims") or []

    audit_executed = bool(audit_data) and "audit_status" in audit_data
    audit_status = str(audit_data.get("audit_status") or "not_executed")
    audit_summary = audit_data.get("summary") or {}
    pas_warnings = pas_data.get("document_boundaries") or pas_data.get("warnings") or []
    pas_backend = pas_data.get("extraction_backend")

    if not audit_executed:
        stage_errors.append("audit_not_executed")
    elif audit_status != "pass":
        stage_errors.append(f"audit_status={audit_status}")

    if pas_backend in ("missing_input", "contamination_rejected", "unavailable"):
        stage_errors.append(f"extraction_backend={pas_backend}")

    export_issues = verify_export_files(args.jsonld, args.trig, args.nq, export_summary, len(nps))
    stage_errors.extend(export_issues)

    # Mark verified_by_audit on copied nanopubs only when audit actually ran and found 0 errors for that NP
    per_np_err_ids = {
        f.get("np_id")
        for f in (audit_data.get("findings") or [])
        if isinstance(f, dict) and f.get("severity") == "error" and f.get("np_id")
    }
    if audit_executed:
        for n in nps:
            pub = dict(n.get("pubinfo") or {})
            if n.get("np_id") in per_np_err_ids or audit_status != "pass":
                pub["review_status"] = "audit_failed" if n.get("np_id") in per_np_err_ids else "collection_audit_failed"
            else:
                pub["review_status"] = "verified_by_audit"
            n["pubinfo"] = pub

    src_doc = np_data.get("source_document") or pas_data.get("source_document") or {}
    artifacts = {
        "nanopubs_json": existing_posix(args.nanopubs),
        "nanopubs_jsonld": existing_posix(args.jsonld),
        "nanopubs_trig": existing_posix(args.trig),
        "nanopubs_nq": existing_posix(args.nq),
        "nanopubs_report_md": existing_posix(args.report_md),
        "nanopub_audit_json": existing_posix(args.audit),
        "source_passages_json": existing_posix(args.passages),
        "export_summary_json": existing_posix(args.export_summary),
    }

    has_high_pas_boundary = any(isinstance(w, dict) and w.get("severity") == "high" for w in pas_warnings)

    # Build temporary pool before contract check so unmapped_contract_fields can affect status
    reading_result = {
        "source_document": src_doc,
        "nanopublication_count": len(nps),
        "trusty_uri_count": sum(1 for n in nps if n.get("trusty_hash")),
        "nanopublications": nps,
        "unresolved_or_rejected_claims": unresolved,
        "export_formats": [k for k in ("nanopubs_json", "nanopubs_jsonld", "nanopubs_trig", "nanopubs_nq") if artifacts.get(k)],
    }
    evidence_and_boundaries = {
        "source_metadata": src_doc,
        "case_reference_metadata": pas_data.get("case_reference_metadata"),
        "unresolved_or_rejected_claims": unresolved,
        "passage_extraction_warnings": pas_warnings,
        "audit_pillar_metrics": audit_data.get("pillar_metrics", {}),
        "audit_findings": audit_data.get("findings", []),
        "stage_errors": stage_errors,
    }

    prelim_pool: dict[str, Any] = {
        "case_id": case_id,
        "status": "pending",
        "summary": "",
        "result_summary": "",
        "reading_result": reading_result,
        "nanopublications": nps,
        "claims": nps,
        "assertions": [n.get("assertion") for n in nps],
        "sources": [src_doc] if src_doc else [],
        "source_document": src_doc,
        "evidence_and_boundaries": evidence_and_boundaries,
        "boundaries": evidence_and_boundaries,
        "uncertainty": {},
        "change_records": [],
        "run_status": {},
        "unresolved_or_rejected_claims": unresolved,
        "unresolved": unresolved,
        "artifacts": artifacts,
        "audit_summary": audit_data,
        "export_summary": export_summary,
    }
    if overrides:
        for k, v in overrides.items():
            if k in ("case_id", "status") or v is None:
                continue
            if isinstance(v, dict) and isinstance(prelim_pool.get(k), dict):
                prelim_pool[k] = deep_merge_dicts(prelim_pool[k], v)
            else:
                prelim_pool[k] = v
    _, unmapped_contract_fields, unmapped_optional_fields = resolve_contract_schema(case_data.get("output_contract"), prelim_pool)
    if unmapped_contract_fields:
        stage_errors.append(f"unmapped_output_contract_fields={unmapped_contract_fields}")

    if pas_backend in ("missing_input", "contamination_rejected", "unavailable"):
        computed_status = "failed"
    elif not nps:
        computed_status = "partial" if (unresolved and (pas_data.get("passages") or [])) else "failed"
    elif (
        not audit_executed
        or audit_status != "pass"
        or has_high_pas_boundary
        or export_issues
        or unmapped_contract_fields
        or (args.case_json and case_id == "missing-case-id")
    ):
        computed_status = "partial"
    else:
        computed_status = "completed"

    blocked_status_upgrade: str | None = None
    if args.status:
        if STATUS_RANK[args.status] <= STATUS_RANK[computed_status]:
            honest_status = args.status
        else:
            honest_status = computed_status
            blocked_status_upgrade = f"Requested --status '{args.status}' cannot override computed '{computed_status}'."
            stage_errors.append(f"blocked_status_upgrade:{args.status}->{computed_status}")
    else:
        honest_status = computed_status

    summary_text = (
        f"Decomposed {len(nps)} atomic, provenance-bound Nanopublication(s) from source '{src_doc.get('source_id')}' "
        f"({src_doc.get('title')}), with {len(unresolved)} explicit unresolved/unreported boundary item(s). "
        f"Audit status: {audit_status} (errors={audit_summary.get('error_count', 0)}, warnings={audit_summary.get('warning_count', 0)})."
    )

    uncertainty = {
        "unresolved_or_rejected_claims": unresolved,
        "low_confidence_or_indirect_count": sum(
            1
            for n in nps
            if (n.get("provenance") or {}).get("evidence_type") != "direct_evidence"
            or (n.get("provenance") or {}).get("confidence") in {"low", "unverifiable"}
        ),
        "warnings": pas_warnings + [f for f in (audit_data.get("findings") or []) if isinstance(f, dict) and f.get("severity") == "warning"],
        "stage_errors": stage_errors,
        "unmapped_contract_fields": unmapped_contract_fields,
        "optional_unmapped_contract_fields": unmapped_optional_fields,
    }
    if blocked_status_upgrade:
        uncertainty["blocked_status_upgrade"] = blocked_status_upgrade
    change_records = [
        {
            "stage": "passage_indexing",
            "backend": pas_backend,
            "passage_count": len(pas_data.get("passages") or []),
            "candidate_claim_count": (pas_data.get("summary_stats") or {}).get(
                "high_value_claim_sentences", len(pas_data.get("candidate_claims") or [])
            ),
        },
        {
            "stage": "atomic_decomposition_and_audit",
            "nanopublication_count": len(nps),
            "audit_executed": audit_executed,
            "audit_status": audit_status,
        },
        {
            "stage": "rdf_export",
            "export_summary_status": export_summary.get("status"),
            "jsonld_ready": bool(artifacts["nanopubs_jsonld"]),
            "trig_ready": bool(artifacts["nanopubs_trig"]),
            "nquads_ready": bool(artifacts["nanopubs_nq"]),
            "export_issues": export_issues,
        },
    ]
    run_status = {
        "status": honest_status,
        "audit_status": audit_status,
        "manual_takeover_needed": honest_status != "completed" or len(unresolved) > 0,
        "reason": "All atomic Nanopublications passed 4-subgraph, controlled vocabulary, verbatim evidence, and export checks."
        if honest_status == "completed"
        else f"Status is '{honest_status}' (issues: {stage_errors}); review evidence_and_boundaries and uncertainty.",
    }

    final_pool = {
        **prelim_pool,
        "status": honest_status,
        "summary": summary_text,
        "result_summary": summary_text,
        "uncertainty": uncertainty,
        "change_records": change_records,
        "run_status": run_status,
    }
    result, _, _ = resolve_contract_schema(case_data.get("output_contract"), final_pool)
    harbor_defaults: dict[str, Any] = {
        "case_id": case_id,
        "status": honest_status,
        "summary": summary_text,
        "sources": [src_doc] if src_doc else [],
        "reading_result": reading_result,
        "evidence_and_boundaries": evidence_and_boundaries,
        "uncertainty": uncertainty,
        "change_records": change_records,
        "artifacts": artifacts,
        "run_status": run_status,
    }
    for hk, hv in harbor_defaults.items():
        if hk in ("case_id", "status"):
            result[hk] = hv
        elif hk not in result or result[hk] is None:
            result[hk] = hv
        elif isinstance(result[hk], dict) and isinstance(hv, dict):
            # Preserve all contract-resolved nested keys while backfilling missing Harbor keys
            result[hk] = deep_merge_dicts(hv, result[hk])

    if overrides:
        blocked_override_keys: list[str] = []
        for k, v in overrides.items():
            if k == "case_id":
                if v != case_id:
                    blocked_override_keys.append("case_id")
                continue
            if k == "status":
                if not isinstance(v, str) or v not in STATUS_RANK or STATUS_RANK[v] > STATUS_RANK[honest_status]:
                    blocked_override_keys.append("status")
                    continue
                if v != honest_status:
                    honest_status = v
                    result["status"] = v
                    if isinstance(result.get("run_status"), dict):
                        result["run_status"]["status"] = v
                        result["run_status"]["manual_takeover_needed"] = True
                continue
            if isinstance(v, dict) and isinstance(result.get(k), dict):
                result[k] = deep_merge_dicts(result[k], v)
            else:
                result[k] = v
        if blocked_override_keys and isinstance(result.get("uncertainty"), dict):
            result["uncertainty"]["blocked_overrides"] = blocked_override_keys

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
                "nanopublication_count": len(nps),
                "audit_status": audit_status,
                "unmapped_contract_fields": unmapped_contract_fields,
                "stage_errors": stage_errors,
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
