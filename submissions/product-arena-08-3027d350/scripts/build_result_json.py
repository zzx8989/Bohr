#!/usr/bin/env python3
"""Assemble `/app/output/result.json` compliant with Harbor runtime contract for Reading 01."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from contract_guard import (  # noqa: E402
    STATUS_RANK,
    ContractGuardError,
    allows_additional_properties,
    assert_safe_io_paths,
    canonical_json_sha256,
    clamp_status,
    dump_strict_json,
    extract_case_id,
    load_strict_json_object,
    populate_output_contract,
    validate_contract_values,
)

PROTECTED_KEYS: frozenset[str] = frozenset({"case_id"})


def _combine_parsed_docs(parsed_docs: list[dict[str, Any]], parsed_paths: list[Path]) -> dict[str, Any]:
    """Normalize one or multiple parsed_document.json objects into a single view."""
    if len(parsed_docs) == 1:
        doc = dict(parsed_docs[0])
        doc["_parsed_paths"] = [parsed_paths[0].as_posix()]
        return doc

    statuses = [str(d.get("status") or "failed") for d in parsed_docs]
    if all(s == "completed" for s in statuses):
        agg_status = "completed"
    elif all(s == "failed" for s in statuses):
        agg_status = "failed"
    else:
        agg_status = "partial"

    def _collect(key: str) -> list[Any]:
        merged: list[Any] = []
        for doc in parsed_docs:
            src = doc.get("source_file")
            for item in doc.get(key, []):
                if isinstance(item, dict):
                    tagged = dict(item)
                    if src and "source_file" not in tagged:
                        tagged["source_file"] = src
                    merged.append(tagged)
                else:
                    merged.append(item)
        return merged

    boundaries = _collect("boundaries_and_uncertainty")
    page_maps = _collect("page_map")
    repair_totals: dict[str, Any] = {
        "pua_replaced": sum(int((d.get("repair_stats") or {}).get("pua_replaced") or 0) for d in parsed_docs),
        "dehyphenations": sum(int((d.get("repair_stats") or {}).get("dehyphenations") or 0) for d in parsed_docs),
        "sub_super_reconstructed": sum(int((d.get("repair_stats") or {}).get("sub_super_reconstructed") or 0) for d in parsed_docs),
        "kerning_flagged_lines": sum(int((d.get("repair_stats") or {}).get("kerning_flagged_lines") or 0) for d in parsed_docs),
        "headers_footers_filtered": sum(int((d.get("repair_stats") or {}).get("headers_footers_filtered") or 0) for d in parsed_docs),
    }

    first_meta = parsed_docs[0].get("metadata") if isinstance(parsed_docs[0].get("metadata"), dict) else {}
    return {
        "source_file": ", ".join(str(d.get("source_file") or p.name) for d, p in zip(parsed_docs, parsed_paths)),
        "backend": ", ".join(sorted({str(d.get("backend") or "none") for d in parsed_docs})),
        "status": agg_status,
        "page_count": sum(int(d.get("page_count") or 0) for d in parsed_docs),
        "metadata": first_meta,
        "page_map": page_maps,
        "sections": _collect("sections"),
        "paragraphs": _collect("paragraphs"),
        "tables": _collect("tables"),
        "equations": _collect("equations"),
        "figures": _collect("figures"),
        "references": _collect("references"),
        "visual_crops": _collect("visual_crops"),
        "repair_stats": repair_totals,
        "encryption": [
            {"source_file": d.get("source_file"), **(d.get("encryption") or {})} for d in parsed_docs
        ],
        "boundaries_and_uncertainty": boundaries,
        "documents": [
            {
                "source_file": d.get("source_file"),
                "backend": d.get("backend"),
                "status": d.get("status"),
                "page_count": d.get("page_count", 0),
                "metadata": d.get("metadata", {}),
                "parsed_json_path": p.as_posix(),
            }
            for d, p in zip(parsed_docs, parsed_paths)
        ],
        "_parsed_paths": [p.as_posix() for p in parsed_paths],
    }


def _compute_confidence(status: str, boundaries: list[Any], page_count: int) -> float:
    if status == "failed" or page_count <= 0:
        return 0.0
    high_cnt = sum(1 for b in boundaries if isinstance(b, dict) and b.get("severity") == "high")
    med_cnt = sum(1 for b in boundaries if isinstance(b, dict) and b.get("severity") == "medium")
    score = 1.0 - min(0.85, high_cnt * 0.25 + med_cnt * 0.1)
    if status == "partial":
        score = min(score, 0.85)
    return round(max(0.0, score), 2)


def _verify_single_audit(
    parsed_doc: dict[str, Any],
    audit_doc: dict[str, Any],
) -> tuple[dict[str, Any], list[dict[str, Any]], str | None]:
    """Verify audit report matches both parsed_document SHA-256 and source PDF SHA-256."""
    extra_boundaries: list[dict[str, Any]] = []
    actual_parsed_sha = canonical_json_sha256(parsed_doc)
    recorded_parsed_sha = audit_doc.get("parsed_sha256")
    parsed_missing_or_mismatch = not (
        isinstance(recorded_parsed_sha, str)
        and len(recorded_parsed_sha) == 64
        and recorded_parsed_sha == actual_parsed_sha
    )

    src_sha = parsed_doc.get("source_sha256")
    aud_pdf_sha = audit_doc.get("source_pdf_sha256")
    pdf_missing_or_mismatch = (
        audit_doc.get("source_pdf_verified") is not True
        or not isinstance(src_sha, str)
        or not isinstance(aud_pdf_sha, str)
        or len(src_sha) != 64
        or src_sha != aud_pdf_sha
    )

    if parsed_missing_or_mismatch or pdf_missing_or_mismatch:
        kind = "source_pdf_mismatch" if pdf_missing_or_mismatch else "stale_audit_report"
        detail = (
            f"audit_report.json missing or mismatched source PDF verification for '{parsed_doc.get('source_file')}'."
            if pdf_missing_or_mismatch
            else (
                f"audit_report.json digest ({str(recorded_parsed_sha)[:12]}) missing or mismatched with "
                f"parsed_document.json ({actual_parsed_sha[:12]}); audit metrics invalidated."
            )
        )
        extra_boundaries.append({"kind": kind, "severity": "medium", "detail": detail})
        sanitized = {
            "stale": True,
            "source_pdf_verified": not pdf_missing_or_mismatch,
            "expected_parsed_sha256": actual_parsed_sha,
            "recorded_parsed_sha256": recorded_parsed_sha,
        }
        return sanitized, extra_boundaries, "partial"

    aud_status = audit_doc.get("audit_status")
    if aud_status == "failed":
        extra_boundaries.append(
            {
                "kind": "audit_failed",
                "severity": "high",
                "detail": f"audit_report.json reported audit_status='failed' for '{parsed_doc.get('source_file')}'.",
            }
        )
        return audit_doc, extra_boundaries, "failed"
    if aud_status == "partial_with_boundaries":
        return audit_doc, extra_boundaries, "partial"
    return audit_doc, extra_boundaries, None


def main() -> int:
    parser = argparse.ArgumentParser(description="Build Harbor-compliant result.json for PDF parsing.")
    parser.add_argument("--case-json", default=None, help="Optional path to /input/case.json.")
    parser.add_argument("--parsed", nargs="+", required=True, help="One or more paths to parsed_document.json.")
    parser.add_argument("--parsed-md", nargs="*", default=None, help="Optional path(s) to parsed_document.md.")
    parser.add_argument("--audit", nargs="*", default=None, help="Optional path(s) to audit_report.json.")
    parser.add_argument("--overrides-json", default=None, help="Optional JSON overrides.")
    parser.add_argument("--out", default="result.json", help="Output path for result.json.")
    parser.add_argument(
        "--status",
        choices=["completed", "partial", "failed"],
        default=None,
        help="Optional status override (monotonic: may downgrade, never inflate).",
    )
    args = parser.parse_args()

    try:
        parsed_paths = [Path(p) for p in args.parsed]
        md_paths = [Path(p) for p in (args.parsed_md or [])]
        audit_paths = [Path(p) for p in (args.audit or [])]
        case_path = Path(args.case_json) if args.case_json else None
        overrides_path = Path(args.overrides_json) if args.overrides_json else None
        out_path = Path(args.out)

        assert_safe_io_paths(
            [*parsed_paths, *md_paths, *audit_paths, case_path, overrides_path],
            [out_path],
        )

        case_data = load_strict_json_object(case_path, label="case.json") if case_path else {}
        parsed_docs = [load_strict_json_object(p, label="parsed_document.json") for p in parsed_paths]
        audit_docs = [load_strict_json_object(p, label="audit_report.json") for p in audit_paths]
        overrides = load_strict_json_object(overrides_path, label="overrides.json") if overrides_path else {}

        merged = _combine_parsed_docs(parsed_docs, parsed_paths)
        derived_status = str(merged.get("status") or "failed")
        if derived_status not in STATUS_RANK:
            derived_status = "partial"

        boundaries = list(merged.get("boundaries_and_uncertainty", []))

        # Verify audit SHA-256 & source-PDF binding for single or multi-PDF runs
        audit_summary: Any = {}
        if audit_docs:
            if len(audit_docs) > len(parsed_docs):
                raise ContractGuardError(
                    f"Number of --audit files ({len(audit_docs)}) exceeds --parsed ({len(parsed_docs)})."
                )
            verified_audits: list[dict[str, Any]] = []
            covered_indices: set[int] = set()
            parsed_digests = [canonical_json_sha256(pd) for pd in parsed_docs]
            for idx, adoc in enumerate(audit_docs):
                aud_sha = adoc.get("parsed_sha256")
                matched_idx = next(
                    (i for i, d in enumerate(parsed_digests) if i not in covered_indices and aud_sha and d == aud_sha),
                    idx if idx < len(parsed_docs) and idx not in covered_indices else 0,
                )
                covered_indices.add(matched_idx)
                clean_aud, extra_b, audit_clamp = _verify_single_audit(parsed_docs[matched_idx], adoc)
                boundaries.extend(extra_b)
                if audit_clamp is not None:
                    derived_status, _ = clamp_status(derived_status, audit_clamp)
                verified_audits.append(clean_aud)

            if len(covered_indices) < len(parsed_docs):
                uncovered = [
                    str(parsed_docs[i].get("source_file") or parsed_paths[i].name)
                    for i in range(len(parsed_docs))
                    if i not in covered_indices
                ]
                boundaries.append(
                    {
                        "kind": "uncovered_audit_document",
                        "severity": "medium",
                        "detail": f"Parsed document(s) lack matching audit_report.json coverage: {uncovered}",
                    }
                )
                derived_status, _ = clamp_status(derived_status, "partial")

            audit_summary = verified_audits[0] if len(verified_audits) == 1 else verified_audits

        honest_status, clamped_cli = clamp_status(derived_status, args.status)
        if clamped_cli:
            boundaries.append(
                {
                    "kind": "status_clamped",
                    "severity": "info",
                    "detail": f"Requested status '{args.status}' clamped to derived '{honest_status}'.",
                }
            )

        case_id = extract_case_id(case_data, default="local-case")
        page_count = int(merged.get("page_count") or 0)
        summary_text = (
            f"Parsed '{merged.get('source_file')}' ({page_count} pages) via "
            f"backend '{merged.get('backend')}': {len(merged.get('sections', []))} sections, "
            f"{len(merged.get('paragraphs', []))} paragraphs, {len(merged.get('tables', []))} tables, "
            f"{len(merged.get('equations', []))} equations, {len(merged.get('references', []))} references, "
            f"{len(boundaries)} boundary item(s)."
        )

        valid_md_paths: list[str] = []
        md_texts: list[str] = []
        for mp in md_paths:
            if not mp.exists() or not mp.is_file():
                raise ContractGuardError(f"parsed_document.md not found: {mp.as_posix()}")
            valid_md_paths.append(mp.as_posix())
            md_texts.append(mp.read_text(encoding="utf-8-sig"))
        md_text = "\n\n---\n\n".join(md_texts)

        reading_result = {
            "source_file": merged.get("source_file"),
            "source_sha256": parsed_docs[0].get("source_sha256") if len(parsed_docs) == 1 else [d.get("source_sha256") for d in parsed_docs],
            "backend": merged.get("backend"),
            "metadata": merged.get("metadata", {}),
            "page_count": page_count,
            "parsed_json_path": merged["_parsed_paths"][0],
            "parsed_json_paths": merged["_parsed_paths"],
            "parsed_markdown_path": valid_md_paths[0] if valid_md_paths else None,
            "parsed_markdown_paths": valid_md_paths,
            "section_count": len(merged.get("sections", [])),
            "paragraph_count": len(merged.get("paragraphs", [])),
            "table_count": len(merged.get("tables", [])),
            "equation_count": len(merged.get("equations", [])),
            "figure_count": len(merged.get("figures", [])),
            "reference_count": len(merged.get("references", [])),
        }
        evidence_and_boundaries = {
            "page_map": merged.get("page_map", []),
            "boundaries_and_uncertainty": boundaries,
            "repair_stats": merged.get("repair_stats", {}),
            "encryption": merged.get("encryption", {}),
        }
        run_status = {
            "status": honest_status,
            "backend": merged.get("backend"),
            "manual_takeover_needed": honest_status != "completed"
            or any(b.get("severity") in {"high", "medium"} for b in boundaries if isinstance(b, dict)),
        }
        artifacts = {
            "parsed_document_json": merged["_parsed_paths"][0],
            "parsed_document_jsons": merged["_parsed_paths"],
            "parsed_document_md": valid_md_paths[0] if valid_md_paths else None,
            "parsed_document_mds": valid_md_paths,
            "audit_report_json": audit_paths[0].as_posix() if audit_paths and audit_paths[0].exists() else None,
            "audit_report_jsons": [p.as_posix() for p in audit_paths if p.exists()],
        }
        sources = [
            {
                "source_file": d.get("source_file"),
                "source_sha256": d.get("source_sha256"),
                "backend": d.get("backend"),
                "page_count": d.get("page_count", 0),
            }
            for d in parsed_docs
        ]
        meta = merged.get("metadata") if isinstance(merged.get("metadata"), dict) else {}
        confidence = _compute_confidence(honest_status, boundaries, page_count)

        pool: dict[str, Any] = {
            "case_id": case_id,
            "status": honest_status,
            "summary": summary_text,
            "title": str(meta.get("title") or ""),
            "doi": meta.get("doi"),
            "abstract": str(meta.get("abstract") or ""),
            "page_count": page_count,
            "confidence": confidence,
            "sources": sources,
            "reading_result": reading_result,
            "answer": {
                "title": str(meta.get("title") or ""),
                "summary": summary_text,
                "sections": merged.get("sections", []),
                "tables": merged.get("tables", []),
                "equations": merged.get("equations", []),
                "figures": merged.get("figures", []),
                "references": merged.get("references", []),
            },
            "metadata": meta,
            "page_map": merged.get("page_map", []),
            "sections": merged.get("sections", []),
            "paragraphs": merged.get("paragraphs", []),
            "tables": merged.get("tables", []),
            "equations": merged.get("equations", []),
            "figures": merged.get("figures", []),
            "references": merged.get("references", []),
            "visual_crops": merged.get("visual_crops", []),
            "markdown": md_text,
            "evidence_and_boundaries": evidence_and_boundaries,
            "uncertainty": {"boundaries_and_uncertainty": boundaries},
            "change_records": [{"stage": "layout_aware_pdf_parse", "repair_stats": merged.get("repair_stats", {})}],
            "artifacts": artifacts,
            "run_status": run_status,
            "audit_summary": audit_summary,
        }
        if "documents" in merged:
            pool["documents"] = merged["documents"]

        contract = case_data.get("output_contract")
        result = populate_output_contract(contract, pool, summary_text)

        baseline_payload = {
            "case_id": case_id,
            "status": honest_status,
            "summary": summary_text,
            "sources": sources,
            "reading_result": reading_result,
            "evidence_and_boundaries": evidence_and_boundaries,
            "uncertainty": pool["uncertainty"],
            "change_records": pool["change_records"],
            "artifacts": artifacts,
            "run_status": run_status,
            "audit_summary": audit_summary,
        }

        if allows_additional_properties(contract):
            has_props = isinstance(contract, dict) and isinstance(contract.get("properties"), dict)
            for k, v in baseline_payload.items():
                if not (has_props and k in contract["properties"]):
                    result[k] = v

        if overrides:
            for k, v in overrides.items():
                if k in PROTECTED_KEYS and case_path is not None and extract_case_id(case_data, "") != "":
                    continue
                if k == "status" and isinstance(v, str) and v in STATUS_RANK:
                    clamped_val, _ = clamp_status(honest_status, v)
                    result["status"] = clamped_val
                    continue
                if not allows_additional_properties(contract) and isinstance(contract, dict) and isinstance(contract.get("properties"), dict):
                    if k not in contract["properties"]:
                        continue
                result[k] = v

        # Final pre-write contract validation + runtime-fact monotonicity guard
        contract_errors = validate_contract_values(contract, result)
        if contract_errors:
            raise ContractGuardError("Output contract validation failed: " + "; ".join(contract_errors))

        if case_path is not None and extract_case_id(case_data, "") != "":
            if result.get("case_id") != case_id:
                raise ContractGuardError(
                    f"Emitted case_id ({result.get('case_id')!r}) conflicts with case.json ({case_id!r})."
                )
        emitted_status = result.get("status")
        if isinstance(emitted_status, str) and emitted_status in STATUS_RANK:
            if STATUS_RANK[emitted_status] > STATUS_RANK[honest_status]:
                raise ContractGuardError(
                    f"Refusing to emit inflated status {emitted_status!r} above honest runtime status {honest_status!r}."
                )
            final_status = emitted_status
        else:
            final_status = honest_status

        dump_strict_json(out_path, result)

        print(
            json.dumps(
                {
                    "status": "written",
                    "out": out_path.as_posix(),
                    "case_id": result.get("case_id", case_id),
                    "honest_status": final_status,
                    "contract_validated": True,
                    "top_level_keys": list(result.keys()),
                    "boundaries": len(boundaries),
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        return 0
    except ContractGuardError as exc:
        print(json.dumps({"status": "error", "error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
