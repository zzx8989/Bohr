#!/usr/bin/env python3
"""Self-contained adversarial Red->Green verification suite for structured-literature-notes."""

from __future__ import annotations

import sys

sys.dont_write_bytecode = True

import json
import subprocess
import tempfile
from pathlib import Path
from typing import Callable

SKILL_DIR = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = SKILL_DIR / "scripts"
EXAMPLES_DIR = SKILL_DIR / "examples" / "minimal_notes_example"


def run_py(script_name: str, args: list[str], cwd: Path | None = None) -> subprocess.CompletedProcess[str]:
    cmd = [sys.executable, "-B", str(SCRIPTS_DIR / script_name), *args]
    return subprocess.run(
        cmd,
        cwd=str(cwd) if cwd else None,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )


def make_sample_pack(overrides: dict | None = None) -> dict:
    pack = {
        "paper_metadata": {
            "authors": ["Example Author"],
            "year": 2025,
            "doi": None,
        },
        "paper_card": {
            "research_question": {
                "statement": "Quantify shear adhesion pressure, release speed, and humidity limits.",
                "verification_status": "machine_verified",
                "anchors": ["P-0001", "P-0003", "P-0004"],
            },
            "data_or_specimens": [
                {
                    "statement": "Dry float glass and cast acrylic tested across 5 trials at 23 °C and 40% RH.",
                    "verification_status": "machine_verified",
                    "anchors": ["P-0002"],
                }
            ],
            "method_and_setup": [
                {
                    "statement": "Copper interdigital electrodes (1.2 mm width/spacing) in 50 um polyimide driven at 3.2 kV DC or 5 Hz bipolar.",
                    "verification_status": "machine_verified",
                    "anchors": ["P-0002", "P-0003"],
                }
            ],
            "validity_preconditions": [
                {
                    "precondition": "Reliable clamping holds only below 55% RH on float glass and cast acrylic.",
                    "verification_status": "machine_verified",
                    "anchors": ["P-0002", "P-0004"],
                }
            ],
            "key_quantitative_findings": [
                {
                    "statement": "At 3.2 kV DC, shear adhesion reaches 15.8 kPa on dry glass and 11.4 kPa on cast acrylic; 5 Hz bipolar cuts release time from 1.95 s to 0.18 s.",
                    "preconditions": "3.2 kV DC or 5 Hz bipolar, 23 °C, 40% RH, dry glass/acrylic below 55% RH",
                    "precondition_anchors": ["P-0002", "P-0003", "P-0004"],
                    "counterexample_or_limit": "Above 80% RH with dust contamination, surface breakdown occurs above 3.8 kV.",
                    "limit_anchors": ["P-0004"],
                    "verification_status": "machine_verified",
                    "anchors": ["P-0003"],
                }
            ],
            "concrete_limitations": [
                {
                    "limitation": "Above 80% RH with dust contamination, surface breakdown occurs above 3.8 kV.",
                    "verification_status": "machine_verified",
                    "anchors": ["P-0004"],
                }
            ],
            "unreported_items": [
                {
                    "field_or_question": "Long-term cyclic fatigue beyond 10,000 attachment cycles",
                    "status": "not_reported",
                    "reason": "Explicitly stated as not measured in Section 4.",
                    "checked_anchors": ["P-0004"],
                }
            ],
        },
        "section_summaries": [
            {"section_id": "SEC-001", "role": "Mot", "summary": "Intro", "next": "S2", "anchors": ["SEC-001", "P-0001"]},
            {"section_id": "SEC-002", "role": "Mat", "summary": "Materials", "next": "S3", "anchors": ["SEC-002", "P-0002"]},
            {"section_id": "SEC-003", "role": "Res", "summary": "Results", "next": "S4", "anchors": ["SEC-003", "P-0003"]},
            {"section_id": "SEC-004", "role": "Lim", "summary": "Limits", "next": "", "anchors": ["SEC-004", "P-0004"]},
        ],
        "knowledge_units": [
            {
                "type": "finding",
                "term": "Shear adhesion pressure",
                "aliases": ["shear clamping pressure"],
                "claim": "Reaches 15.8 kPa on dry glass and 11.4 kPa on cast acrylic at 3.2 kV DC.",
                "conditions": "3.2 kV DC, 40% RH, n=5 trials",
                "verification_status": "machine_verified",
                "anchors": ["P-0002", "P-0003"],
            }
        ],
    }
    if overrides:
        pack.update(overrides)
    return pack


def build_base_skeleton(tmp: Path) -> Path:
    skel = tmp / "base_skel.json"
    md = tmp / "base_skel.md"
    r = run_py(
        "parse_paper_structure.py",
        ["--input", str(EXAMPLES_DIR / "sample_paper.md"), "--out", str(skel), "--out-md", str(md)],
        cwd=tmp,
    )
    assert r.returncode == 0, f"base parse failed: {r.stderr or r.stdout}"
    return skel


def test_01_contract_unfulfilled_and_falsy_case_id(tmp: Path) -> None:
    skel = build_base_skeleton(tmp)
    pack = make_sample_pack()
    pack_p = tmp / "pack_01.json"
    pack_p.write_text(json.dumps(pack, ensure_ascii=False), encoding="utf-8")

    # 1a: Unknown output_contract fields & unanswered template arrays must NOT emit completed or stuff summary_text
    case_p = tmp / "case_weird.json"
    case_p.write_text(
        json.dumps(
            {
                "case_id": 0,
                "output_contract": {
                    "case_id": None,
                    "status": None,
                    "answers": [{"q": "What voltage?"}],
                    "custom_int_metric": {"type": "integer"},
                    "custom_required_field": None,
                },
            }
        ),
        encoding="utf-8",
    )
    out_dir = tmp / "out_01"
    r = run_py(
        "apply_notes_pack.py",
        [
            "--skeleton",
            str(skel),
            "--pack",
            str(pack_p),
            "--out-notes",
            str(out_dir / "literature_notes.json"),
            "--finalize-dir",
            str(out_dir),
            "--case-json",
            str(case_p),
            "--strict",
        ],
        cwd=tmp,
    )
    res_p = out_dir / "result.json"
    assert res_p.exists(), f"result.json missing; rc={r.returncode} stderr={r.stderr}"
    res = json.loads(res_p.read_text(encoding="utf-8"))
    assert res.get("case_id") == 0, f"falsy case_id=0 was overwritten to {res.get('case_id')!r}"
    assert res.get("status") != "completed", f"unfulfilled contract falsely marked completed: {res.get('status')}"
    assert res.get("custom_required_field") is None, f"summary_text leaked into custom_required_field: {res.get('custom_required_field')!r}"
    assert res.get("custom_int_metric") is None or isinstance(res.get("custom_int_metric"), int), (
        f"integer contract field corrupted to {res.get('custom_int_metric')!r}"
    )
    assert res.get("answers") == [], f"unanswered template object leaked into answers: {res.get('answers')!r}"


def test_02_unit_mismatch_and_precondition_and_card_numbers(tmp: Path) -> None:
    skel = build_base_skeleton(tmp)

    # 2a: 15.8 kPa -> 15.8 MPa must FAIL strict audit
    notes_mpa = json.loads((EXAMPLES_DIR / "literature_notes_pass.json").read_text(encoding="utf-8-sig"))
    notes_mpa["paper_card"]["key_quantitative_findings"][0]["statement"] = (
        "At 3.2 kV DC, shear adhesion pressure reaches 15.8 MPa on dry glass and 11.4 MPa on cast acrylic."
    )
    mpa_p = tmp / "notes_mpa.json"
    mpa_p.write_text(json.dumps(notes_mpa, ensure_ascii=False), encoding="utf-8")
    r_mpa = run_py(
        "audit_notes.py",
        [
            "--skeleton",
            str(skel),
            "--notes",
            str(mpa_p),
            "--out-json",
            str(tmp / "mpa_a.json"),
            "--out-md",
            str(tmp / "mpa_a.md"),
            "--strict",
        ],
    )
    assert r_mpa.returncode == 1, f"15.8 MPa falsely passed audit! stdout={r_mpa.stdout}"

    # 2b: Finding without per-finding preconditions must NOT get precondition_binding_rate == 1.0 via global fallback
    notes_nopre = json.loads((EXAMPLES_DIR / "literature_notes_pass.json").read_text(encoding="utf-8-sig"))
    notes_nopre["paper_card"]["key_quantitative_findings"][0].pop("preconditions", None)
    notes_nopre["paper_card"]["key_quantitative_findings"][0].pop("conditions", None)
    nopre_p = tmp / "notes_nopre.json"
    nopre_p.write_text(json.dumps(notes_nopre, ensure_ascii=False), encoding="utf-8")
    run_py(
        "audit_notes.py",
        [
            "--skeleton",
            str(skel),
            "--notes",
            str(nopre_p),
            "--out-json",
            str(tmp / "nopre_a.json"),
            "--out-md",
            str(tmp / "nopre_a.md"),
        ],
    )
    nopre_audit = json.loads((tmp / "nopre_a.json").read_text(encoding="utf-8"))
    assert nopre_audit["metrics"]["precondition_binding_rate"] == 0.0, (
        f"missing per-finding precondition falsely got rate={nopre_audit['metrics']['precondition_binding_rate']}"
    )

    # 2c: Numbers inside concrete_limitations / validity_preconditions / checked_anchors must also be audited
    notes_lim = json.loads((EXAMPLES_DIR / "literature_notes_pass.json").read_text(encoding="utf-8-sig"))
    notes_lim["paper_card"]["concrete_limitations"][0]["limitation"] = "Breakdown occurs above 99.9 kV."
    notes_lim["paper_card"]["unreported_items"][0]["checked_anchors"] = ["P-9999"]
    lim_p = tmp / "notes_lim.json"
    lim_p.write_text(json.dumps(notes_lim, ensure_ascii=False), encoding="utf-8")
    r_lim = run_py(
        "audit_notes.py",
        [
            "--skeleton",
            str(skel),
            "--notes",
            str(lim_p),
            "--out-json",
            str(tmp / "lim_a.json"),
            "--out-md",
            str(tmp / "lim_a.md"),
            "--strict",
        ],
    )
    assert r_lim.returncode == 1, f"fabricated 99.9 kV in limitations / P-9999 in checked_anchors passed! stdout={r_lim.stdout}"
    lim_codes = {f["code"] for f in json.loads((tmp / "lim_a.json").read_text(encoding="utf-8"))["findings"]}
    assert "NONEXISTENT_ANCHOR" in lim_codes, f"checked_anchors P-9999 missed: {lim_codes}"
    assert any("UNGROUNDED" in c or "UNIT" in c for c in lim_codes), f"limitation 99.9 kV missed: {lim_codes}"


def test_03_partial_extraction_and_manual_confirmation_consistency(tmp: Path) -> None:
    skel_data = json.loads(build_base_skeleton(tmp).read_text(encoding="utf-8"))
    skel_data["status"] = "partial"
    skel_data["skeleton_warnings"] = [
        {"code": "unparsed_non_text_table", "severity": "medium", "detail": "Vector table not parsed."}
    ]
    skel_p = tmp / "skel_partial.json"
    skel_p.write_text(json.dumps(skel_data), encoding="utf-8")

    pack = make_sample_pack()
    pack_p = tmp / "pack_03.json"
    pack_p.write_text(json.dumps(pack, ensure_ascii=False), encoding="utf-8")
    out_dir = tmp / "out_03"
    r = run_py(
        "apply_notes_pack.py",
        [
            "--skeleton",
            str(skel_p),
            "--pack",
            str(pack_p),
            "--out-notes",
            str(out_dir / "literature_notes.json"),
            "--finalize-dir",
            str(out_dir),
            "--strict",
        ],
    )
    assert r.returncode == 0, f"unexpected exit on partial skeleton: {r.stderr or r.stdout}"
    res = json.loads((out_dir / "result.json").read_text(encoding="utf-8"))
    assert res["status"] == "partial", f"partial skeleton produced result status={res['status']!r}"
    assert res["run_status"]["manual_takeover_needed"] is True


def test_04_dirty_inputs_no_nan_no_bogus_promotion_no_crash(tmp: Path) -> None:
    skel = build_base_skeleton(tmp)

    # 4a: bogus verification_status must NOT silently become machine_verified
    pack_bogus = make_sample_pack()
    pack_bogus["paper_card"]["research_question"]["verification_status"] = "bogus_status"
    pack_bogus_p = tmp / "pack_bogus.json"
    pack_bogus_p.write_text(json.dumps(pack_bogus), encoding="utf-8")
    out_04 = tmp / "out_04"
    r_bogus = run_py(
        "apply_notes_pack.py",
        [
            "--skeleton",
            str(skel),
            "--pack",
            str(pack_bogus_p),
            "--out-notes",
            str(out_04 / "literature_notes.json"),
            "--finalize-dir",
            str(out_04),
            "--strict",
        ],
    )
    assert r_bogus.returncode != 0, "bogus verification_status silently passed strict finalize!"
    if (out_04 / "literature_notes.json").exists():
        compiled = json.loads((out_04 / "literature_notes.json").read_text(encoding="utf-8"))
        assert compiled["paper_card"]["research_question"]["verification_status"] != "machine_verified", (
            "bogus_status was silently promoted to machine_verified!"
        )

    # 4b: NaN in pack must be rejected cleanly (not written as invalid JSON nan)
    nan_p = tmp / "pack_nan.json"
    nan_p.write_text('{"paper_metadata":{"year":NaN},"paper_card":{},"section_summaries":[],"knowledge_units":[]}', encoding="utf-8")
    r_nan = run_py(
        "apply_notes_pack.py",
        ["--skeleton", str(skel), "--pack", str(nan_p), "--out-notes", str(tmp / "nan_out.json")],
    )
    assert r_nan.returncode != 0, "NaN pack should fail cleanly"
    assert not (tmp / "nan_out.json").exists(), "invalid NaN JSON should not be emitted"

    # 4c: scalar row in audit_notes & mixed-type authors in render_notes must NOT raise unhandled traceback
    notes_scalar = json.loads((EXAMPLES_DIR / "literature_notes_pass.json").read_text(encoding="utf-8-sig"))
    notes_scalar["section_summaries"] = ["scalar_entry"]
    notes_scalar["paper_metadata"]["authors"] = ["Author A", 123]
    sc_p = tmp / "notes_scalar.json"
    sc_p.write_text(json.dumps(notes_scalar), encoding="utf-8")
    r_sc = run_py(
        "audit_notes.py",
        ["--skeleton", str(skel), "--notes", str(sc_p), "--out-json", str(tmp / "sc_a.json"), "--out-md", str(tmp / "sc_a.md")],
    )
    assert "Traceback" not in (r_sc.stderr or ""), f"audit_notes crashed with Traceback on scalar row: {r_sc.stderr}"
    r_ren = run_py(
        "render_notes.py",
        ["--notes", str(sc_p), "--skeleton", str(skel), "--out-md", str(tmp / "sc.md"), "--out-jsonl", str(tmp / "sc.jsonl")],
    )
    assert r_ren.returncode == 0 and "Traceback" not in (r_ren.stderr or ""), f"render_notes crashed on mixed authors: {r_ren.stderr}"

    # 4d: malformed case.json in build_result_json must return clean error (no Traceback)
    bad_case = tmp / "bad_case.json"
    bad_case.write_text("{broken", encoding="utf-8")
    r_bc = run_py(
        "build_result_json.py",
        [
            "--case-json",
            str(bad_case),
            "--skeleton",
            str(skel),
            "--notes",
            str(EXAMPLES_DIR / "literature_notes_pass.json"),
            "--audit",
            str(tmp / "sc_a.json") if (tmp / "sc_a.json").exists() else str(EXAMPLES_DIR / "literature_notes_pass.json"),
            "--out",
            str(tmp / "bad_res.json"),
        ],
    )
    assert r_bc.returncode != 0 and "Traceback" not in (r_bc.stderr or ""), f"build_result_json threw raw traceback: {r_bc.stderr}"


def test_05_parsers_latex_jats_unicode_empty_and_cyrillic_norm(tmp: Path) -> None:
    # 5a: Same-line \begin{abstract}...\end{abstract} must NOT swallow subsequent sections
    tex_p = tmp / "paper.tex"
    tex_p.write_text(
        "\\title{TeX Regression}\n\\begin{document}\n\\begin{abstract}Short abstract.\\end{abstract}\n"
        "\\section{Introduction}\nBody text measures 42 kPa.\n\\end{document}\n",
        encoding="utf-8",
    )
    r_tex = run_py("parse_paper_structure.py", ["--input", str(tex_p), "--out", str(tmp / "tex_s.json")])
    assert r_tex.returncode == 0
    tex_s = json.loads((tmp / "tex_s.json").read_text(encoding="utf-8"))
    titles = [s["title"] for s in tex_s["sections"]]
    assert any("Introduction" in t for t in titles), f"LaTeX section swallowed by same-line abstract: {titles}"
    assert any("42 kPa" in p["text"] for p in tex_s["paragraphs"]), "LaTeX body paragraph lost"

    # 5b: JATS top-level <p> after </sec> must NOT attach to SEC-001
    jats_p = tmp / "paper.xml.txt"
    jats_p.write_text(
        "<article><front><article-meta><title-group><article-title>JATS</article-title></title-group></article-meta></front>"
        "<body><sec id='s1'><title>1. Intro</title><p id='p1'>Inside sec 1.</p></sec>"
        "<p id='p2'>Outside sec 1 trailing body paragraph.</p></body></article>",
        encoding="utf-8",
    )
    r_jats = run_py("parse_paper_structure.py", ["--input", str(jats_p), "--out", str(tmp / "jats_s.json")])
    assert r_jats.returncode == 0
    jats_s = json.loads((tmp / "jats_s.json").read_text(encoding="utf-8"))
    sec1_pids = jats_s["sections"][0]["paragraph_ids"]
    assert sec1_pids == ["P-0001"], f"JATS trailing top-level <p> misattributed into SEC-001: {jats_s['sections']}"

    # 5c: Cyrillic/Greek-only knowledge_unit canonical_term must NOT collapse to empty norm_key collision
    skel = build_base_skeleton(tmp)
    notes_cyr = json.loads((EXAMPLES_DIR / "literature_notes_pass.json").read_text(encoding="utf-8-sig"))
    notes_cyr["knowledge_units"] = [
        {
            "unit_id": "KU-0001",
            "unit_type": "finding",
            "canonical_term": "Сила сцепления",
            "aliases": [],
            "definition_or_claim": "Reaches 15.8 kPa on dry glass.",
            "conditions": "3.2 kV DC",
            "anchors": ["P-0003"],
        },
        {
            "unit_id": "KU-0002",
            "unit_type": "finding",
            "canonical_term": "Время отпускания",
            "aliases": [],
            "definition_or_claim": "Cuts release time to 0.18 s.",
            "conditions": "5 Hz bipolar",
            "anchors": ["P-0003"],
        },
    ]
    cyr_p = tmp / "notes_cyr.json"
    cyr_p.write_text(json.dumps(notes_cyr, ensure_ascii=False), encoding="utf-8")
    run_py(
        "audit_notes.py",
        ["--skeleton", str(skel), "--notes", str(cyr_p), "--out-json", str(tmp / "cyr_a.json"), "--out-md", str(tmp / "cyr_a.md")],
    )
    cyr_codes = [f["code"] for f in json.loads((tmp / "cyr_a.json").read_text(encoding="utf-8"))["findings"]]
    assert "POTENTIAL_INTRA_PAPER_NUMERIC_CONFLICT" not in cyr_codes, f"distinct Cyrillic terms collapsed into same empty key: {cyr_codes}"

    # 5d: Empty input must emit explicit high warning instead of warning_count=0
    empty_p = tmp / "empty.md"
    empty_p.write_text("", encoding="utf-8")
    r_emp = run_py("parse_paper_structure.py", ["--input", str(empty_p), "--out", str(tmp / "emp_s.json")])
    assert r_emp.returncode == 1
    emp_s = json.loads((tmp / "emp_s.json").read_text(encoding="utf-8"))
    assert emp_s.get("skeleton_warnings"), f"empty input produced empty skeleton_warnings: {emp_s}"


def test_06_needs_manual_check_does_not_deadlock_strict_and_direct_fail_path(tmp: Path) -> None:
    skel = build_base_skeleton(tmp)
    pack = make_sample_pack()
    # Suppose figure curve reading gives 12.3 kPa not in text layer, marked needs_manual_check
    pack["paper_card"]["key_quantitative_findings"].append(
        {
            "statement": "Curve peak near 12.3 kPa visually estimated from Figure 1.",
            "preconditions": "3.2 kV DC, 40% RH",
            "counterexample_or_limit": "Visual plot estimate only; not tabulated in text.",
            "verification_status": "needs_manual_check",
            "anchors": ["P-0003"],
        }
    )
    pack_p = tmp / "pack_06.json"
    pack_p.write_text(json.dumps(pack, ensure_ascii=False), encoding="utf-8")
    out_dir = tmp / "out_06"
    r = run_py(
        "apply_notes_pack.py",
        [
            "--skeleton",
            str(skel),
            "--pack",
            str(pack_p),
            "--out-notes",
            str(out_dir / "literature_notes.json"),
            "--finalize-dir",
            str(out_dir),
            "--strict",
        ],
    )
    assert r.returncode == 0, f"needs_manual_check deadlocked --strict! stdout={r.stdout}"
    res = json.loads((out_dir / "result.json").read_text(encoding="utf-8"))
    assert res["run_status"]["manual_takeover_needed"] is True
    assert res["uncertainty"]["manual_confirmation_needed"], "manual_confirmation_needed omitted needs_manual_check item"

    # Direct failure-result builder without requiring --notes/--audit
    empty_p = tmp / "empty_fail.md"
    empty_p.write_text("", encoding="utf-8")
    fail_skel = tmp / "fail_skel.json"
    run_py("parse_paper_structure.py", ["--input", str(empty_p), "--out", str(fail_skel)])
    case_p = tmp / "case_fail.json"
    case_p.write_text(json.dumps({"case_id": "fail-case-01", "output_contract": {"case_id": None, "status": None}}), encoding="utf-8")
    fail_res_p = tmp / "fail_result.json"
    r_fail = run_py(
        "build_result_json.py",
        ["--case-json", str(case_p), "--skeleton", str(fail_skel), "--out", str(fail_res_p)],
    )
    assert r_fail.returncode == 0, f"direct failure result builder failed: {r_fail.stderr}"
    fail_res = json.loads(fail_res_p.read_text(encoding="utf-8"))
    assert fail_res["status"] == "failed" and fail_res["case_id"] == "fail-case-01"


def test_07_harbor_packaging_and_examples_smoke(tmp: Path) -> None:
    files = [p for p in SKILL_DIR.rglob("*") if p.is_file()]
    dirs = [p for p in SKILL_DIR.rglob("*") if p.is_dir()]
    assert len(files) <= 50, f"Too many files: {len(files)}"
    assert all(p.name != "__pycache__" for p in dirs), "Found __pycache__ inside submission!"
    assert not any(p.is_symlink() for p in SKILL_DIR.rglob("*")), "Found symlink!"
    allowed_ext = {".md", ".txt", ".py", ".json", ".tex", ".bib", ".csv", ".yaml"}
    bad_ext = [p.name for p in files if p.suffix.lower() not in allowed_ext]
    assert not bad_ext, f"Disallowed extensions: {bad_ext}"
    total_bytes = sum(p.stat().st_size for p in files)
    max_bytes = max(p.stat().st_size for p in files)
    assert max_bytes <= 500 * 1024 and total_bytes <= 2 * 1024 * 1024
    crlf_files = [str(p.relative_to(SKILL_DIR)) for p in files if b"\r\n" in p.read_bytes()]
    assert not crlf_files, f"CRLF files found: {crlf_files}"

    # Verify documented minimal example closed loop & trap fixture
    skel = build_base_skeleton(tmp)
    ex_out = tmp / "ex_out"
    r_pack = run_py(
        "apply_notes_pack.py",
        [
            "--skeleton",
            str(skel),
            "--pack",
            str(EXAMPLES_DIR / "notes_pack_pass.json"),
            "--out-notes",
            str(ex_out / "literature_notes.json"),
            "--finalize-dir",
            str(ex_out),
            "--case-json",
            str(EXAMPLES_DIR / "sample_case.json"),
            "--strict",
        ],
    )
    assert r_pack.returncode == 0, f"example pack finalize failed: {r_pack.stderr or r_pack.stdout}"
    ex_res = json.loads((ex_out / "result.json").read_text(encoding="utf-8"))
    assert ex_res["status"] == "completed" and ex_res["case_id"] == "example-notes-01"
    csv_raw = (ex_out / "comparable_card.csv").read_bytes()
    assert b"\r\r\n" not in csv_raw and b"\r\n" not in csv_raw

    r_pass = run_py(
        "audit_notes.py",
        [
            "--skeleton",
            str(skel),
            "--notes",
            str(EXAMPLES_DIR / "literature_notes_pass.json"),
            "--out-json",
            str(tmp / "pass_a.json"),
            "--out-md",
            str(tmp / "pass_a.md"),
            "--strict",
        ],
    )
    assert r_pass.returncode == 0, f"literature_notes_pass.json failed strict audit: {r_pass.stdout}"

    r_trap = run_py(
        "audit_notes.py",
        [
            "--skeleton",
            str(skel),
            "--notes",
            str(EXAMPLES_DIR / "literature_notes_trap.json"),
            "--out-json",
            str(tmp / "trap_a.json"),
            "--out-md",
            str(tmp / "trap_a.md"),
            "--strict",
        ],
    )
    assert r_trap.returncode == 1
    trap_codes = {f["code"] for f in json.loads((tmp / "trap_a.json").read_text(encoding="utf-8"))["findings"]}
    expected_traps = {
        "SECTION_ORDER_VIOLATION",
        "MISSING_CORE_SECTIONS",
        "NONEXISTENT_ANCHOR",
        "UNGROUNDED_NUMERIC_CLAIM",
        "UNGROUNDED_UNIT_MISMATCH",
    }
    assert expected_traps.issubset(trap_codes), f"trap missed codes: expected {expected_traps}, got {trap_codes}"


def test_08_task_answers_multi_paper_and_vacuous_core(tmp: Path) -> None:
    # 8a: task_answers in pack must fulfill contract `answers` and be audited for anchors/units
    skel1 = build_base_skeleton(tmp)
    p2 = tmp / "paper2.md"
    p2.write_text("# Paper Two\n\n## 1. Findings\n\nPeak force reached 37 N under 1000 V bias.\n", encoding="utf-8")
    skel2 = tmp / "skel2.json"
    r_p2 = run_py("parse_paper_structure.py", ["--input", str(p2), "--out", str(skel2)])
    assert r_p2.returncode == 0

    def _qual_doc1(obj: object) -> object:
        if isinstance(obj, dict):
            out = {}
            for k, v in obj.items():
                if k in {"anchors", "precondition_anchors", "limit_anchors", "checked_anchors"} and isinstance(v, list):
                    out[k] = [f"DOC1:{x}" if isinstance(x, str) and not x.startswith("DOC") else x for x in v]
                else:
                    out[k] = _qual_doc1(v)
            return out
        if isinstance(obj, list):
            return [_qual_doc1(x) for x in obj]
        return obj

    base_q = _qual_doc1(make_sample_pack())
    assert isinstance(base_q, dict)
    pack = {
        **base_q,
        "section_summaries": [
            {"section_id": "DOC1:SEC-001", "role": "Mot", "summary": "Intro", "next": "S2", "anchors": ["DOC1:SEC-001", "DOC1:P-0001"]},
            {"section_id": "DOC1:SEC-002", "role": "Mat", "summary": "Materials", "next": "S3", "anchors": ["DOC1:SEC-002", "DOC1:P-0002"]},
            {"section_id": "DOC1:SEC-003", "role": "Res", "summary": "Results", "next": "S4", "anchors": ["DOC1:SEC-003", "DOC1:P-0003"]},
            {"section_id": "DOC1:SEC-004", "role": "Lim", "summary": "Limits", "next": "", "anchors": ["DOC1:SEC-004", "DOC1:P-0004"]},
            {"section_id": "DOC2:SEC-001", "role": "Res2", "summary": "Peak force 37 N at 1000 V.", "next": "", "anchors": ["DOC2:SEC-001", "DOC2:P-0001"]},
        ],
        "task_answers": [
            {
                "question": "What voltage was used?",
                "answer": "3.2 kV DC on glass/acrylic in sample_paper.md and 1000 V in paper2.md.",
                "verification_status": "machine_verified",
                "anchors": ["DOC1:P-0003", "DOC2:P-0001"],
            }
        ],
        "contract_overrides": {"custom_int_metric": 2},
    }
    pack_p = tmp / "pack_multi.json"
    pack_p.write_text(json.dumps(pack, ensure_ascii=False), encoding="utf-8")
    case_p = tmp / "case_multi.json"
    case_p.write_text(
        json.dumps(
            {
                "case_id": "multi-qa-01",
                "output_contract": {
                    "case_id": None,
                    "status": None,
                    "answers": [{"q": "What voltage?"}],
                    "custom_int_metric": {"type": "integer"},
                },
            }
        ),
        encoding="utf-8",
    )
    out_dir = tmp / "out_multi"
    r_m = run_py(
        "apply_notes_pack.py",
        [
            "--skeleton",
            str(skel1),
            str(skel2),
            "--pack",
            str(pack_p),
            "--out-notes",
            str(out_dir / "literature_notes.json"),
            "--finalize-dir",
            str(out_dir),
            "--case-json",
            str(case_p),
            "--strict",
        ],
    )
    assert r_m.returncode == 0, f"multi-paper + task_answers failed: rc={r_m.returncode} stderr={r_m.stderr} stdout={r_m.stdout}"
    res_m = json.loads((out_dir / "result.json").read_text(encoding="utf-8"))
    assert res_m["status"] == "completed"
    assert len(res_m["sources"]) == 2
    assert isinstance(res_m["answers"], list) and len(res_m["answers"]) == 1
    assert res_m["custom_int_metric"] == 2

    # 8b: Paper with paragraphs only in non-core Appendix must NOT yield vacuous 100% core_section_coverage_rate
    app_p = tmp / "appendix_only.md"
    app_p.write_text("# Appendix Paper\n\n## Appendix\n\nOnly appendix text 12 kPa.\n", encoding="utf-8")
    app_skel = tmp / "app_skel.json"
    run_py("parse_paper_structure.py", ["--input", str(app_p), "--out", str(app_skel)])
    notes_app = json.loads((EXAMPLES_DIR / "literature_notes_pass.json").read_text(encoding="utf-8-sig"))
    notes_app["section_summaries"] = [
        {"section_id": "SEC-001", "section_title": "Appendix", "argument_role": "App", "summary": "Only appendix.", "transition_to_next": "", "anchors": ["SEC-001", "P-0001"]}
    ]
    app_notes_p = tmp / "app_notes.json"
    app_notes_p.write_text(json.dumps(notes_app), encoding="utf-8")
    run_py(
        "audit_notes.py",
        ["--skeleton", str(app_skel), "--notes", str(app_notes_p), "--out-json", str(tmp / "app_a.json"), "--out-md", str(tmp / "app_a.md")],
    )
    app_a = json.loads((tmp / "app_a.json").read_text(encoding="utf-8"))
    assert app_a["metrics"]["core_section_coverage_rate"] == 0.0, (
        f"zero core sections with paragraphs gave vacuous coverage={app_a['metrics']['core_section_coverage_rate']}"
    )


def test_09_pdf_fallback_and_comparator_conflict(tmp: Path) -> None:
    skel = build_base_skeleton(tmp)
    # 9a: Comparator inversion ("below 3.8 kV" vs source "above 3.8 kV") must fail strict audit
    notes_cmp = json.loads((EXAMPLES_DIR / "literature_notes_pass.json").read_text(encoding="utf-8-sig"))
    notes_cmp["paper_card"]["concrete_limitations"][0]["limitation"] = (
        "Above 80% RH with dust contamination, surface breakdown occurs below 3.8 kV."
    )
    cmp_p = tmp / "notes_cmp.json"
    cmp_p.write_text(json.dumps(notes_cmp, ensure_ascii=False), encoding="utf-8")
    r_cmp = run_py(
        "audit_notes.py",
        ["--skeleton", str(skel), "--notes", str(cmp_p), "--out-json", str(tmp / "cmp_a.json"), "--out-md", str(tmp / "cmp_a.md"), "--strict"],
    )
    assert r_cmp.returncode == 1, f"comparator inversion (below vs above 3.8 kV) falsely passed: {r_cmp.stdout}"

    # 9b: pdftotext fallback with empty scanned page + caption-only table must emit warnings and non-completed status
    sys.path.insert(0, str(SCRIPTS_DIR))
    try:
        import parse_paper_structure as pps  # type: ignore

        fb = pps._parse_plain_text_pages_fallback(
            "fallback_test",
            ["\n", "1. Introduction\n\nSome text 5 kV.\n\nTable 1. Unparsed table\n\nMore prose."],
            "poppler_pdftotext_cli",
        )
        assert fb["status"] == "partial", f"pdftotext scanned+unparsed-table fallback gave status={fb['status']!r}"
        codes = {w["code"] for w in fb.get("warnings") or []}
        assert "scanned_or_no_text_layer" in codes, f"missing scanned page warning in pdftotext fallback: {codes}"
    finally:
        if str(SCRIPTS_DIR) in sys.path:
            sys.path.remove(str(SCRIPTS_DIR))


def main() -> int:
    tests: list[tuple[str, Callable[[Path], None]]] = [
        ("01_contract_unfulfilled_and_falsy_case_id", test_01_contract_unfulfilled_and_falsy_case_id),
        ("02_unit_mismatch_and_precondition_and_card_numbers", test_02_unit_mismatch_and_precondition_and_card_numbers),
        ("03_partial_extraction_and_manual_confirmation_consistency", test_03_partial_extraction_and_manual_confirmation_consistency),
        ("04_dirty_inputs_no_nan_no_bogus_promotion_no_crash", test_04_dirty_inputs_no_nan_no_bogus_promotion_no_crash),
        ("05_parsers_latex_jats_unicode_empty_and_cyrillic_norm", test_05_parsers_latex_jats_unicode_empty_and_cyrillic_norm),
        ("06_needs_manual_check_no_deadlock_and_direct_fail_path", test_06_needs_manual_check_does_not_deadlock_strict_and_direct_fail_path),
        ("07_harbor_packaging_and_examples_smoke", test_07_harbor_packaging_and_examples_smoke),
        ("08_task_answers_multi_paper_and_vacuous_core", test_08_task_answers_multi_paper_and_vacuous_core),
        ("09_pdf_fallback_and_comparator_conflict", test_09_pdf_fallback_and_comparator_conflict),
    ]
    failed = 0
    with tempfile.TemporaryDirectory(prefix="notes_selftest_") as td:
        root = Path(td)
        for name, fn in tests:
            sub = root / name
            sub.mkdir(parents=True, exist_ok=True)
            try:
                fn(sub)
                print(f"[PASS] {name}")
            except Exception as exc:
                failed += 1
                print(f"[FAIL] {name}: {exc}")
    print(f"Summary: {len(tests) - failed}/{len(tests)} passed, {failed} failed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
