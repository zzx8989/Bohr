#!/usr/bin/env python3
"""Adversarial self-test suite for `academic-language-polisher` (Writing 02).

Covers:
  T01: Minimal sparse edit_pack pass example end-to-end closed loop
  T02: Trap sparse edit_pack blocking all 6 core fidelity error classes
  T03: Empty manuscript & wiped polished sentence rejection
  T04: Polarity flip (0->1 negation), fabricated formula, and qualifier-drop confirmation check
  T05: Unchanged sentence with requires_author_confirmation=True preserved in result.json
  T06: Adversarial output_contract schema (types, enums, nested, required, missing case_id)
  T07: Fail-fast on missing --glossary/--case-json, malformed JSON, and output path collision
  T08: Meta/challenge file guard in pre_scan_manuscript.py
  T09: Same-sentence acronym used-before-definition & case-only terminology drift
  T10: Byte-exact Windows CRLF + CJK + Greek + math round-trip (zero \\r\\r\\n corruption)

Uses Python 3.9+ standard library only; writes temporary artifacts exclusively under tempfile.
"""

from __future__ import annotations

import sys

sys.dont_write_bytecode = True

import json
from pathlib import Path
import subprocess
import tempfile
from typing import Any

SKILL_ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = SKILL_ROOT / "scripts"
EXAMPLE_DIR = SKILL_ROOT / "examples" / "minimal_polish_example"


def run_py(script: str, args: list[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-B", str(SCRIPTS / script), *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
    )


def assert_true(cond: bool, msg: str) -> None:
    if not cond:
        raise AssertionError(msg)


def test_t01_minimal_pass(tmp: Path) -> None:
    prof = tmp / "t01_prof.json"
    prof_md = tmp / "t01_prof.md"
    p1 = run_py(
        "pre_scan_manuscript.py",
        ["--input", str(EXAMPLE_DIR / "draft_paper.tex"), "--register", "journal_paper", "--out", str(prof), "--out-md", str(prof_md)],
    )
    assert_true(p1.returncode == 0, f"pre_scan failed: {p1.stderr}")

    pack_path = EXAMPLE_DIR / "edit_pack_pass.json"
    assert_true(pack_path.exists(), f"Missing minimal sparse pack example: {pack_path}")

    out_dir = tmp / "t01_out"
    p2 = run_py(
        "apply_polish_pack.py",
        [
            "--profile",
            str(prof),
            "--pack",
            str(pack_path),
            "--glossary",
            str(EXAMPLE_DIR / "glossary.json"),
            "--out-ledger",
            str(tmp / "t01_ledger.json"),
            "--finalize-dir",
            str(out_dir),
            "--strict",
        ],
    )
    assert_true(p2.returncode == 0, f"apply_polish_pack failed: rc={p2.returncode}\n{p2.stdout}\n{p2.stderr}")
    summary = json.loads(p2.stdout)
    assert_true(summary["error_count"] == 0, f"Expected 0 errors, got {summary['error_count']}")
    assert_true(summary["warning_count"] == 0, f"Expected 0 warnings, got {summary['warning_count']}")
    res = json.loads((out_dir / "result.json").read_text(encoding="utf-8"))
    assert_true(res["status"] == "completed", f"Expected completed, got {res['status']}")
    assert_true(res.get("contract_valid") is True, f"Expected contract_valid=True, got {res.get('contract_valid')}")
    # Every non-null artifact path in result.json MUST exist on disk and NEVER contain __staged_
    for art_k, art_p in (res.get("artifacts") or {}).items():
        if art_p is not None:
            assert_true("__staged_" not in art_p, f"Artifact {art_k} leaked staged prefix: {art_p}")
            assert_true(Path(art_p).exists(), f"Artifact {art_k} does not exist on disk: {art_p}")


def test_t02_trap_pack(tmp: Path) -> None:
    prof = tmp / "t02_prof.json"
    p1 = run_py(
        "pre_scan_manuscript.py",
        ["--input", str(EXAMPLE_DIR / "draft_paper.tex"), "--register", "journal_paper", "--out", str(prof)],
    )
    assert_true(p1.returncode == 0, f"pre_scan failed: {p1.stderr}")

    trap_path = EXAMPLE_DIR / "edit_pack_trap.json"
    assert_true(trap_path.exists(), f"Missing trap sparse pack example: {trap_path}")

    out_dir = tmp / "t02_out"
    p2 = run_py(
        "apply_polish_pack.py",
        [
            "--profile",
            str(prof),
            "--pack",
            str(trap_path),
            "--glossary",
            str(EXAMPLE_DIR / "glossary.json"),
            "--out-ledger",
            str(tmp / "t02_ledger.json"),
            "--finalize-dir",
            str(out_dir),
            "--strict",
        ],
    )
    assert_true(p2.returncode == 1, f"Expected rc=1 for trap pack, got {p2.returncode}")
    audit = json.loads((out_dir / "polish_audit.json").read_text(encoding="utf-8"))
    err_codes = {f["code"] for f in audit["findings"] if f["severity"] == "error"}
    expected = {
        "CLAIM_INFLATION_L1_TO_L3",
        "DROPPED_OR_ALTERED_NUMBERS_AND_UNITS",
        "FABRICATED_MEASURED_NUMBER",
        "FABRICATED_CITATIONS",
        "TERMINOLOGY_DRIFT",
        "NEGATION_DROPPED",
    }
    missing = expected - err_codes
    assert_true(not missing, f"Trap pack missed blocking error codes: {sorted(missing)}; got={sorted(err_codes)}")


def test_t03_empty_manuscript_and_wiped_sentence(tmp: Path) -> None:
    # 3a: Empty manuscript
    empty_md = tmp / "empty.md"
    empty_md.write_text("", encoding="utf-8")
    p_prof = tmp / "empty_prof.json"
    run_py("pre_scan_manuscript.py", ["--input", str(empty_md), "--out", str(p_prof)])
    empty_pack = tmp / "empty_pack.json"
    empty_pack.write_text(json.dumps({"edits": []}), encoding="utf-8")
    p_apply = run_py(
        "apply_polish_pack.py",
        [
            "--profile",
            str(p_prof),
            "--pack",
            str(empty_pack),
            "--out-ledger",
            str(tmp / "empty_ledger.json"),
            "--finalize-dir",
            str(tmp / "empty_out"),
            "--strict",
        ],
    )
    assert_true(p_apply.returncode == 1, f"Empty manuscript must fail --strict, got rc={p_apply.returncode}")
    audit_e = json.loads((tmp / "empty_out" / "polish_audit.json").read_text(encoding="utf-8"))
    assert_true(
        any(f["code"] == "EMPTY_MANUSCRIPT" and f["severity"] == "error" for f in audit_e["findings"]),
        f"Expected EMPTY_MANUSCRIPT error, got {audit_e['findings']}",
    )

    # 3b: Plain prose wiped to ""
    plain = tmp / "plain.md"
    plain.write_text("The method improves accuracy significantly. Another sentence stays intact.\n", encoding="utf-8")
    pp = tmp / "plain_prof.json"
    run_py("pre_scan_manuscript.py", ["--input", str(plain), "--out", str(pp)])
    wipe_pack = tmp / "wipe_pack.json"
    wipe_pack.write_text(
        json.dumps(
            {
                "edits": [
                    {
                        "sentence_id": "P01-S01",
                        "polished": "",
                        "edit_types": ["minimal_edit_clarity"],
                        "rationale": "Accidentally wiped entire sentence.",
                    }
                ]
            }
        ),
        encoding="utf-8",
    )
    pw = run_py(
        "apply_polish_pack.py",
        [
            "--profile",
            str(pp),
            "--pack",
            str(wipe_pack),
            "--out-ledger",
            str(tmp / "wipe_ledger.json"),
            "--finalize-dir",
            str(tmp / "wipe_out"),
            "--strict",
        ],
    )
    assert_true(pw.returncode == 1, f"Wiped sentence must fail --strict, got rc={pw.returncode}")
    audit_w = json.loads((tmp / "wipe_out" / "polish_audit.json").read_text(encoding="utf-8"))
    assert_true(
        any(f["code"] == "EMPTY_POLISHED_SENTENCE" and f["severity"] == "error" for f in audit_w["findings"]),
        f"Expected EMPTY_POLISHED_SENTENCE error, got {audit_w['findings']}",
    )


def test_t04_polarity_formula_and_qualifier_bypass(tmp: Path) -> None:
    doc = tmp / "t04.md"
    doc.write_text(
        "The model improves accuracy with $x = 1$.\n"
        "The pad may reduce friction under dry conditions.\n",
        encoding="utf-8",
    )
    prof = tmp / "t04_prof.json"
    run_py("pre_scan_manuscript.py", ["--input", str(doc), "--out", str(prof)])
    pack = tmp / "t04_pack.json"
    pack.write_text(
        json.dumps(
            {
                "edits": [
                    {
                        "sentence_id": "P01-S01",
                        "polished": "The model does not improve accuracy with $x = 1$ and $y = 2$.",
                        "edit_types": ["minimal_edit_clarity"],
                        "rationale": "Flipped polarity and added fabricated formula.",
                    },
                    {
                        "sentence_id": "P01-S02",
                        "polished": "The pad reduces friction under dry conditions.",
                        "edit_types": ["academic_register"],
                        "rationale": "Dropped tentative hedge 'may' while setting confirmation.",
                        "requires_author_confirmation": True,
                        "author_confirmation_note": "Dropped may.",
                    },
                ]
            }
        ),
        encoding="utf-8",
    )
    out_dir = tmp / "t04_out"
    res = run_py(
        "apply_polish_pack.py",
        [
            "--profile",
            str(prof),
            "--pack",
            str(pack),
            "--out-ledger",
            str(tmp / "t04_ledger.json"),
            "--finalize-dir",
            str(out_dir),
            "--strict",
        ],
    )
    assert_true(res.returncode == 1, f"Expected rc=1, got {res.returncode}")
    audit = json.loads((out_dir / "polish_audit.json").read_text(encoding="utf-8"))
    codes = {(f["severity"], f["code"]) for f in audit["findings"]}
    assert_true(("error", "NEGATION_ADDED") in codes, f"Missing NEGATION_ADDED in {codes}")
    assert_true(("error", "FABRICATED_FORMULAS") in codes, f"Missing FABRICATED_FORMULAS in {codes}")
    assert_true(
        ("warning", "QUALIFIER_DROPPED_PENDING_CONFIRMATION") in codes or ("error", "QUALIFIER_DROPPED") in codes,
        f"Qualifier drop was silently bypassed in {codes}",
    )


def test_t05_unchanged_confirmation_in_result_json(tmp: Path) -> None:
    prof = tmp / "t05_prof.json"
    run_py("pre_scan_manuscript.py", ["--input", str(EXAMPLE_DIR / "draft_paper.tex"), "--out", str(prof)])
    pack = tmp / "t05_pack.json"
    pack.write_text(
        json.dumps(
            {
                "edits": [
                    {
                        "sentence_id": "P01-S01",
                        "requires_author_confirmation": True,
                        "author_confirmation_note": "Verify contradictory voltage 3.2 kV vs 2.8 kV.",
                    }
                ]
            }
        ),
        encoding="utf-8",
    )
    out_dir = tmp / "t05_out"
    p = run_py(
        "apply_polish_pack.py",
        [
            "--profile",
            str(prof),
            "--pack",
            str(pack),
            "--out-ledger",
            str(tmp / "t05_ledger.json"),
            "--finalize-dir",
            str(out_dir),
        ],
    )
    assert_true(p.returncode == 0, f"Unexpected failure: {p.stderr}")
    res = json.loads((out_dir / "result.json").read_text(encoding="utf-8"))
    assert_true(res["uncertainty"]["author_confirmations_flagged"] == 1, "Expected 1 flagged confirmation")
    vb_items = res["version_and_boundaries"]["author_confirmation_items"]
    assert_true(
        len(vb_items) == 1 and vb_items[0]["sentence_id"] == "P01-S01",
        f"Unchanged confirmation item lost in result.json: {vb_items}",
    )
    assert_true(
        len(res.get("author_confirmations", [])) == 1,
        f"Top-level/pool author_confirmations mismatch: {res.get('author_confirmations')}",
    )


def test_t06_output_contract_validation(tmp: Path) -> None:
    prof = tmp / "t06_prof.json"
    run_py("pre_scan_manuscript.py", ["--input", str(EXAMPLE_DIR / "draft_paper.tex"), "--out", str(prof)])
    pack = tmp / "t06_pack.json"
    pack.write_text(json.dumps({"edits": []}), encoding="utf-8")

    # 6a: Rich contract with integer, boolean, string, enum, nested object
    case_ok = tmp / "case_ok.json"
    case_ok.write_text(
        json.dumps(
            {
                "case_id": "case-adv-06",
                "output_contract": {
                    "type": "object",
                    "required": ["case_id", "polished_manuscript_path", "modified_sentences", "passed", "nested_metrics"],
                    "properties": {
                        "case_id": {"type": "string"},
                        "polished_manuscript_path": {"type": "string"},
                        "modified_sentences": {"type": "integer"},
                        "passed": {"type": "boolean"},
                        "nested_metrics": {
                            "type": "object",
                            "required": ["anchor_conservation_rate"],
                            "properties": {"anchor_conservation_rate": {"type": "number"}},
                        },
                        "unmapped_secret_score": {"type": "integer"},
                    },
                },
            }
        ),
        encoding="utf-8",
    )
    out_dir = tmp / "t06_out"
    p = run_py(
        "apply_polish_pack.py",
        [
            "--profile",
            str(prof),
            "--pack",
            str(pack),
            "--out-ledger",
            str(tmp / "t06_ledger.json"),
            "--finalize-dir",
            str(out_dir),
            "--case-json",
            str(case_ok),
        ],
    )
    assert_true(p.returncode == 0, f"apply failed: {p.stderr}")
    res = json.loads((out_dir / "result.json").read_text(encoding="utf-8"))
    assert_true(isinstance(res["modified_sentences"], int) and not isinstance(res["modified_sentences"], bool), f"modified_sentences must be int: {res['modified_sentences']!r}")
    assert_true(isinstance(res["passed"], bool), f"passed must be bool: {res['passed']!r}")
    assert_true(res["polished_manuscript_path"].endswith("polished_manuscript.tex"), f"polished_manuscript_path wrong: {res['polished_manuscript_path']!r}")
    assert_true(isinstance(res["nested_metrics"]["anchor_conservation_rate"], (int, float)), f"nested_metrics wrong: {res['nested_metrics']!r}")
    assert_true(res.get("contract_valid") is True, f"Expected contract_valid=True, got {res.get('contract_valid')}, unmapped={res.get('unmapped_required')}, invalid={res.get('invalid_fields')}")

    # 6b: Explicit --case-json missing case_id must fail fast
    case_no_id = tmp / "case_no_id.json"
    case_no_id.write_text(json.dumps({"output_contract": {"properties": {"case_id": {"type": "string"}}}}), encoding="utf-8")
    p_bad = run_py(
        "apply_polish_pack.py",
        [
            "--profile",
            str(prof),
            "--pack",
            str(pack),
            "--out-ledger",
            str(tmp / "t06b_ledger.json"),
            "--finalize-dir",
            str(tmp / "t06b_out"),
            "--case-json",
            str(case_no_id),
        ],
    )
    assert_true(p_bad.returncode != 0, f"Explicit --case-json without case_id must fail fast, got rc={p_bad.returncode}")


def test_t07_fail_fast_missing_malformed_and_collision(tmp: Path) -> None:
    doc = tmp / "draft.md"
    doc.write_text("This is a valid sentence.\n", encoding="utf-8")
    prof = tmp / "t07_prof.json"
    run_py("pre_scan_manuscript.py", ["--input", str(doc), "--out", str(prof)])
    pack = tmp / "t07_pack.json"
    pack.write_text(json.dumps({"edits": []}), encoding="utf-8")

    # 7a: Missing --glossary
    p1 = run_py(
        "apply_polish_pack.py",
        ["--profile", str(prof), "--pack", str(pack), "--glossary", str(tmp / "NO_SUCH_GLOSSARY.json"), "--out-ledger", str(tmp / "l1.json")],
    )
    assert_true(p1.returncode != 0, "Missing explicit --glossary must fail fast")

    # 7b: Missing --case-json
    p2 = run_py(
        "apply_polish_pack.py",
        [
            "--profile",
            str(prof),
            "--pack",
            str(pack),
            "--case-json",
            str(tmp / "NO_SUCH_CASE.json"),
            "--out-ledger",
            str(tmp / "l2.json"),
            "--finalize-dir",
            str(tmp / "out2"),
        ],
    )
    assert_true(p2.returncode != 0, "Missing explicit --case-json must fail fast")

    # 7c: Malformed JSON pack -> structured JSON error on stderr (no Traceback)
    bad_pack = tmp / "bad.json"
    bad_pack.write_text("{bad json", encoding="utf-8")
    p3 = run_py(
        "apply_polish_pack.py",
        ["--profile", str(prof), "--pack", str(bad_pack), "--out-ledger", str(tmp / "l3.json")],
    )
    assert_true(p3.returncode != 0, "Malformed JSON pack must fail")
    assert_true("Traceback" not in p3.stderr, f"Should emit structured JSON error, not Traceback: {p3.stderr}")
    err_obj = json.loads(p3.stderr)
    assert_true(err_obj.get("status") == "error", f"Expected structured error JSON, got {err_obj}")

    # 7d: Output path collision (--out-manuscript == input manuscript or result.json)
    p4 = run_py(
        "apply_polish_pack.py",
        [
            "--profile",
            str(prof),
            "--pack",
            str(pack),
            "--out-ledger",
            str(tmp / "l4.json"),
            "--finalize-dir",
            str(tmp / "out4"),
            "--out-manuscript",
            str(doc),
        ],
    )
    assert_true(p4.returncode != 0, "Output path colliding with input manuscript must be blocked")

    out5 = tmp / "out5"
    p5 = run_py(
        "apply_polish_pack.py",
        [
            "--profile",
            str(prof),
            "--pack",
            str(pack),
            "--out-ledger",
            str(tmp / "l5.json"),
            "--finalize-dir",
            str(out5),
            "--out-manuscript",
            str(out5 / "result.json"),
        ],
    )
    assert_true(p5.returncode != 0, "Output path colliding with reserved result.json must be blocked")


def test_t08_meta_file_guard(tmp: Path) -> None:
    for fname in ("task.md", "case.json", "SKILL.md"):
        f = tmp / fname
        f.write_text("# Meta file\nSome instructions.\n", encoding="utf-8")
        p = run_py("pre_scan_manuscript.py", ["--input", str(f), "--out", str(tmp / f"{fname}.prof.json")])
        assert_true(p.returncode != 0, f"Meta file {fname} should be blocked by default")


def test_t09_acronym_and_case_drift(tmp: Path) -> None:
    doc = tmp / "t09.tex"
    doc.write_text(
        "\\section{Intro}\n"
        "In this work, Electroadhesion is studied. Later, electroadhesion is measured. "
        "Also, PI is used before Polyimide (PI) is defined.\n",
        encoding="utf-8",
    )
    prof = tmp / "t09_prof.json"
    p = run_py("pre_scan_manuscript.py", ["--input", str(doc), "--out", str(prof)])
    assert_true(p.returncode == 0, f"pre_scan failed: {p.stderr}")
    data = json.loads(prof.read_text(encoding="utf-8"))
    tscan = data["terminology_scan"]
    ai_types = {(x["acronym"], x["type"]) for x in tscan["acronym_issues"]}
    assert_true(("PI", "used_before_definition") in ai_types, f"Same-sentence used_before_definition missed: {tscan['acronym_issues']}")
    pi_rec = next((x for x in tscan["acronyms"] if x["acronym"] == "PI"), None)
    assert_true(pi_rec is not None and pi_rec["definitions"][0]["expansion"] == "Polyimide", f"Greedy acronym expansion bug: {pi_rec}")
    vc_keys = {x["concept_key"] for x in tscan["variant_clusters"]}
    assert_true("electroadhesion" in vc_keys, f"Case-only terminology drift missed: {tscan['variant_clusters']}")


def test_t10_crlf_utf8_byte_exact_roundtrip(tmp: Path) -> None:
    raw_text = (
        "# Abstract\r\n"
        "本文研究 α=0.5 时的吸附力 $F_n = 3.2 \\pm 0.1\\text{ kV}$。\r\n"
        "However, it may improve performance under dry conditions (< 55% RH).\r\n"
    )
    raw_bytes = raw_text.encode("utf-8")
    src = tmp / "crlf.md"
    src.write_bytes(raw_bytes)
    prof = tmp / "crlf_prof.json"
    p1 = run_py("pre_scan_manuscript.py", ["--input", str(src), "--out", str(prof)])
    assert_true(p1.returncode == 0, f"pre_scan failed: {p1.stderr}")
    pack = tmp / "crlf_pack.json"
    pack.write_text(json.dumps({"edits": []}), encoding="utf-8")
    out_dir = tmp / "crlf_out"
    p2 = run_py(
        "apply_polish_pack.py",
        [
            "--profile",
            str(prof),
            "--pack",
            str(pack),
            "--out-ledger",
            str(tmp / "crlf_ledger.json"),
            "--finalize-dir",
            str(out_dir),
            "--strict",
        ],
    )
    assert_true(p2.returncode == 0, f"apply failed: {p2.stderr}")
    out_bytes = (out_dir / "polished_manuscript.md").read_bytes()
    assert_true(
        out_bytes == raw_bytes,
        f"CRLF roundtrip not byte-exact: in_len={len(raw_bytes)} out_len={len(out_bytes)} has_cr_cr_lf={b'\\r\\r\\n' in out_bytes}",
    )


def test_t11_final_contract_revalidation_and_full_array(tmp: Path) -> None:
    prof = tmp / "t11_prof.json"
    run_py("pre_scan_manuscript.py", ["--input", str(EXAMPLE_DIR / "draft_paper.tex"), "--out", str(prof)])
    pack = tmp / "t11_pack.json"
    pack.write_text(json.dumps({"edits": []}), encoding="utf-8")

    # 11a: Contract defines `status` as object + required key absent from properties
    case_bad_status = tmp / "case_bad_status.json"
    case_bad_status.write_text(
        json.dumps(
            {
                "case_id": "case-t11a",
                "output_contract": {
                    "type": "object",
                    "required": ["case_id", "status", "phantom_required_key"],
                    "properties": {
                        "case_id": {"type": "string"},
                        "status": {"type": "object", "properties": {}},
                    },
                },
            }
        ),
        encoding="utf-8",
    )
    out_a = tmp / "out_a"
    p_a = run_py(
        "apply_polish_pack.py",
        [
            "--profile",
            str(prof),
            "--pack",
            str(pack),
            "--out-ledger",
            str(tmp / "l_a.json"),
            "--finalize-dir",
            str(out_a),
            "--case-json",
            str(case_bad_status),
        ],
    )
    assert_true(p_a.returncode == 0, f"apply failed: {p_a.stderr}")
    res_a = json.loads((out_a / "result.json").read_text(encoding="utf-8"))
    assert_true(
        res_a["contract_valid"] is False,
        f"Expected contract_valid=False for status type conflict / missing phantom required key, got {res_a['contract_valid']}",
    )
    assert_true(
        "phantom_required_key" in (res_a.get("unmapped_required") or [])
        or any("phantom_required_key" in x for x in (res_a.get("invalid_fields") or [])),
        f"Missed required key absent from properties: unmapped={res_a.get('unmapped_required')} invalid={res_a.get('invalid_fields')}",
    )

    # 11b: Array validation must NOT stop at 25 items (item index 28 is invalid int inside string array)
    case_arr = tmp / "case_arr.json"
    case_arr.write_text(
        json.dumps(
            {
                "case_id": "case-t11b",
                "output_contract": {
                    "type": "object",
                    "required": ["case_id", "long_tags"],
                    "properties": {
                        "case_id": {"type": "string"},
                        "long_tags": {"type": "array", "items": {"type": "string"}},
                    },
                },
            }
        ),
        encoding="utf-8",
    )
    ov_arr = tmp / "ov_arr.json"
    tags = [f"tag-{i}" for i in range(30)]
    tags[28] = 999  # invalid beyond index 25
    ov_arr.write_text(json.dumps({"long_tags": tags}), encoding="utf-8")
    out_b = tmp / "out_b"
    p_b = run_py(
        "apply_polish_pack.py",
        [
            "--profile",
            str(prof),
            "--pack",
            str(pack),
            "--out-ledger",
            str(tmp / "l_b.json"),
            "--finalize-dir",
            str(out_b),
            "--case-json",
            str(case_arr),
            "--overrides-json",
            str(ov_arr),
        ],
    )
    assert_true(p_b.returncode == 0, f"apply failed: {p_b.stderr}")
    res_b = json.loads((out_b / "result.json").read_text(encoding="utf-8"))
    assert_true(
        res_b["contract_valid"] is False and any("long_tags[28]" in x for x in (res_b.get("invalid_fields") or [])),
        f"Array validation truncated before index 28: valid={res_b.get('contract_valid')} invalid={res_b.get('invalid_fields')}",
    )


def test_t12_clause_scope_migration(tmp: Path) -> None:
    doc = tmp / "t12.md"
    doc.write_text("The method may reduce bias, but it does not improve accuracy.\n", encoding="utf-8")
    prof = tmp / "t12_prof.json"
    run_py("pre_scan_manuscript.py", ["--input", str(doc), "--out", str(prof)])
    pack = tmp / "t12_pack.json"
    pack.write_text(
        json.dumps(
            {
                "edits": [
                    {
                        "sentence_id": "P01-S01",
                        "polished": "The method reduces bias, but it may not improve accuracy.",
                        "edit_types": ["minimal_edit_clarity"],
                        "rationale": "Moved 'may' from first clause to second clause.",
                    }
                ]
            }
        ),
        encoding="utf-8",
    )
    out_dir = tmp / "t12_out"
    p = run_py(
        "apply_polish_pack.py",
        [
            "--profile",
            str(prof),
            "--pack",
            str(pack),
            "--out-ledger",
            str(tmp / "t12_ledger.json"),
            "--finalize-dir",
            str(out_dir),
            "--strict",
        ],
    )
    assert_true(p.returncode == 1, f"Clause hedging scope shift must fail --strict, got rc={p.returncode}")
    audit = json.loads((out_dir / "polish_audit.json").read_text(encoding="utf-8"))
    codes = {f["code"] for f in audit["findings"] if f["severity"] == "error"}
    assert_true(
        "CLAUSE_HEDGING_SCOPE_SHIFT" in codes,
        f"Expected CLAUSE_HEDGING_SCOPE_SHIFT in {codes}",
    )


def test_t13_atomic_publish_and_full_collision(tmp: Path) -> None:
    doc = tmp / "draft.md"
    doc.write_text("This is a clean sentence.\n", encoding="utf-8")
    prof = tmp / "t13_prof.json"
    run_py("pre_scan_manuscript.py", ["--input", str(doc), "--out", str(prof)])
    orig_prof_bytes = prof.read_bytes()
    pack = tmp / "t13_pack.json"
    pack.write_text(json.dumps({"edits": []}), encoding="utf-8")

    # 13a: --out-ledger colliding with --profile must fail BEFORE mutating profile
    p1 = run_py(
        "apply_polish_pack.py",
        ["--profile", str(prof), "--pack", str(pack), "--out-ledger", str(prof)],
    )
    assert_true(p1.returncode != 0, "out-ledger colliding with profile must fail")
    assert_true(prof.read_bytes() == orig_prof_bytes, "Profile file was overwritten before collision check!")

    # 13b: Failing build_result_json (case.json without case_id) must leave finalize-dir clean (no partial/stale files)
    bad_case = tmp / "bad_case.json"
    bad_case.write_text(json.dumps({"output_contract": {}}), encoding="utf-8")
    out_dir = tmp / "t13_out"
    ledger_out = tmp / "t13_ledger.json"
    p2 = run_py(
        "apply_polish_pack.py",
        [
            "--profile",
            str(prof),
            "--pack",
            str(pack),
            "--out-ledger",
            str(ledger_out),
            "--finalize-dir",
            str(out_dir),
            "--case-json",
            str(bad_case),
        ],
    )
    assert_true(p2.returncode != 0, "Missing case_id must fail")
    assert_true(
        not (out_dir / "polished_manuscript.md").exists() and not ledger_out.exists(),
        "Atomic staging violated: partial files were written despite build_result_json failure!",
    )


def test_t14_renamed_spec_and_bad_ext_guard(tmp: Path) -> None:
    renamed_spec = tmp / "prompt_copy.md"
    renamed_spec.write_text(
        "## Harbor技术提交约定\n# Runtime contract\nCreate /app/submission/SKILL.md.\n",
        encoding="utf-8",
    )
    p1 = run_py("pre_scan_manuscript.py", ["--input", str(renamed_spec), "--out", str(tmp / "p1.json")])
    assert_true(p1.returncode != 0, "Renamed Harbor spec file must be blocked by content guard")

    bad_ext = tmp / "payload.json"
    bad_ext.write_text('{"text": "not a manuscript"}', encoding="utf-8")
    p2 = run_py("pre_scan_manuscript.py", ["--input", str(bad_ext), "--out", str(tmp / "p2.json")])
    assert_true(p2.returncode != 0, "Non-manuscript .json extension must be blocked by default")


def test_t15_overrides_forwarding_and_example_parity(tmp: Path) -> None:
    prof = tmp / "t15_prof.json"
    run_py("pre_scan_manuscript.py", ["--input", str(EXAMPLE_DIR / "draft_paper.tex"), "--register", "journal_paper", "--out", str(prof)])

    case_custom = tmp / "case_custom.json"
    case_custom.write_text(
        json.dumps(
            {
                "case_id": "case-t15",
                "output_contract": {
                    "type": "object",
                    "required": ["case_id", "custom_reviewer_note"],
                    "properties": {
                        "case_id": {"type": "string"},
                        "custom_reviewer_note": {"type": "string"},
                    },
                },
            }
        ),
        encoding="utf-8",
    )
    ov = tmp / "ov.json"
    ov.write_text(json.dumps({"custom_reviewer_note": "All edits verified."}), encoding="utf-8")
    out_dir = tmp / "t15_out"
    p = run_py(
        "apply_polish_pack.py",
        [
            "--profile",
            str(prof),
            "--pack",
            str(EXAMPLE_DIR / "edit_pack_pass.json"),
            "--glossary",
            str(EXAMPLE_DIR / "glossary.json"),
            "--out-ledger",
            str(tmp / "t15_ledger.json"),
            "--finalize-dir",
            str(out_dir),
            "--case-json",
            str(case_custom),
            "--overrides-json",
            str(ov),
            "--strict",
        ],
    )
    assert_true(p.returncode == 0, f"overrides forwarding failed: {p.stdout}\n{p.stderr}")
    res = json.loads((out_dir / "result.json").read_text(encoding="utf-8"))
    assert_true(res.get("contract_valid") is True and res.get("custom_reviewer_note") == "All edits verified.", f"Override not applied: {res}")

    # Parity check between edit_pack_pass.json and polish_ledger_pass.json
    compiled_ledger = json.loads((tmp / "t15_ledger.json").read_text(encoding="utf-8"))
    legacy_ledger = json.loads((EXAMPLE_DIR / "polish_ledger_pass.json").read_text(encoding="utf-8"))
    comp_pol = [e["polished"] for e in compiled_ledger["entries"]]
    leg_pol = [e["polished"] for e in legacy_ledger["entries"]]
    assert_true(comp_pol == leg_pol, f"Example parity drift: {comp_pol} != {leg_pol}")


def test_t16_combinator_schema_and_status_truth(tmp: Path) -> None:
    prof = tmp / "t16_prof.json"
    run_py("pre_scan_manuscript.py", ["--input", str(EXAMPLE_DIR / "draft_paper.tex"), "--register", "journal_paper", "--out", str(prof)])

    case_combo = tmp / "case_combo.json"
    case_combo.write_text(
        json.dumps(
            {
                "case_id": "case-t16a",
                "output_contract": {
                    "type": "object",
                    "required": ["case_id", "tags_combo", "oneof_val", "contract_valid"],
                    "properties": {
                        "case_id": {"type": "string"},
                        "contract_valid": {"type": "boolean"},
                        "tags_combo": {
                            "anyOf": [
                                {"type": "array", "minItems": 1, "items": {"type": "string"}},
                                {"type": "string", "minLength": 2},
                            ]
                        },
                        "oneof_val": {
                            "oneOf": [
                                {"type": "integer"},
                                {"type": "number"},
                            ]
                        },
                    },
                },
            }
        ),
        encoding="utf-8",
    )
    ov = tmp / "ov16.json"
    ov.write_text(json.dumps({"tags_combo": [], "oneof_val": 5}), encoding="utf-8")
    out_a = tmp / "out_a"
    p_a = run_py(
        "apply_polish_pack.py",
        [
            "--profile",
            str(prof),
            "--pack",
            str(EXAMPLE_DIR / "edit_pack_pass.json"),
            "--glossary",
            str(EXAMPLE_DIR / "glossary.json"),
            "--out-ledger",
            str(tmp / "l_a.json"),
            "--finalize-dir",
            str(out_a),
            "--case-json",
            str(case_combo),
            "--overrides-json",
            str(ov),
        ],
    )
    assert_true(p_a.returncode == 0, f"apply failed: {p_a.stderr}")
    res_a = json.loads((out_a / "result.json").read_text(encoding="utf-8"))
    inv = " | ".join(res_a.get("invalid_fields") or [])
    assert_true(res_a["contract_valid"] is False, f"Expected contract_valid=False for anyOf/oneOf failure, got {res_a}")
    assert_true("tags_combo" in inv and "oneof_val" in inv, f"Expected both anyOf and oneOf failures in {inv}")

    case_enum = tmp / "case_enum.json"
    case_enum.write_text(
        json.dumps(
            {
                "case_id": "case-t16b",
                "output_contract": {
                    "type": "object",
                    "required": ["case_id", "status"],
                    "properties": {
                        "case_id": {"type": "string"},
                        "status": {"type": "string", "enum": ["completed"]},
                    },
                },
            }
        ),
        encoding="utf-8",
    )
    out_b = tmp / "out_b"
    p_b = run_py(
        "apply_polish_pack.py",
        [
            "--profile",
            str(prof),
            "--pack",
            str(EXAMPLE_DIR / "edit_pack_trap.json"),
            "--glossary",
            str(EXAMPLE_DIR / "glossary.json"),
            "--out-ledger",
            str(tmp / "l_b.json"),
            "--finalize-dir",
            str(out_b),
            "--case-json",
            str(case_enum),
        ],
    )
    assert_true(p_b.returncode == 0, f"apply failed: {p_b.stderr}")
    stdout_obj = json.loads(p_b.stdout)
    res_b = json.loads((out_b / "result.json").read_text(encoding="utf-8"))
    assert_true(
        res_b["status"] == "partial" and stdout_obj["status"] == "partial",
        f"Disk vs stdout status mismatch or dishonest completed: disk={res_b['status']}, stdout={stdout_obj['status']}",
    )
    assert_true(res_b["contract_valid"] is False, "Expected contract_valid=False when honest status conflicts with enum")


def test_t17_clause_reorder_and_relative_clause_migration(tmp: Path) -> None:
    doc = tmp / "t17.md"
    doc.write_text(
        "The method may reduce bias, and it does not improve accuracy.\n"
        "The membrane that may retain dye does not release solvent.\n"
        "The filter may retain dye, but the solvent is not removed.\n",
        encoding="utf-8",
    )
    prof = tmp / "t17_prof.json"
    run_py("pre_scan_manuscript.py", ["--input", str(doc), "--out", str(prof)])

    pack_bad = tmp / "t17_bad.json"
    pack_bad.write_text(
        json.dumps(
            {
                "edits": [
                    {
                        "sentence_id": "P01-S01",
                        "polished": "The method reduces bias and may not improve accuracy.",
                        "edit_types": ["minimal_edit_clarity"],
                        "rationale": "Removed comma before 'and' and shifted 'may' to second predicate.",
                    },
                    {
                        "sentence_id": "P01-S02",
                        "polished": "The membrane that does not retain dye may release solvent.",
                        "edit_types": ["minimal_edit_clarity"],
                        "rationale": "Swapped 'may' and 'does not' between relative clause and main clause.",
                    },
                ]
            }
        ),
        encoding="utf-8",
    )
    out_bad = tmp / "t17_out_bad"
    p_bad = run_py(
        "apply_polish_pack.py",
        [
            "--profile",
            str(prof),
            "--pack",
            str(pack_bad),
            "--out-ledger",
            str(tmp / "t17_l_bad.json"),
            "--finalize-dir",
            str(out_bad),
            "--strict",
        ],
    )
    assert_true(p_bad.returncode == 1, f"Clause-count collapse & relative-clause swap must fail --strict, got rc={p_bad.returncode}")
    audit_bad = json.loads((out_bad / "polish_audit.json").read_text(encoding="utf-8"))
    s1_codes = {f["code"] for f in audit_bad["findings"] if f["sentence_id"] == "P01-S01" and f["severity"] == "error"}
    s2_codes = {f["code"] for f in audit_bad["findings"] if f["sentence_id"] == "P01-S02" and f["severity"] == "error"}
    assert_true(any("SCOPE_SHIFT" in c for c in s1_codes), f"Missed S01 clause-collapse scope shift: {s1_codes}")
    assert_true(any("SCOPE_SHIFT" in c for c in s2_codes), f"Missed S02 relative-clause scope shift: {s2_codes}")

    pack_ok = tmp / "t17_ok.json"
    pack_ok.write_text(
        json.dumps(
            {
                "edits": [
                    {
                        "sentence_id": "P01-S03",
                        "polished": "The solvent is not removed, but dye may be retained by the filter.",
                        "edit_types": ["minimal_edit_clarity"],
                        "rationale": "Reordered clauses for flow while keeping negation on solvent removal and 'may' on dye retention.",
                    }
                ]
            }
        ),
        encoding="utf-8",
    )
    out_ok = tmp / "t17_out_ok"
    p_ok = run_py(
        "apply_polish_pack.py",
        [
            "--profile",
            str(prof),
            "--pack",
            str(pack_ok),
            "--out-ledger",
            str(tmp / "t17_l_ok.json"),
            "--finalize-dir",
            str(out_ok),
            "--strict",
        ],
    )
    assert_true(p_ok.returncode == 0, f"Meaning-preserving clause reorder was falsely blocked: {p_ok.stdout}\n{p_ok.stderr}")


def test_t18_rollback_prescan_collision_and_staged_name(tmp: Path) -> None:
    doc = tmp / "draft.md"
    doc.write_text("This is a clean sentence.\n", encoding="utf-8")
    orig_bytes = doc.read_bytes()

    p_pre = run_py("pre_scan_manuscript.py", ["--input", str(doc), "--out", str(doc)])
    assert_true(p_pre.returncode != 0, "pre_scan --out == --input must fail")
    assert_true(doc.read_bytes() == orig_bytes, "Source manuscript was overwritten by pre_scan!")

    prof = tmp / "prof.json"
    run_py("pre_scan_manuscript.py", ["--input", str(doc), "--out", str(prof)])
    pack = tmp / "pack.json"
    pack.write_text(json.dumps({"edits": []}), encoding="utf-8")

    out_b = tmp / "out_b"
    custom_ms = out_b / "sub" / "polish_audit.json"
    p_b = run_py(
        "apply_polish_pack.py",
        [
            "--profile",
            str(prof),
            "--pack",
            str(pack),
            "--out-ledger",
            str(tmp / "l_b.json"),
            "--finalize-dir",
            str(out_b),
            "--out-manuscript",
            str(custom_ms),
        ],
    )
    assert_true(p_b.returncode == 0, f"custom sub/polish_audit.json manuscript failed: {p_b.stderr}")
    audit_obj = json.loads((out_b / "polish_audit.json").read_text(encoding="utf-8"))
    assert_true(audit_obj.get("schema_version") == "academic-polish-audit/v2", "Staged audit was clobbered by manuscript basename!")

    out_c = tmp / "out_c"
    out_c.mkdir(parents=True, exist_ok=True)
    old_res = out_c / "result.json"
    old_res.write_text('{"sentinel": "old"}', encoding="utf-8")
    bad_ms_dir = out_c / "dir_collision.md"
    bad_ms_dir.mkdir(parents=True, exist_ok=True)
    p_c = run_py(
        "apply_polish_pack.py",
        [
            "--profile",
            str(prof),
            "--pack",
            str(pack),
            "--out-ledger",
            str(tmp / "l_c.json"),
            "--finalize-dir",
            str(out_c),
            "--out-manuscript",
            str(bad_ms_dir),
        ],
    )
    assert_true(p_c.returncode != 0, "Publish to existing directory must fail")
    assert_true(
        old_res.read_text(encoding="utf-8") == '{"sentinel": "old"}' and not (out_c / "polish_audit.json").exists(),
        "Publish failure left half-published artifacts or corrupted old result.json!",
    )


def test_t19_legitimate_markdown_and_harbor_paper_not_blocked(tmp: Path) -> None:
    md_paper = tmp / "paper.md"
    md_paper.write_text(
        "---\ntitle: \"A Study on Author Name and Description\"\nname: \"Alice Smith\"\ndescription: \"Draft manuscript\"\n---\n"
        "# Introduction\nThis paper evaluates language skill transfer in robotics.\n",
        encoding="utf-8",
    )
    p1 = run_py("pre_scan_manuscript.py", ["--input", str(md_paper), "--out", str(tmp / "p1.json")])
    assert_true(p1.returncode == 0, f"Legitimate Markdown paper with frontmatter was falsely blocked: {p1.stderr}")

    harbor_paper = tmp / "harbor_study.md"
    harbor_paper.write_text(
        "# Evaluation of Agent Benchmarks\n"
        "In our experiments, agents were evaluated using `# Runtime contract` prompts in the Harbor suite.\n",
        encoding="utf-8",
    )
    p2 = run_py("pre_scan_manuscript.py", ["--input", str(harbor_paper), "--out", str(tmp / "p2.json")])
    assert_true(p2.returncode == 0, f"Legitimate paper mentioning Harbor in prose was falsely blocked: {p2.stderr}")


def test_t20_shape_adaptable_override_and_exact_ledger_parity(tmp: Path) -> None:
    prof = tmp / "t20_prof.json"
    run_py("pre_scan_manuscript.py", ["--input", str(EXAMPLE_DIR / "draft_paper.tex"), "--register", "journal_paper", "--out", str(prof)])

    case_shape = tmp / "case_shape.json"
    case_shape.write_text(
        json.dumps(
            {
                "case_id": "case-t20",
                "output_contract": {
                    "type": "object",
                    "required": ["case_id", "sources"],
                    "properties": {
                        "case_id": {"type": "string"},
                        "sources": {"type": "array", "items": {"type": "string"}},
                    },
                },
            }
        ),
        encoding="utf-8",
    )
    ov = tmp / "ov20.json"
    ov.write_text(json.dumps({"sources": ["draft_paper.tex"]}), encoding="utf-8")
    out_dir = tmp / "t20_out"
    p = run_py(
        "apply_polish_pack.py",
        [
            "--profile",
            str(prof),
            "--pack",
            str(EXAMPLE_DIR / "edit_pack_pass.json"),
            "--glossary",
            str(EXAMPLE_DIR / "glossary.json"),
            "--out-ledger",
            str(tmp / "t20_ledger.json"),
            "--finalize-dir",
            str(out_dir),
            "--case-json",
            str(case_shape),
            "--overrides-json",
            str(ov),
            "--strict",
        ],
    )
    assert_true(p.returncode == 0, f"Shape-adaptable override on 'sources' failed: {p.stdout}\n{p.stderr}")
    res = json.loads((out_dir / "result.json").read_text(encoding="utf-8"))
    assert_true(res["contract_valid"] is True and res["sources"] == ["draft_paper.tex"], f"Shape override not applied: {res}")

    compiled_ledger = json.loads((tmp / "t20_ledger.json").read_text(encoding="utf-8"))
    legacy_ledger = json.loads((EXAMPLE_DIR / "polish_ledger_pass.json").read_text(encoding="utf-8"))
    assert_true(len(compiled_ledger["entries"]) == len(legacy_ledger["entries"]), "Pass ledger entry count mismatch")
    parity_fields = (
        "sentence_id",
        "action",
        "original",
        "polished",
        "edit_ratio",
        "inline_diff",
        "edit_types",
        "rationale",
        "requires_author_confirmation",
        "author_confirmation_note",
    )
    for ce, le in zip(compiled_ledger["entries"], legacy_ledger["entries"]):
        for k in parity_fields:
            assert_true(ce.get(k) == le.get(k), f"Pass ledger parity mismatch on {ce.get('sentence_id')}.{k}: {ce.get(k)} != {le.get(k)}")

    # Also verify trap pack -> polish_ledger_trap.json full-field parity
    trap_ledger_p = tmp / "t20_trap_ledger.json"
    p_trap_comp = run_py(
        "apply_polish_pack.py",
        [
            "--profile",
            str(prof),
            "--pack",
            str(EXAMPLE_DIR / "edit_pack_trap.json"),
            "--glossary",
            str(EXAMPLE_DIR / "glossary.json"),
            "--out-ledger",
            str(trap_ledger_p),
        ],
    )
    assert_true(p_trap_comp.returncode == 0, f"Trap ledger compile failed: {p_trap_comp.stderr}")
    compiled_trap = json.loads(trap_ledger_p.read_text(encoding="utf-8"))
    legacy_trap = json.loads((EXAMPLE_DIR / "polish_ledger_trap.json").read_text(encoding="utf-8"))
    assert_true(len(compiled_trap["entries"]) == len(legacy_trap["entries"]), "Trap ledger entry count mismatch")
    for ce, le in zip(compiled_trap["entries"], legacy_trap["entries"]):
        for k in parity_fields:
            assert_true(ce.get(k) == le.get(k), f"Trap ledger parity mismatch on {ce.get('sentence_id')}.{k}: {ce.get(k)} != {le.get(k)}")


def test_t21_self_referential_contract_boolean_schema_and_status_downgrade_only(tmp: Path) -> None:
    prof = tmp / "t21_prof.json"
    run_py("pre_scan_manuscript.py", ["--input", str(EXAMPLE_DIR / "draft_paper.tex"), "--register", "journal_paper", "--out", str(prof)])
    out_dir = tmp / "t21_out"

    # 21a: Self-referential invalid_fields minItems=1 + boolean schema false + unsupported keyword
    case_self = tmp / "case_self.json"
    case_self.write_text(
        json.dumps(
            {
                "case_id": "case-t21a",
                "output_contract": {
                    "type": "object",
                    "required": ["case_id", "invalid_fields", "forbidden_bool"],
                    "properties": {
                        "case_id": {"type": "string"},
                        "invalid_fields": {"type": "array", "minItems": 1},
                        "forbidden_bool": False,
                    },
                },
            }
        ),
        encoding="utf-8",
    )
    ov = tmp / "ov21.json"
    ov.write_text(json.dumps({"forbidden_bool": "anything"}), encoding="utf-8")
    p_a = run_py(
        "apply_polish_pack.py",
        [
            "--profile",
            str(prof),
            "--pack",
            str(EXAMPLE_DIR / "edit_pack_pass.json"),
            "--glossary",
            str(EXAMPLE_DIR / "glossary.json"),
            "--out-ledger",
            str(tmp / "t21_l.json"),
            "--finalize-dir",
            str(out_dir),
            "--case-json",
            str(case_self),
            "--overrides-json",
            str(ov),
        ],
    )
    assert_true(p_a.returncode == 0, f"apply failed: {p_a.stderr}")
    res_a = json.loads((out_dir / "result.json").read_text(encoding="utf-8"))
    assert_true(
        res_a["contract_valid"] is False and len(res_a["invalid_fields"]) >= 1,
        f"Self-referential/boolean schema bug: valid={res_a['contract_valid']}, invalid={res_a['invalid_fields']}",
    )

    # 21b: Standalone build_result_json.py must NOT allow `--status completed` when audit failed
    res_b_out = tmp / "res_b.json"
    p_b = run_py(
        "build_result_json.py",
        [
            "--profile",
            str(prof),
            "--ledger",
            str(EXAMPLE_DIR / "polish_ledger_trap.json"),
            "--audit",
            str(out_dir / "polish_audit.json"),
            "--manuscript",
            str(out_dir / "polished_manuscript.tex"),
            "--out",
            str(res_b_out),
            "--status",
            "completed",
        ],
    )
    # Prepare a genuine failed audit for trap
    trap_audit = tmp / "trap_audit.json"
    run_py(
        "audit_polish_fidelity.py",
        [
            "--profile",
            str(prof),
            "--ledger",
            str(EXAMPLE_DIR / "polish_ledger_trap.json"),
            "--glossary",
            str(EXAMPLE_DIR / "glossary.json"),
            "--out-json",
            str(trap_audit),
            "--out-md",
            str(tmp / "trap_audit.md"),
        ],
    )
    p_b2 = run_py(
        "build_result_json.py",
        [
            "--profile",
            str(prof),
            "--ledger",
            str(EXAMPLE_DIR / "polish_ledger_trap.json"),
            "--audit",
            str(trap_audit),
            "--manuscript",
            str(out_dir / "polished_manuscript.tex"),
            "--out",
            str(res_b_out),
            "--status",
            "completed",
        ],
    )
    assert_true(p_b2.returncode != 0, "Standalone build_result_json must reject `--status completed` when audit failed!")


def test_t22_shared_subject_compound_predicate_and_synonym_rewrite(tmp: Path) -> None:
    doc = tmp / "t22.md"
    doc.write_text(
        "The extract may inhibit the enzyme and binds it.\n"
        "The assay might flag an anomaly, but the baseline was stable.\n",
        encoding="utf-8",
    )
    prof = tmp / "t22_prof.json"
    run_py("pre_scan_manuscript.py", ["--input", str(doc), "--out", str(prof)])

    # 22a: Shared-subject compound predicate hedge shift MUST be blocked
    pack_bad = tmp / "t22_bad.json"
    pack_bad.write_text(
        json.dumps(
            {
                "edits": [
                    {
                        "sentence_id": "P01-S01",
                        "polished": "The extract inhibits the enzyme and may bind it.",
                        "edit_types": ["minimal_edit_clarity"],
                        "rationale": "Shifted 'may' from first predicate 'inhibit' to second predicate 'bind'.",
                    }
                ]
            }
        ),
        encoding="utf-8",
    )
    out_bad = tmp / "t22_out_bad"
    p_bad = run_py(
        "apply_polish_pack.py",
        [
            "--profile",
            str(prof),
            "--pack",
            str(pack_bad),
            "--out-ledger",
            str(tmp / "t22_l_bad.json"),
            "--finalize-dir",
            str(out_bad),
            "--strict",
        ],
    )
    assert_true(p_bad.returncode == 1, f"Shared-subject compound predicate hedge shift must fail --strict, got rc={p_bad.returncode}")

    # 22b: Synonym-heavy rewrite keeping symmetric hedge distribution should warn for review, NOT hard-error
    pack_syn = tmp / "t22_syn.json"
    pack_syn.write_text(
        json.dumps(
            {
                "edits": [
                    {
                        "sentence_id": "P01-S02",
                        "polished": "The baseline was stable, but the test may identify an outlier.",
                        "edit_types": ["minimal_edit_clarity"],
                        "rationale": "Reordered and replaced 'assay might flag an anomaly' with 'test may identify an outlier'.",
                    }
                ]
            }
        ),
        encoding="utf-8",
    )
    out_syn = tmp / "t22_out_syn"
    p_syn = run_py(
        "apply_polish_pack.py",
        [
            "--profile",
            str(prof),
            "--pack",
            str(pack_syn),
            "--out-ledger",
            str(tmp / "t22_l_syn.json"),
            "--finalize-dir",
            str(out_syn),
            "--strict",
        ],
    )
    assert_true(p_syn.returncode == 0, f"Symmetric synonym rewrite should not hard-error: {p_syn.stdout}\n{p_syn.stderr}")


def test_t23_mid_publish_rollback_and_prescan_out_collision(tmp: Path) -> None:
    doc = tmp / "draft.md"
    doc.write_text("This is a clean sentence.\n", encoding="utf-8")
    prof = tmp / "prof.json"
    out_md = tmp / "sum.md"

    # 23a: pre_scan --out == --out-md must fail fast
    p_col = run_py("pre_scan_manuscript.py", ["--input", str(doc), "--out", str(prof), "--out-md", str(prof)])
    assert_true(p_col.returncode != 0, "pre_scan --out == --out-md must fail fast")

    run_py("pre_scan_manuscript.py", ["--input", str(doc), "--out", str(prof)])
    pack = tmp / "pack.json"
    pack.write_text(json.dumps({"edits": []}), encoding="utf-8")

    # 23b: Mid-publish failure after out_ledger IS replaced (out_ledger pre-exists, out_manuscript is a directory)
    out_dir = tmp / "t23_out"
    out_dir.mkdir(parents=True, exist_ok=True)
    old_ledger = tmp / "old_ledger.json"
    old_ledger.write_text('{"sentinel": "old-ledger"}', encoding="utf-8")
    bad_ms_dir = out_dir / "dir_target.md"
    bad_ms_dir.mkdir(parents=True, exist_ok=True)
    p_fail = run_py(
        "apply_polish_pack.py",
        [
            "--profile",
            str(prof),
            "--pack",
            str(pack),
            "--out-ledger",
            str(old_ledger),
            "--finalize-dir",
            str(out_dir),
            "--out-manuscript",
            str(bad_ms_dir),
        ],
    )
    assert_true(p_fail.returncode != 0, "Publish with directory target must fail")
    assert_true(
        old_ledger.read_text(encoding="utf-8") == '{"sentinel": "old-ledger"}'
        and not (out_dir / "polish_audit.json").exists(),
        f"Mid-publish rollback failed: old_ledger={old_ledger.read_text(encoding='utf-8')}",
    )


def test_t24_frontmatter_paper_with_unquoted_kebab_name(tmp: Path) -> None:
    paper = tmp / "harbor_paper.md"
    paper.write_text(
        "---\n"
        "name: harbor-benchmark\n"
        "description: Evaluation of skill transfer in scientific agents\n"
        "---\n"
        "# Introduction\n"
        "In this manuscript, we evaluate agent performance across scientific domains.\n",
        encoding="utf-8",
    )
    p = run_py("pre_scan_manuscript.py", ["--input", str(paper), "--out", str(tmp / "hp.json")])
    assert_true(p.returncode == 0, f"Legitimate paper with unquoted name/description frontmatter was blocked: {p.stderr}")


TESTS = [
    ("T01_minimal_pass", test_t01_minimal_pass),
    ("T02_trap_pack", test_t02_trap_pack),
    ("T03_empty_and_wiped", test_t03_empty_manuscript_and_wiped_sentence),
    ("T04_polarity_formula_qualifier", test_t04_polarity_formula_and_qualifier_bypass),
    ("T05_unchanged_confirmation", test_t05_unchanged_confirmation_in_result_json),
    ("T06_output_contract", test_t06_output_contract_validation),
    ("T07_fail_fast_and_collision", test_t07_fail_fast_missing_malformed_and_collision),
    ("T08_meta_file_guard", test_t08_meta_file_guard),
    ("T09_acronym_and_case_drift", test_t09_acronym_and_case_drift),
    ("T10_crlf_byte_exact", test_t10_crlf_utf8_byte_exact_roundtrip),
    ("T11_final_contract_and_full_array", test_t11_final_contract_revalidation_and_full_array),
    ("T12_clause_scope_migration", test_t12_clause_scope_migration),
    ("T13_atomic_publish_and_collision", test_t13_atomic_publish_and_full_collision),
    ("T14_renamed_spec_and_bad_ext", test_t14_renamed_spec_and_bad_ext_guard),
    ("T15_overrides_and_example_parity", test_t15_overrides_forwarding_and_example_parity),
    ("T16_combinator_and_status_truth", test_t16_combinator_schema_and_status_truth),
    ("T17_clause_reorder_and_rel_swap", test_t17_clause_reorder_and_relative_clause_migration),
    ("T18_rollback_prescan_and_staged", test_t18_rollback_prescan_collision_and_staged_name),
    ("T19_legit_md_and_harbor_paper", test_t19_legitimate_markdown_and_harbor_paper_not_blocked),
    ("T20_shape_override_and_parity", test_t20_shape_adaptable_override_and_exact_ledger_parity),
    ("T21_self_ref_bool_and_status_guard", test_t21_self_referential_contract_boolean_schema_and_status_downgrade_only),
    ("T22_shared_subj_and_synonym_rewrite", test_t22_shared_subject_compound_predicate_and_synonym_rewrite),
    ("T23_mid_rollback_and_prescan_out_col", test_t23_mid_publish_rollback_and_prescan_out_collision),
    ("T24_frontmatter_kebab_paper", test_t24_frontmatter_paper_with_unquoted_kebab_name),
]


def main() -> int:
    passed = 0
    failed = 0
    with tempfile.TemporaryDirectory() as td:
        base = Path(td)
        for name, fn in TESTS:
            sub = base / name
            sub.mkdir(parents=True, exist_ok=True)
            try:
                fn(sub)
                print(f"[PASS] {name}")
                passed += 1
            except Exception as exc:  # noqa: BLE001
                print(f"[FAIL] {name}: {exc}")
                failed += 1
    print(f"\nSummary: {passed}/{len(TESTS)} passed, {failed} failed.")
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
