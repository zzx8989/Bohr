#!/usr/bin/env python3
"""Assemble `/app/output/result.json` compliant with Harbor runtime contract for Reading 03 (Literature Translation)."""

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
    parser = argparse.ArgumentParser(description="Build Harbor-compliant result.json for scientific paper translation.")
    parser.add_argument("--case-json", default=None, help="Optional path to /input/case.json.")
    parser.add_argument("--segments", required=True, help="Path to segments.json.")
    parser.add_argument("--glossary", required=True, help="Path to locked glossary.json.")
    parser.add_argument("--bilingual", required=True, help="Path to bilingual_segments.json.")
    parser.add_argument("--audit", required=True, help="Path to translation_audit.json.")
    parser.add_argument("--bilingual-md", default=None, help="Optional path to bilingual_translation.md.")
    parser.add_argument("--clean-md", default=None, help="Optional path to translated_manuscript.md.")
    parser.add_argument("--overrides-json", default=None, help="Optional JSON overrides.")
    parser.add_argument("--out", default="result.json", help="Output path for result.json.")
    parser.add_argument("--status", choices=["completed", "partial", "failed"], default=None)
    args = parser.parse_args()

    case_data = load_json_optional(args.case_json)
    seg_data = load_json_optional(args.segments)
    gl_data = load_json_optional(args.glossary)
    bi_data = load_json_optional(args.bilingual)
    audit_data = load_json_optional(args.audit)
    overrides = load_json_optional(args.overrides_json)

    case_id = case_data.get("case_id") or case_data.get("id") or seg_data.get("case_id") or "local-translation-case"
    overall = audit_data.get("overall_status", "needs_revision")
    crit_cnt = int(audit_data.get("critical_or_high_issue_count", 0))
    src_boundaries = seg_data.get("source_boundaries") or []

    if args.status:
        honest_status = args.status
    elif overall == "failed" or not (bi_data.get("segments") or []):
        honest_status = "failed"
    elif crit_cnt > 0 or bool(src_boundaries) or overall != "pass":
        honest_status = "partial"
    else:
        honest_status = "completed"

    metrics = audit_data.get("metrics") or {}
    terms = gl_data.get("terms") or gl_data.get("locked_terms") or []
    uncertain_list = (audit_data.get("pillar_4_verifiability") or {}).get("uncertain_terms_and_sentences") or []

    artifacts = {
        "bilingual_segments_json": existing_posix(args.bilingual),
        "bilingual_translation_md": existing_posix(args.bilingual_md),
        "translated_manuscript_md": existing_posix(args.clean_md),
        "locked_glossary_json": existing_posix(args.glossary),
        "translation_audit_json": existing_posix(args.audit),
        "segments_json": existing_posix(args.segments),
    }

    summary_text = (
        f"Completed terminology-locked bilingual translation for '{seg_data.get('source_file')}' "
        f"({len(bi_data.get('segments') or [])} segments, {len(terms)} glossary entries). "
        f"Coverage={metrics.get('segment_coverage_rate', 0)*100:.1f}%, "
        f"TerminologyConsistency={metrics.get('term_consistency_rate', 0)*100:.1f}%, "
        f"InvariantConservation={metrics.get('invariant_conservation_rate', 0)*100:.1f}%."
    )

    reading_result = {
        "source_file": seg_data.get("source_file"),
        "segment_count": len(bi_data.get("segments") or []),
        "locked_glossary": terms,
        "bilingual_segments": bi_data.get("segments") or [],
        "metrics": metrics,
    }
    evidence_and_boundaries = {
        "source_boundaries": src_boundaries,
        "locator_provenance_rate": metrics.get("locator_provenance_rate"),
        "uncertain_terms_and_sentences": uncertain_list,
        "audit_pillars": {
            "completeness": audit_data.get("pillar_1_completeness", {}),
            "terminology": audit_data.get("pillar_2_terminology", {}),
            "relations_and_invariants": audit_data.get("pillar_3_relations_and_invariants", {}),
        },
    }
    uncertainty = {
        "uncertain_item_count": len(uncertain_list),
        "uncertain_terms_and_sentences": uncertain_list,
        "source_boundaries": src_boundaries,
    }
    change_records = [
        {
            "stage": "segmentation_and_term_extraction",
            "expected_segments": len(seg_data.get("segments") or []),
            "glossary_terms": len(terms),
        },
        {
            "stage": "bilingual_verification",
            "overall_status": overall,
            "critical_or_high_issues": crit_cnt,
            "medium_warnings": audit_data.get("medium_warning_count", 0),
        },
    ]
    run_status = {
        "status": honest_status,
        "audit_overall_status": overall,
        "manual_takeover_needed": honest_status != "completed" or len(uncertain_list) > 0,
        "reason": "All completeness, terminology, invariant, and locator checks passed."
        if honest_status == "completed"
        else f"Status is '{honest_status}' ({crit_cnt} critical/high issues, {len(src_boundaries)} source boundary warnings).",
    }

    pool = {
        "case_id": case_id,
        "status": honest_status,
        "summary": summary_text,
        "sources": [{"source_file": seg_data.get("source_file"), "backend": seg_data.get("backend")}],
        "reading_result": reading_result,
        "translation": reading_result,
        "glossary": terms,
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
                "segment_count": len(bi_data.get("segments") or []),
                "audit_status": overall,
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
