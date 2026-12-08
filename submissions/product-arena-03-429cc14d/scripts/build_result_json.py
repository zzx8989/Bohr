#!/usr/bin/env python3
"""Assemble `/app/output/result.json` compliant with Harbor runtime contract for Writing 04 (Citation Management)."""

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
    parser = argparse.ArgumentParser(description="Build Harbor-compliant result.json for reference & citation management.")
    parser.add_argument("--case-json", default=None, help="Optional path to /input/case.json.")
    parser.add_argument("--library", required=True, help="Path to clean_library.json.")
    parser.add_argument("--mapping", required=True, help="Path to renumber_mapping.json.")
    parser.add_argument("--audit", required=True, help="Path to citation_audit.json.")
    parser.add_argument("--draft", required=True, help="Path to updated manuscript.")
    parser.add_argument("--bib", default=None, help="Optional path to clean_library.bib.")
    parser.add_argument("--refs", default=None, help="Optional path to formatted_references.txt.")
    parser.add_argument("--dedup-report", default=None, help="Optional path to dedup_report.md.")
    parser.add_argument("--audit-md", default=None, help="Optional path to citation_audit.md.")
    parser.add_argument("--overrides-json", default=None, help="Optional JSON overrides.")
    parser.add_argument("--out", default="result.json", help="Output path for result.json.")
    parser.add_argument("--status", choices=["completed", "partial", "failed"], default=None)
    args = parser.parse_args()

    case_data = load_json_optional(args.case_json)
    lib_data = load_json_optional(args.library)
    map_data = load_json_optional(args.mapping)
    audit_data = load_json_optional(args.audit)
    overrides = load_json_optional(args.overrides_json)

    case_id = case_data.get("case_id") or case_data.get("id") or "local-citation-case"
    draft_path = Path(args.draft)
    draft_text = draft_path.read_text(encoding="utf-8-sig") if draft_path.exists() else ""
    audit_status = audit_data.get("status", "needs_revision")

    if args.status:
        honest_status = args.status
    elif not draft_text.strip():
        honest_status = "failed"
    elif audit_status != "pass":
        honest_status = "partial"
    else:
        honest_status = "completed"

    lib_sum = lib_data.get("summary") or {}
    map_sum = map_data.get("summary") or {}
    artifacts = {
        "updated_manuscript": existing_posix(args.draft),
        "clean_library_json": existing_posix(args.library),
        "clean_library_bib": existing_posix(args.bib),
        "formatted_references": existing_posix(args.refs),
        "renumber_mapping_json": existing_posix(args.mapping),
        "dedup_report_md": existing_posix(args.dedup_report),
        "citation_audit_json": existing_posix(args.audit),
        "citation_audit_md": existing_posix(args.audit_md),
    }

    summary_text = (
        f"Deduplicated {lib_sum.get('raw_entry_count', 0)} raw records into "
        f"{lib_sum.get('canonical_entry_count', 0)} canonical entries (blocked {lib_sum.get('near_miss_count', 0)} near-misses), "
        f"synchronized {map_sum.get('in_text_citation_groups_updated', 0)} in-text citation groups in "
        f"'{map_data.get('style')}' ({map_data.get('mode')}) format, audit={audit_status}."
    )

    target_artifact = {
        "updated_manuscript_path": draft_path.as_posix(),
        "style": map_data.get("style"),
        "mode": map_data.get("mode"),
        "bibliography_count": map_sum.get("final_bibliography_count", 0),
        "char_count": len(draft_text),
    }
    fact_source_mapping = {
        "canonical_bibliography": lib_data.get("entries", []),
        "bibliography_ledger": map_data.get("bibliography_ledger", []),
        "in_text_occurrences": map_data.get("occurrences", []),
    }
    version_and_boundaries = {
        "dedup_near_miss_guards": lib_data.get("near_miss_non_merged", []),
        "unresolved_phantom_tokens": map_data.get("unresolved_tokens", []),
        "uncited_library_entries": map_data.get("uncited_entries", []),
        "audit_findings": audit_data.get("findings", []),
    }
    change_records = [
        {"stage": "ingest_and_dedup", **lib_sum},
        {"stage": "cascade_sync_and_format", **map_sum},
        {"stage": "citation_alignment_audit", "status": audit_status, **audit_data.get("metrics", {})},
    ]

    refs_text = Path(args.refs).read_text(encoding="utf-8-sig") if args.refs and Path(args.refs).exists() else ""
    pool = {
        "case_id": case_id,
        "status": honest_status,
        "summary": summary_text,
        "sources": lib_sum.get("source_files", []),
        "target_artifact": target_artifact,
        "updated_manuscript": draft_text,
        "manuscript": draft_text,
        "formatted_references": refs_text,
        "references": map_data.get("bibliography_ledger", []),
        "bibliography": lib_data.get("entries", []),
        "citations": map_data.get("occurrences", []),
        "fact_source_mapping": fact_source_mapping,
        "version_and_boundaries": version_and_boundaries,
        "uncertainty": {
            "unresolved_phantom_tokens": map_data.get("unresolved_tokens", []),
            "audit_findings": audit_data.get("findings", []),
        },
        "change_records": change_records,
        "artifacts": artifacts,
        "audit_summary": audit_data,
    }

    result = populate_output_contract(case_data.get("output_contract"), pool, summary_text)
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
                "canonical_entries": lib_sum.get("canonical_entry_count", 0),
                "audit_status": audit_status,
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
