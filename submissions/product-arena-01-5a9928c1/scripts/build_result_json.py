#!/usr/bin/env python3
"""Assemble `/app/output/result.json` compliant with Harbor runtime contract for Reading 03 (Literature Translation)."""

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
    ContractGuardError,
    assert_safe_io_paths,
    canonical_json_sha256,
    clamp_status,
    dump_strict_json,
    is_closed_root_contract,
    load_strict_json_object,
    validate_contract_values,
)

PROTECTED_KEYS: frozenset[str] = frozenset(
    {
        "case_id",
        "status",
        "summary",
        "sources",
        "reading_result",
        "translation",
        "glossary",
        "evidence_and_boundaries",
        "uncertainty",
        "change_records",
        "artifacts",
        "run_status",
        "audit_summary",
    }
)


def existing_posix(path: str | None) -> str | None:
    if not path:
        return None
    p = Path(path)
    return p.as_posix() if p.exists() and p.is_file() else None


def populate_output_contract(contract: Any, pool: dict[str, Any]) -> dict[str, Any]:
    """Populate known contract fields from `pool` without fabricating incompatible placeholder types."""
    populated: dict[str, Any] = {}
    if isinstance(contract, dict):
        props = contract.get("properties") if isinstance(contract.get("properties"), dict) else contract
        for key in props:
            if key in pool:
                populated[key] = pool[key]
    elif isinstance(contract, list):
        for key in contract:
            if isinstance(key, str) and key in pool:
                populated[key] = pool[key]
    return populated


def main() -> int:
    parser = argparse.ArgumentParser(description="Build Harbor-compliant result.json for scientific paper translation.")
    parser.add_argument("--case-json", default=None, help="Path to /input/case.json (strictly validated when provided).")
    parser.add_argument("--segments", default=None, help="Path to segments.json (optional in --failed-early mode).")
    parser.add_argument("--glossary", default=None, help="Path to locked glossary.json (required unless --failed-early).")
    parser.add_argument("--bilingual", default=None, help="Path to bilingual_segments.json (required unless --failed-early).")
    parser.add_argument("--audit", default=None, help="Path to translation_audit.json (required unless --failed-early).")
    parser.add_argument("--bilingual-md", default=None, help="Optional path to bilingual_translation.md.")
    parser.add_argument("--clean-md", default=None, help="Optional path to translated_manuscript.md.")
    parser.add_argument("--overrides-json", default=None, help="Optional JSON overrides for non-protected contract fields.")
    parser.add_argument("--out", default="result.json", help="Output path for result.json.")
    parser.add_argument("--status", choices=["completed", "partial", "failed"], default=None)
    parser.add_argument(
        "--failed-early",
        action="store_true",
        help="Emit an honest failed result.json directly from segments/case when step 1 is empty_or_blocked (never consumes stale audits).",
    )
    parser.add_argument("--failure-reason", default="", help="Optional diagnostic reason for --failed-early.")
    args = parser.parse_args()

    try:
        out_path = Path(args.out)
        if args.failed_early:
            p_seg_opt = Path(args.segments) if args.segments and Path(args.segments).exists() else None
            input_paths: list[Path | None] = [
                Path(args.case_json) if args.case_json else None,
                p_seg_opt,
                Path(args.overrides_json) if args.overrides_json else None,
            ]
        else:
            missing_req = [
                flag
                for flag, val in (
                    ("--segments", args.segments),
                    ("--glossary", args.glossary),
                    ("--bilingual", args.bilingual),
                    ("--audit", args.audit),
                )
                if not val
            ]
            if missing_req:
                raise ContractGuardError(
                    f"Missing required arguments for normal mode: {', '.join(missing_req)} (or pass --failed-early)."
                )
            input_paths = [
                Path(args.case_json) if args.case_json else None,
                Path(args.segments),
                Path(args.glossary),
                Path(args.bilingual),
                Path(args.audit),
                Path(args.bilingual_md) if args.bilingual_md else None,
                Path(args.clean_md) if args.clean_md else None,
                Path(args.overrides_json) if args.overrides_json else None,
            ]

        assert_safe_io_paths(input_paths, [out_path])

        case_data: dict[str, Any] = {}
        if args.case_json:
            case_data = load_strict_json_object(args.case_json, label="case.json")
            raw_case_id = case_data.get("case_id") or case_data.get("id")
            if not isinstance(raw_case_id, str) or not raw_case_id.strip():
                raise ContractGuardError("case.json must contain a non-empty string 'case_id' (or 'id').")
            case_id = raw_case_id.strip()
        else:
            case_id = "local-translation-case"

        if args.failed_early:
            if args.segments and Path(args.segments).exists():
                seg_data = load_strict_json_object(args.segments, label="segments.json")
            else:
                seg_data = {
                    "source_file": None,
                    "parser_backend": "none",
                    "segments": [],
                    "source_boundaries": [
                        {
                            "issue": "step1_failed_before_segments",
                            "severity": "critical",
                            "detail": args.failure_reason.strip() or "Step 1 failed before producing segments.json.",
                        }
                    ],
                }
        else:
            seg_data = load_strict_json_object(args.segments, label="segments.json")

        if not args.case_json and isinstance(seg_data.get("case_id"), str) and seg_data["case_id"].strip():
            case_id = seg_data["case_id"].strip()

        segs_list = seg_data.get("segments")
        if not isinstance(segs_list, list):
            raise ContractGuardError("segments.json 'segments' must be a JSON array.")

        src_boundaries = seg_data.get("source_boundaries") or []
        if not isinstance(src_boundaries, list):
            src_boundaries = []

        overrides = (
            load_strict_json_object(args.overrides_json, label="overrides.json")
            if args.overrides_json
            else {}
        )

        guard_notes: list[str] = []

        if args.failed_early:
            gl_data: dict[str, Any] = {"terms": []}
            bi_data: dict[str, Any] = {"segments": []}
            audit_data: dict[str, Any] = {
                "overall_status": "failed",
                "critical_or_high_issue_count": 0,
                "medium_warning_count": 0,
                "metrics": {},
                "pillar_1_completeness": {"expected_segments": len(segs_list)},
                "pillar_2_terminology": {},
                "pillar_3_relations_and_invariants": {},
                "pillar_4_verifiability": {"uncertain_terms_and_sentences": []},
            }
            bi_list: list[Any] = []
            overall = "failed"
            crit_cnt = 0
            derived_status = "failed"
            if args.failure_reason.strip():
                guard_notes.append(args.failure_reason.strip())
            elif len(segs_list) == 0:
                guard_notes.append("Source document yielded 0 extractable segments (empty_or_blocked).")
        else:
            gl_data = load_strict_json_object(args.glossary, label="glossary.json")
            bi_data = load_strict_json_object(args.bilingual, label="bilingual_segments.json")
            audit_data = load_strict_json_object(args.audit, label="translation_audit.json")

            bi_list = bi_data.get("segments")
            if not isinstance(bi_list, list):
                raise ContractGuardError("bilingual_segments.json 'segments' must be a JSON array.")

            overall = str(audit_data.get("overall_status") or "needs_revision")
            crit_cnt = int(audit_data.get("critical_or_high_issue_count") or 0)

            # Cryptographic SHA-256 content binding between audit and current inputs (prevents stale pass reuse)
            binding_warnings: list[str] = []
            digests = audit_data.get("input_digests")
            if not isinstance(digests, dict):
                binding_warnings.append("Audit JSON is missing required 'input_digests' content hashes; cannot trust audit metrics.")
            else:
                expected_hashes = {
                    "segments_sha256": canonical_json_sha256(seg_data),
                    "glossary_sha256": canonical_json_sha256(gl_data),
                    "bilingual_sha256": canonical_json_sha256(bi_data),
                }
                for key, actual_hash in expected_hashes.items():
                    recorded = digests.get(key)
                    if not isinstance(recorded, str) or recorded != actual_hash:
                        binding_warnings.append(
                            f"Stale or mismatched audit detected: '{key}' does not match current input content."
                        )

            seg_src = seg_data.get("source_file")
            audit_src = audit_data.get("source_file")
            if seg_src and audit_src and str(seg_src) != str(audit_src):
                binding_warnings.append(
                    f"Audit source_file '{audit_src}' does not match segments source_file '{seg_src}'."
                )
            p1_raw = audit_data.get("pillar_1_completeness") if isinstance(audit_data.get("pillar_1_completeness"), dict) else {}
            if "expected_segments" in p1_raw and int(p1_raw["expected_segments"]) != len(segs_list):
                binding_warnings.append(
                    f"Audit expected_segments ({p1_raw['expected_segments']}) != segments.json count ({len(segs_list)})."
                )

            if binding_warnings:
                guard_notes.extend(binding_warnings)
                # Invalidate untrusted audit completely so stale pass metrics/counts/pillars never leak
                crit_cnt = None
                audit_data = {
                    "overall_status": "stale_audit_mismatch",
                    "critical_or_high_issue_count": None,
                    "medium_warning_count": None,
                    "metrics": {},
                    "pillar_1_completeness": {},
                    "pillar_2_terminology": {},
                    "pillar_3_relations_and_invariants": {},
                    "pillar_4_verifiability": {"uncertain_terms_and_sentences": []},
                }
                overall = "stale_audit_mismatch"

            if overall in {"failed", "fail"} or len(segs_list) == 0 or len(bi_list) == 0:
                derived_status = "failed"
            elif (crit_cnt or 0) > 0 or bool(src_boundaries) or overall != "pass" or bool(binding_warnings):
                derived_status = "partial"
            else:
                derived_status = "completed"

        honest_status, status_clamped = clamp_status(derived_status, args.status)
        if status_clamped:
            guard_notes.append(
                f"Requested --status '{args.status}' cannot inflate derived status '{derived_status}'; clamped to '{honest_status}'."
            )

        # Filter overrides: never allow clobbering protected derived fields or inflating status
        sanitized_overrides: dict[str, Any] = {}
        for k, v in overrides.items():
            if k == "status":
                if isinstance(v, str) and v in {"completed", "partial", "failed"}:
                    honest_status, ov_clamped = clamp_status(honest_status, v)
                    if ov_clamped:
                        guard_notes.append(
                            f"Override status '{v}' cannot inflate honest status '{honest_status}'; blocked."
                        )
                else:
                    guard_notes.append(f"Ignored invalid override status {v!r}.")
                continue
            if k in PROTECTED_KEYS:
                guard_notes.append(f"Override attempted to replace protected field '{k}'; blocked.")
                continue
            sanitized_overrides[k] = v

        metrics = audit_data.get("metrics") if isinstance(audit_data.get("metrics"), dict) else {}
        terms = gl_data.get("terms") or gl_data.get("locked_terms") or []
        if not isinstance(terms, list):
            terms = []
        p1 = audit_data.get("pillar_1_completeness") if isinstance(audit_data.get("pillar_1_completeness"), dict) else {}
        p4 = audit_data.get("pillar_4_verifiability") if isinstance(audit_data.get("pillar_4_verifiability"), dict) else {}
        uncertain_list = p4.get("uncertain_terms_and_sentences") or []
        if not isinstance(uncertain_list, list):
            uncertain_list = []

        artifacts = {
            "bilingual_segments_json": None if args.failed_early else existing_posix(args.bilingual),
            "bilingual_translation_md": None if args.failed_early else existing_posix(args.bilingual_md),
            "translated_manuscript_md": None if args.failed_early else existing_posix(args.clean_md),
            "locked_glossary_json": None if args.failed_early else existing_posix(args.glossary),
            "translation_audit_json": None if args.failed_early else existing_posix(args.audit),
            "segments_json": existing_posix(args.segments),
        }

        reading_result = {
            "source_file": seg_data.get("source_file"),
            "segment_count": len(bi_list),
            "locked_glossary": terms,
            "bilingual_segments": bi_list,
            "metrics": metrics,
        }
        evidence_and_boundaries = {
            "source_boundaries": src_boundaries,
            "locator_provenance_rate": metrics.get("locator_provenance_rate"),
            "uncertain_terms_and_sentences": uncertain_list,
            "audit_pillars": {
                "completeness": p1,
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
                "expected_segments": len(segs_list),
                "glossary_terms": len(terms),
            },
            {
                "stage": "bilingual_verification",
                "overall_status": overall,
                "critical_or_high_issues": crit_cnt,
                "medium_warnings": audit_data.get("medium_warning_count", 0),
            },
        ]

        def _make_summary(st: str) -> str:
            status_verb = {"completed": "Completed", "partial": "Partially completed", "failed": "Failed"}[st]
            src_name = seg_data.get("source_file") or "unknown"
            return (
                f"{status_verb} terminology-locked bilingual translation for '{src_name}' "
                f"({len(bi_list)} segments, {len(terms)} glossary entries). "
                f"Coverage={float(metrics.get('segment_coverage_rate') or 0)*100:.1f}%, "
                f"TerminologyConsistency={float(metrics.get('term_consistency_rate') or 0)*100:.1f}%, "
                f"InvariantConservation={float(metrics.get('invariant_conservation_rate') or 0)*100:.1f}%."
            )

        def _make_run_status(st: str, c_valid: bool, c_errors: list[str]) -> dict[str, Any]:
            if not c_valid:
                reason = f"Output contract validation failed: {'; '.join(c_errors)}"
            elif st == "completed":
                reason = "All completeness, terminology, invariant, locator, and digest binding checks passed."
            else:
                reason = (
                    f"Status is '{st}' ({crit_cnt} critical/high issues, "
                    f"{len(src_boundaries)} source boundary warnings, {len(guard_notes)} guard notes)."
                )
            return {
                "status": st,
                "audit_overall_status": overall,
                "manual_takeover_needed": st != "completed" or len(uncertain_list) > 0,
                "contract_valid": c_valid,
                "contract_errors": c_errors,
                "guard_notes": guard_notes,
                "reason": reason,
            }

        prelim_summary = _make_summary(honest_status)
        prelim_run_status = _make_run_status(honest_status, True, [])
        pool = {
            "case_id": case_id,
            "status": honest_status,
            "summary": prelim_summary,
            "sources": [
                {
                    "source_file": seg_data.get("source_file"),
                    "backend": seg_data.get("parser_backend") or seg_data.get("backend"),
                }
            ],
            "reading_result": reading_result,
            "translation": reading_result,
            "glossary": terms,
            "evidence_and_boundaries": evidence_and_boundaries,
            "uncertainty": uncertainty,
            "change_records": change_records,
            "artifacts": artifacts,
            "run_status": prelim_run_status,
            "audit_summary": audit_data,
        }

        result = populate_output_contract(case_data.get("output_contract"), pool)
        if sanitized_overrides:
            result.update(sanitized_overrides)

        contract = case_data.get("output_contract")
        if is_closed_root_contract(contract):
            # Closed schema (additionalProperties: false): populate only contract-declared properties
            allowed_props = set(contract["properties"].keys())
            closed_defaults = {
                "case_id": case_id,
                "status": honest_status,
                "summary": prelim_summary,
                "sources": pool["sources"],
                "reading_result": reading_result,
                "evidence_and_boundaries": evidence_and_boundaries,
                "uncertainty": uncertainty,
                "change_records": change_records,
                "artifacts": artifacts,
                "run_status": prelim_run_status,
            }
            for k, v in closed_defaults.items():
                if k in allowed_props:
                    result[k] = v
            # Preserve sanitized overrides only if allowed by contract properties
            result = {k: v for k, v in result.items() if k in allowed_props}
            contract_errors = validate_contract_values(contract, result)
            contract_valid = len(contract_errors) == 0
            if not contract_valid:
                honest_status, _ = clamp_status(honest_status, "failed")
            if "status" in allowed_props:
                result["status"] = honest_status
            if "summary" in allowed_props:
                result["summary"] = _make_summary(honest_status)
            if "run_status" in allowed_props:
                result["run_status"] = _make_run_status(honest_status, contract_valid, contract_errors)
        else:
            result.update(
                {
                    "case_id": case_id,
                    "status": honest_status,
                    "summary": prelim_summary,
                    "sources": pool["sources"],
                    "reading_result": reading_result,
                    "evidence_and_boundaries": evidence_and_boundaries,
                    "uncertainty": uncertainty,
                    "change_records": change_records,
                    "artifacts": artifacts,
                    "run_status": prelim_run_status,
                }
            )
            contract_errors = validate_contract_values(contract, result)
            contract_valid = len(contract_errors) == 0
            if not contract_valid:
                honest_status, _ = clamp_status(honest_status, "failed")

            # Synthesize final consistent status, summary, and run_status after contract check
            result["status"] = honest_status
            result["summary"] = _make_summary(honest_status)
            result["run_status"] = _make_run_status(honest_status, contract_valid, contract_errors)

        dump_strict_json(out_path, result)

        print(
            json.dumps(
                {
                    "status": "written" if contract_valid else "contract_failed",
                    "out": out_path.as_posix(),
                    "case_id": case_id,
                    "honest_status": honest_status,
                    "contract_valid": contract_valid,
                    "contract_errors": contract_errors,
                    "segment_count": len(bi_list),
                    "audit_status": overall,
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        return 0 if contract_valid else 2

    except ContractGuardError as exc:
        print(json.dumps({"error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
