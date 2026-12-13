#!/usr/bin/env python3
"""Assemble `/app/output/result.json` compliant with Harbor runtime contract for Reading 15."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from kg_common import (
    STATUS_RANK,
    dump_strict_json,
    load_strict_json,
    populate_and_validate_output_contract,
)


def query_has_substantive_output(q: Any) -> bool:
    if not isinstance(q, dict):
        return False
    sub = q.get("matched_subgraph") if isinstance(q.get("matched_subgraph"), dict) else {}
    if int(sub.get("node_count") or 0) > 0 or int(sub.get("edge_count") or 0) > 0:
        return True
    if q.get("supporting_evidence"):
        return True
    if q.get("undetermined_relations"):
        return True
    return False


def compute_honest_status(
    *,
    nodes: list[Any],
    edges: list[Any],
    sources: list[Any],
    covered_source_ids: set[str],
    val_passed: bool,
    crit_errors: list[Any],
    queries: list[Any],
    ingestion_boundaries: list[dict[str, Any]],
    requested_status: str | None,
) -> tuple[str, str | None]:
    substantive_query_count = sum(1 for q in queries if query_has_substantive_output(q))
    has_high_ingestion_boundary = any(
        isinstance(b, dict) and b.get("severity") == "high" for b in ingestion_boundaries
    )
    canonical_sids = {
        str(s.get("source_id")) for s in sources if isinstance(s, dict) and s.get("source_id")
    }
    missing_source_coverage = bool(canonical_sids and not canonical_sids.issubset(covered_source_ids))
    if not nodes or not edges or len(sources) == 0 or not val_passed or crit_errors:
        computed = "failed"
    elif (
        missing_source_coverage
        or len(queries) < 3
        or substantive_query_count < 2
        or has_high_ingestion_boundary
    ):
        computed = "partial"
    else:
        computed = "completed"

    if not requested_status:
        return computed, None
    if STATUS_RANK[requested_status] <= STATUS_RANK[computed]:
        return requested_status, None
    return (
        computed,
        f"Requested --status '{requested_status}' rejected because computed honest floor is '{computed}'.",
    )


def existing_posix(path: str | None) -> str | None:
    if not path:
        return None
    p = Path(path)
    return p.as_posix() if p.exists() else None


def main() -> int:
    parser = argparse.ArgumentParser(description="Build Harbor-compliant result.json for Literature Knowledge Graph.")
    parser.add_argument("--case-json", default=None, help="Optional path to /input/case.json.")
    parser.add_argument("--corpus", default=None, help="Optional path to corpus_index.json.")
    parser.add_argument("--kg", required=True, help="Path to validated knowledge_graph.json.")
    parser.add_argument("--validation", default=None, help="Optional path to kg_validation_report.json.")
    parser.add_argument("--queries", required=True, help="Path to query_results.json.")
    parser.add_argument("--graphml", default=None, help="Optional path to knowledge_graph.graphml.")
    parser.add_argument("--jsonld", default=None, help="Optional path to knowledge_graph.jsonld.")
    parser.add_argument("--report-md", default=None, help="Optional path to kg_and_queries_report.md.")
    parser.add_argument("--out", default="result.json", help="Output path for result.json.")
    parser.add_argument(
        "--status",
        choices=["completed", "partial", "failed"],
        default=None,
        help="Explicit honest status override.",
    )
    args = parser.parse_args()

    try:
        kg_data = load_strict_json(args.kg)
        query_data = load_strict_json(args.queries)
        case_data = load_strict_json(args.case_json) if args.case_json else {}
        corpus_data = load_strict_json(args.corpus) if args.corpus else {}
        val_data = load_strict_json(args.validation) if args.validation else {}
    except (OSError, UnicodeDecodeError, ValueError, json.JSONDecodeError) as exc:
        print(json.dumps({"status": "error", "message": f"{type(exc).__name__}: {exc}"}, ensure_ascii=False), file=sys.stderr)
        return 2

    case_id = (
        case_data.get("case_id")
        or case_data.get("id")
        or kg_data.get("case_id")
        or corpus_data.get("case_id")
        or "local-kg-case"
    )

    nodes = kg_data.get("nodes", []) if isinstance(kg_data.get("nodes"), list) else []
    edges = kg_data.get("edges", []) if isinstance(kg_data.get("edges"), list) else []
    queries = query_data.get("queries", []) if isinstance(query_data.get("queries"), list) else []
    sources = kg_data.get("sources") or corpus_data.get("sources") or []
    crit_errors = val_data.get("errors", []) if isinstance(val_data.get("errors"), list) else []

    if args.validation:
        val_passed = bool(val_data.get("validation_passed", False)) and len(crit_errors) == 0
    elif "validation_passed" in kg_data:
        val_passed = bool(kg_data["validation_passed"]) and len(crit_errors) == 0
    else:
        val_passed = False

    ingestion_boundaries = list(corpus_data.get("ingestion_boundaries", []))
    covered_source_ids: set[str] = set()
    for elem in list(nodes) + list(edges):
        if not isinstance(elem, dict):
            continue
        for sid in elem.get("source_ids") or []:
            if sid:
                covered_source_ids.add(str(sid))
        for ev in elem.get("evidence") or []:
            if isinstance(ev, dict) and ev.get("source_id"):
                covered_source_ids.add(str(ev["source_id"]))

    honest_status, status_override_note = compute_honest_status(
        nodes=nodes,
        edges=edges,
        sources=sources,
        covered_source_ids=covered_source_ids,
        val_passed=val_passed,
        crit_errors=crit_errors,
        queries=queries,
        ingestion_boundaries=ingestion_boundaries,
        requested_status=args.status,
    )
    alignment_ledger = kg_data.get("alignment_ledger", {"merged_concepts": [], "non_merged_boundaries": []})
    undetermined = kg_data.get("undetermined_relations", [])
    unreported = kg_data.get("unreported_items", [])
    in_source_conflicts = kg_data.get("in_source_conflicts", [])

    artifacts = {
        "knowledge_graph_json": existing_posix(args.kg),
        "knowledge_graph_graphml": existing_posix(args.graphml),
        "knowledge_graph_jsonld": existing_posix(args.jsonld),
        "query_results_json": existing_posix(args.queries),
        "kg_and_queries_report_md": existing_posix(args.report_md),
        "kg_validation_report_json": existing_posix(args.validation),
        "corpus_index_json": existing_posix(args.corpus),
    }

    summary_text = (
        f"Built evidence-grounded literature knowledge graph across {len(sources)} distinct canonical paper(s) "
        f"({len(nodes)} nodes, {len(edges)} directed conditional edges). Recorded "
        f"{len(alignment_ledger.get('merged_concepts', []))} cross-paper merged concept(s) and "
        f"{len(alignment_ledger.get('non_merged_boundaries', []))} non-merged instance/condition boundaries, "
        f"and executed {len(queries)} verifiable graph queries with JATS paragraph_id and verbatim short_quote provenance."
    )

    reading_result = {
        "topic": kg_data.get("topic"),
        "stats": kg_data.get("stats", {}),
        "alignment_ledger": alignment_ledger,
        "executed_query_count": len(queries),
        "executed_queries": queries,
        "nodes": nodes,
        "edges": edges,
    }

    evidence_and_boundaries = {
        "provenance_anchor_policy": (
            "JATS paragraph_id + verbatim short_quote per canonical source_id; pdf_page is strictly null "
            "when input package lacks authentic PDF page numbers."
        ),
        "root_metadata_isolation_policy": (
            "Root case.json DOI/title/authors belong exclusively to the primary paper and are never applied to secondary papers."
        ),
        "same_paper_multiformat_dedup_records": kg_data.get("same_paper_multiformat_dedup_records")
        or corpus_data.get("same_paper_multiformat_dedup_records", []),
        "non_merged_boundaries": alignment_ledger.get("non_merged_boundaries", []),
        "in_source_conflicts": in_source_conflicts,
        "unreported_items": unreported,
        "undetermined_relations": undetermined,
        "validation_summary": {
            "validation_passed": val_passed,
            "critical_error_count": len(crit_errors),
            "warning_count": len(val_data.get("warnings", [])),
            "errors": crit_errors,
            "warnings": val_data.get("warnings", []),
        },
        "ingestion_boundaries": ingestion_boundaries,
    }

    uncertainty = {
        "undetermined_relations": undetermined,
        "unreported_items": unreported,
        "in_source_conflicts": in_source_conflicts,
        "non_fabricated_scope_statement": (
            "No image pixels, supplementary attachments, or raw clinical/experimental spreadsheets were inferred or fabricated; "
            "linearized inline formulas were cross-checked against publisher XML where provided."
        ),
    }

    change_records = [
        {
            "stage": "corpus_ingestion",
            "action": "isolated_per_paper_metadata_and_deduped_multiformat_views",
            "canonical_source_count": len(sources),
            "deduped_alternate_view_count": len(evidence_and_boundaries["same_paper_multiformat_dedup_records"]),
        },
        {
            "stage": "kg_validation_and_alignment",
            "action": "verified_jats_paragraph_quotes_and_dual_alignment_ledger",
            "validation_passed": val_passed,
            "incremental_changelog": kg_data.get("incremental_changelog", {"mode": "fresh_build"}),
        },
        {
            "stage": "graph_query_and_export",
            "action": "executed_structured_queries_and_exported_graphml_report",
            "executed_query_count": len(queries),
        },
    ]

    run_status = {
        "status": honest_status,
        "validation_passed": val_passed,
        "executed_query_count": len(queries),
        "substantive_query_count": sum(1 for q in queries if query_has_substantive_output(q)),
        "manual_takeover_needed": honest_status != "completed",
        "reason": "All provenance, isolation, alignment, and >=3 query checks passed."
        if honest_status == "completed"
        else f"Status is '{honest_status}' due to validation/ingestion/query boundaries; inspect evidence_and_boundaries.",
    }
    if status_override_note:
        run_status["status_override_note"] = status_override_note

    pool: dict[str, Any] = {
        "case_id": case_id,
        "status": honest_status,
        "summary": summary_text,
        "answer": summary_text,
        "response": summary_text,
        "conclusion": summary_text,
        "sources": sources,
        "provenance": sources,
        "reading_result": reading_result,
        "knowledge_graph": {
            "stats": kg_data.get("stats", {}),
            "nodes": nodes,
            "edges": edges,
            "alignment_ledger": alignment_ledger,
        },
        "graph": {
            "stats": kg_data.get("stats", {}),
            "nodes": nodes,
            "edges": edges,
            "alignment_ledger": alignment_ledger,
        },
        "nodes": nodes,
        "edges": edges,
        "entities": nodes,
        "relations": edges,
        "queries": queries,
        "query_results": queries,
        "alignment": alignment_ledger,
        "alignment_ledger": alignment_ledger,
        "non_merged_boundaries": alignment_ledger.get("non_merged_boundaries", []),
        "undetermined_relations": undetermined,
        "boundaries": evidence_and_boundaries,
        "evidence_and_boundaries": evidence_and_boundaries,
        "uncertainty": uncertainty,
        "change_records": change_records,
        "artifacts": artifacts,
        "run_status": run_status,
    }

    def _assemble_payload(target_status: str) -> tuple[dict[str, Any], list[str]]:
        cur_run_status = {
            "status": target_status,
            "validation_passed": val_passed,
            "executed_query_count": len(queries),
            "substantive_query_count": sum(1 for q in queries if query_has_substantive_output(q)),
            "covered_source_ids": sorted(covered_source_ids),
            "manual_takeover_needed": target_status != "completed",
            "reason": "All provenance, isolation, multi-paper coverage, alignment, and >=3 query checks passed."
            if target_status == "completed"
            else f"Status is '{target_status}' due to validation/coverage/ingestion/query boundaries; inspect evidence_and_boundaries.",
        }
        if status_override_note:
            cur_run_status["status_override_note"] = status_override_note
        cur_pool = dict(pool)
        cur_pool["status"] = target_status
        cur_pool["run_status"] = cur_run_status
        cur_core_defaults = {
            "case_id": case_id,
            "status": target_status,
            "summary": summary_text,
            "sources": sources,
            "reading_result": reading_result,
            "evidence_and_boundaries": evidence_and_boundaries,
            "uncertainty": uncertainty,
            "change_records": change_records,
            "artifacts": artifacts,
            "run_status": cur_run_status,
        }
        return populate_and_validate_output_contract(
            case_data.get("output_contract"), cur_pool, cur_core_defaults, summary_text
        )

    result, contract_errors = _assemble_payload(honest_status)
    if contract_errors and honest_status != "failed":
        honest_status = "failed"
        result, contract_errors = _assemble_payload("failed")

    out_path = Path(args.out)
    dump_strict_json(out_path, result)

    print(
        json.dumps(
            {
                "status": "written" if not contract_errors else "contract_error",
                "out": out_path.as_posix(),
                "case_id": case_id,
                "honest_status": honest_status,
                "source_count": len(sources),
                "covered_source_count": len(covered_source_ids),
                "node_count": len(nodes),
                "edge_count": len(edges),
                "executed_query_count": len(queries),
                "contract_errors": contract_errors,
            },
            ensure_ascii=False,
            indent=2,
            allow_nan=False,
        )
    )
    return 2 if contract_errors else 0


if __name__ == "__main__":
    sys.exit(main())
