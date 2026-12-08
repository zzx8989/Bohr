#!/usr/bin/env python3
"""Assemble `/app/output/result.json` compliant with Harbor runtime contract for Writing 08 (Intro & Related Work)."""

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
    parser = argparse.ArgumentParser(description="Build Harbor-compliant result.json for Intro & Related Work.")
    parser.add_argument("--case-json", default=None, help="Optional path to /input/case.json.")
    parser.add_argument("--catalog", required=True, help="Path to material_catalog.json.")
    parser.add_argument("--blueprint", default=None, help="Optional path to argument_blueprint.json.")
    parser.add_argument("--audit", required=True, help="Path to intro_audit.json.")
    parser.add_argument("--draft", required=True, help="Path to drafted Intro & Related Work (.md/.tex).")
    parser.add_argument("--audit-md", default=None, help="Optional path to intro_audit.md.")
    parser.add_argument("--overrides-json", default=None, help="Optional JSON overrides.")
    parser.add_argument("--out", default="result.json", help="Output path for result.json.")
    parser.add_argument("--status", choices=["completed", "partial", "failed"], default=None)
    args = parser.parse_args()

    case_data = load_json_optional(args.case_json)
    cat_data = load_json_optional(args.catalog)
    bp_data = load_json_optional(args.blueprint)
    audit_data = load_json_optional(args.audit)
    overrides = load_json_optional(args.overrides_json)

    case_id = case_data.get("case_id") or case_data.get("id") or "local-intro-case"
    draft_path = Path(args.draft)
    draft_text = draft_path.read_text(encoding="utf-8-sig") if draft_path.exists() else ""
    audit_status = audit_data.get("status", "needs_revision")
    mat_gaps = cat_data.get("material_gaps") or []
    high_gap = any(g.get("severity") == "high" for g in mat_gaps if isinstance(g, dict))

    if args.status:
        honest_status = args.status
    elif not draft_text.strip():
        honest_status = "failed"
    elif audit_status != "pass" or high_gap:
        honest_status = "partial"
    else:
        honest_status = "completed"

    metrics = audit_data.get("metrics") or {}
    artifacts = {
        "intro_and_related_work_draft": existing_posix(args.draft),
        "material_catalog_json": existing_posix(args.catalog),
        "argument_blueprint_json": existing_posix(args.blueprint),
        "intro_audit_json": existing_posix(args.audit),
        "intro_audit_md": existing_posix(args.audit_md),
    }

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
    }
    change_records = [
        {
            "stage": "material_cataloging",
            "own_facts": len(cat_data.get("own_work_facts") or []),
            "literature_entries": len(cat_data.get("literature_corpus") or []),
            "material_gaps": len(mat_gaps),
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
        "target_artifact": target_artifact,
        "fact_source_mapping": fact_source_mapping,
        "version_and_boundaries": version_and_boundaries,
        "uncertainty": {
            "material_gaps": mat_gaps,
            "audit_issues": audit_data.get("issues", []),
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
                "audit_status": audit_status,
                "cited_literature": f"{metrics.get('cited_literature_count', 0)}/{metrics.get('readable_corpus_count', 0)}",
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
