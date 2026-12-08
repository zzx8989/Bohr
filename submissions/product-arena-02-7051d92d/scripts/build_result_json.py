#!/usr/bin/env python3
"""Assemble `/app/output/result.json` compliant with Harbor runtime contract for Writing 02 (Academic Polishing)."""

from __future__ import annotations

import sys

sys.dont_write_bytecode = True

import argparse
import json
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
    parser.add_argument("--overrides-json", default=None, help="Optional JSON overrides.")
    parser.add_argument("--out", default="result.json", help="Output path for result.json.")
    parser.add_argument("--status", choices=["completed", "partial", "failed"], default=None)
    args = parser.parse_args()

    case_data = load_json_optional(args.case_json)
    profile = load_json_optional(args.profile)
    ledger = load_json_optional(args.ledger)
    audit = load_json_optional(args.audit)
    overrides = load_json_optional(args.overrides_json)

    case_id = case_data.get("case_id") or case_data.get("id") or "local-polish-case"
    ms_path = Path(args.manuscript)
    ms_text = ms_path.read_text(encoding="utf-8-sig") if ms_path.exists() else ""
    audit_status = audit.get("status", "needs_revision")
    metrics = audit.get("metrics") or {}

    if args.status:
        honest_status = args.status
    elif not ms_text.strip():
        honest_status = "failed"
    elif audit_status != "pass":
        honest_status = "partial"
    else:
        honest_status = "completed"

    entries = ledger.get("entries") or []
    changed_entries = [
        {
            "sentence_id": e.get("sentence_id"),
            "section": e.get("section"),
            "original": e.get("original"),
            "polished": e.get("polished"),
            "edit_ratio": e.get("edit_ratio"),
            "inline_diff": e.get("inline_diff", ""),
            "edit_types": e.get("edit_types", []),
            "rationale": e.get("rationale", ""),
            "requires_author_confirmation": bool(e.get("requires_author_confirmation", False)),
            "author_confirmation_note": e.get("author_confirmation_note", ""),
        }
        for e in entries
        if isinstance(e, dict)
        and (
            e.get("action") == "modified"
            or str(e.get("polished") or "").strip() != str(e.get("original") or "").strip()
        )
    ]

    artifacts = {
        "polished_manuscript": existing_posix(args.manuscript),
        "polish_ledger_json": existing_posix(args.ledger),
        "sentence_edit_ledger_md": existing_posix(args.ledger_md),
        "terminology_sheet_md": existing_posix(args.term_md),
        "author_confirmation_list_md": existing_posix(args.confirm_md),
        "polish_audit_json": existing_posix(args.audit),
        "polish_audit_md": existing_posix(args.audit_md),
    }

    ba = audit.get("before_after_diagnostics") or {}
    summary_text = (
        f"Polished academic manuscript '{profile.get('source_file')}' in '{audit.get('target_register')}' register "
        f"({metrics.get('modified_sentences', 0)}/{metrics.get('total_sentences', 0)} sentences modified, "
        f"mean_edit_ratio={metrics.get('mean_edit_ratio_modified', 0.0)*100:.1f}%). "
        f"AnchorConservation={metrics.get('anchor_conservation_rate', 0)*100:.1f}%, "
        f"TerminologyConsistency={metrics.get('terminology_consistency_rate', 0)*100:.1f}%, "
        f"RationaleCompleteness={metrics.get('rationale_completeness_rate', 0)*100:.1f}%, "
        f"StyleIssues={ba.get('style_issues_before', 0)}->{ba.get('style_issues_after', 0)}, "
        f"VariantDrift={ba.get('variant_clusters_before', 0)}->{ba.get('variant_clusters_after', 0)}."
    )

    target_artifact = {
        "polished_manuscript_path": ms_path.as_posix(),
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
        "author_confirmation_items": [e for e in changed_entries if e["requires_author_confirmation"]],
        "audit_findings": audit.get("findings", []),
        "change_records": changed_entries,
    }

    pool = {
        "case_id": case_id,
        "status": honest_status,
        "summary": summary_text,
        "sources": [{"source_file": profile.get("source_file"), "language": profile.get("language")}],
        "target_artifact": target_artifact,
        "polished_manuscript": ms_path.as_posix(),
        "polished_text": ms_text,
        "fact_source_mapping": fact_source_mapping,
        "version_and_boundaries": version_and_boundaries,
        "uncertainty": {
            "author_confirmations_flagged": metrics.get("author_confirmations_flagged", 0),
            "findings": audit.get("findings", []),
        },
        "change_records": changed_entries,
        "edits": changed_entries,
        "edit_ledger": changed_entries,
        "author_confirmations": version_and_boundaries["author_confirmation_items"],
        "before_after_diagnostics": ba,
        "artifacts": artifacts,
        "deliverables": artifacts,
        "audit_summary": audit,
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
            "change_records": changed_entries,
            "artifacts": artifacts,
            "audit_summary": audit,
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
