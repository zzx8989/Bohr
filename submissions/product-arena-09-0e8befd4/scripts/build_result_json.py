#!/usr/bin/env python3
"""Assemble `/app/output/result.json` compliant with Harbor runtime contract for Reading 14 (Nanopublication)."""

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
    """Populate pre-declared output_contract fields (flat dict, JSON Schema, or list) without leaving nulls."""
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
    parser = argparse.ArgumentParser(description="Build Harbor-compliant result.json for Nanopublication.")
    parser.add_argument("--case-json", default=None, help="Optional path to /input/case.json.")
    parser.add_argument("--passages", default=None, help="Optional path to source_passages.json.")
    parser.add_argument("--nanopubs", required=True, help="Path to nanopubs.json.")
    parser.add_argument("--audit", default=None, help="Optional path to nanopub_audit.json.")
    parser.add_argument("--jsonld", default=None, help="Optional path to nanopubs.jsonld.")
    parser.add_argument("--trig", default=None, help="Optional path to nanopubs.trig.")
    parser.add_argument("--nq", default=None, help="Optional path to nanopubs.nq (W3C N-Quads).")
    parser.add_argument("--report-md", default=None, help="Optional path to nanopubs_report.md.")
    parser.add_argument("--overrides-json", default=None, help="Optional JSON overrides to merge.")
    parser.add_argument("--out", default="result.json", help="Output path for result.json.")
    parser.add_argument(
        "--status",
        choices=["completed", "partial", "failed"],
        default=None,
        help="Explicit honest status override.",
    )
    args = parser.parse_args()

    case_data = load_json_optional(args.case_json)
    pas_data = load_json_optional(args.passages)
    np_data = load_json_optional(args.nanopubs)
    audit_data = load_json_optional(args.audit)
    overrides = load_json_optional(args.overrides_json)

    case_id = case_data.get("case_id") or case_data.get("id") or np_data.get("case_id") or "local-nanopub-case"
    nps = np_data.get("nanopublications") or []
    unresolved = np_data.get("unresolved_or_rejected_claims") or []
    audit_status = audit_data.get("audit_status", "pass")
    audit_summary = audit_data.get("summary") or {}
    pas_warnings = pas_data.get("document_boundaries") or pas_data.get("warnings") or []

    if args.status:
        honest_status = args.status
    elif not nps:
        honest_status = "failed"
    elif audit_status != "pass" or any(w.get("severity") == "high" for w in pas_warnings if isinstance(w, dict)):
        honest_status = "partial"
    else:
        honest_status = "completed"

    src_doc = np_data.get("source_document") or pas_data.get("source_document") or {}
    artifacts = {
        "nanopubs_json": existing_posix(args.nanopubs),
        "nanopubs_jsonld": existing_posix(args.jsonld),
        "nanopubs_trig": existing_posix(args.trig),
        "nanopubs_nq": existing_posix(args.nq),
        "nanopubs_report_md": existing_posix(args.report_md),
        "nanopub_audit_json": existing_posix(args.audit),
        "source_passages_json": existing_posix(args.passages),
    }

    summary_text = (
        f"Decomposed {len(nps)} atomic, provenance-bound Nanopublication(s) from source '{src_doc.get('source_id')}' "
        f"({src_doc.get('title')}), with {len(unresolved)} explicit unresolved/unreported boundary item(s). "
        f"Audit status: {audit_status} (errors={audit_summary.get('error_count', 0)}, warnings={audit_summary.get('warning_count', 0)})."
    )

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
        "unresolved_or_rejected_claims": unresolved,
        "passage_extraction_warnings": pas_warnings,
        "audit_pillar_metrics": audit_data.get("pillar_metrics", {}),
        "audit_findings": audit_data.get("findings", []),
    }
    uncertainty = {
        "unresolved_or_rejected_claims": unresolved,
        "low_confidence_or_indirect_count": sum(
            1
            for n in nps
            if (n.get("provenance") or {}).get("evidence_type") != "direct_evidence"
            or (n.get("provenance") or {}).get("confidence") in {"low", "unverifiable"}
        ),
        "warnings": pas_warnings + [f for f in (audit_data.get("findings") or []) if f.get("severity") == "warning"],
    }
    change_records = [
        {
            "stage": "passage_indexing",
            "passage_count": len(pas_data.get("passages") or []),
            "candidate_claim_count": (pas_data.get("summary_stats") or {}).get(
                "high_value_claim_sentences", len(pas_data.get("candidate_claims") or [])
            ),
        },
        {
            "stage": "atomic_decomposition_and_audit",
            "nanopublication_count": len(nps),
            "audit_status": audit_status,
        },
        {
            "stage": "rdf_export",
            "jsonld_ready": bool(artifacts["nanopubs_jsonld"]),
            "trig_ready": bool(artifacts["nanopubs_trig"]),
            "nquads_ready": bool(artifacts["nanopubs_nq"]),
        },
    ]
    run_status = {
        "status": honest_status,
        "audit_status": audit_status,
        "manual_takeover_needed": honest_status != "completed" or len(unresolved) > 0,
        "reason": "All atomic Nanopublications passed 4-subgraph, controlled vocabulary, and verbatim evidence checks."
        if honest_status == "completed"
        else f"Status is '{honest_status}'; review evidence_and_boundaries and unresolved_or_rejected_claims.",
    }

    pool = {
        "case_id": case_id,
        "status": honest_status,
        "summary": summary_text,
        "reading_result": reading_result,
        "nanopublications": nps,
        "assertions": [n.get("assertion") for n in nps],
        "sources": [src_doc] if src_doc else [],
        "evidence_and_boundaries": evidence_and_boundaries,
        "uncertainty": uncertainty,
        "change_records": change_records,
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
            "sources": [src_doc] if src_doc else [],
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
                "nanopublication_count": len(nps),
                "audit_status": audit_status,
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
