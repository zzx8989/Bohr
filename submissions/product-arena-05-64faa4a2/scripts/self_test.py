#!/usr/bin/env python3
"""Offline zero-dependency adversarial self-test for method-and-experiments-writer."""

from __future__ import annotations

import json
import re
import subprocess
import sys
import tempfile
from pathlib import Path

SKILL_DIR = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = SKILL_DIR / "scripts"
EXAMPLE_DIR = SKILL_DIR / "examples" / "electrostatic_footpad_srtp"


def run_py(script: str, args: list[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-B", str(SCRIPTS_DIR / script), *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )


def test_empty_dir() -> None:
    with tempfile.TemporaryDirectory() as td:
        tdp = Path(td)
        empty = tdp / "empty"
        empty.mkdir()
        r = run_py("extract_evidence.py", ["--input-dir", str(empty), "--out", str(tdp / "ev.json")])
        assert r.returncode == 0, r.stderr
        ev = json.loads((tdp / "ev.json").read_text(encoding="utf-8"))
        assert ev["evidence_items"] == []
        assert len(ev["gaps"]) >= 6


def test_case_json_isolation_and_dirty_inputs() -> None:
    with tempfile.TemporaryDirectory() as td:
        tdp = Path(td)
        dirty = tdp / "dirty"
        dirty.mkdir()
        (dirty / "bad.json").write_bytes(b"\xef\xbb\xbf{broken json\r\n")
        (dirty / "bad.yaml").write_text("a: [1, 2\r\n", encoding="utf-8")
        (dirty / "bad.py").write_text("def foo(:\r\n  pass\r\n", encoding="utf-8")
        (dirty / "empty.csv").write_text("", encoding="utf-8")
        (dirty / "README.md").write_text("Reproduce: python train.py --seed 42\r\n", encoding="utf-8")
        (dirty / "notes.md").write_text("Voltage is 3.0 kV and thickness is 50 µm.\r\n", encoding="utf-8")
        (dirty / "case.json").write_text(
            json.dumps(
                {
                    "case_id": "case-adv-01",
                    "budget": 64,
                    "output_contract": {
                        "required": ["manuscript", "word_count", "passed", "extra_req"],
                        "properties": {
                            "manuscript": {"type": "string"},
                            "word_count": {"type": "integer"},
                            "passed": {"type": "boolean"},
                            "extra_req": {"type": "number"},
                        },
                    },
                }
            ),
            encoding="utf-8",
        )

        r = run_py("extract_evidence.py", ["--input-dir", str(dirty), "--out", str(tdp / "ev.json")])
        assert r.returncode == 0, r.stderr
        ev = json.loads((tdp / "ev.json").read_text(encoding="utf-8"))

        # Harbor envelope must not pollute evidence_items or trigger false conflicts
        assert not any(x["source_file"] == "case.json" for x in ev["evidence_items"])
        assert ev["conflicts"] == []

        # Corrupted files must be explicitly recorded in parse_errors and gaps
        err_files = {e["file"] for e in ev["parse_errors"]}
        assert {"bad.json", "bad.yaml", "bad.py", "empty.csv"}.issubset(err_files), err_files
        assert any(g["category"] == "parse_error" for g in ev["gaps"])

        # README.md must be scanned and its command extracted
        assert any(f["file"] == "README.md" for f in ev["scanned_files"])
        assert any(x["key"] == "command" and x["source_file"] == "README.md" for x in ev["evidence_items"])

        # Spoof draft must fail alignment (unit mismatch + 1-line six-element spoof + fake source)
        spoof = tdp / "spoof.md"
        spoof.write_text(
            "method experimental setup parameter dataset baseline limitation\n"
            "We applied 64 MPa.\n"
            "| Parameter | Value | Unit | Source |\n|---|---|---|---|\n"
            "| p | 64 | MPa | fake_nonexistent.py:999 |\n",
            encoding="utf-8",
        )
        r_aud = run_py(
            "verify_alignment.py",
            [
                "--draft", str(spoof),
                "--evidence", str(tdp / "ev.json"),
                "--out-json", str(tdp / "aud.json"),
                "--out-md", str(tdp / "aud.md"),
            ],
        )
        assert r_aud.returncode == 0, r_aud.stderr
        aud = json.loads((tdp / "aud.json").read_text(encoding="utf-8"))
        assert aud["status"] == "needs_revision"
        assert not all(aud["six_elements_coverage"].values())
        assert len(aud["ungrounded_unit_claims"]) == 1
        assert any(i["type"] == "unverified_provenance_ref" for i in aud["table_issues"])
        assert len(aud["parse_errors"]) >= 4

        # build_result_json: reserved key override must fail with exit 2
        ovr_bad = tdp / "ovr_bad.json"
        ovr_bad.write_text(json.dumps({"case_id": "HIJACKED"}), encoding="utf-8")
        r_bad = run_py(
            "build_result_json.py",
            [
                "--case-json", str(dirty / "case.json"),
                "--evidence", str(tdp / "ev.json"),
                "--audit", str(tdp / "aud.json"),
                "--draft", str(spoof),
                "--overrides-json", str(ovr_bad),
                "--out", str(tdp / "res_bad.json"),
            ],
        )
        assert r_bad.returncode == 2

        # build_result_json: missing required evidence must fail with exit 2
        r_miss = run_py(
            "build_result_json.py",
            [
                "--evidence", str(tdp / "does_not_exist.json"),
                "--audit", str(tdp / "aud.json"),
                "--draft", str(spoof),
                "--out", str(tdp / "res_miss.json"),
            ],
        )
        assert r_miss.returncode == 2

        # build_result_json: --status completed cannot bypass partial downgrade; schema types valid
        r_ok = run_py(
            "build_result_json.py",
            [
                "--case-json", str(dirty / "case.json"),
                "--evidence", str(tdp / "ev.json"),
                "--audit", str(tdp / "aud.json"),
                "--draft", str(spoof),
                "--audit-md", str(tdp / "aud.md"),
                "--status", "completed",
                "--out", str(tdp / "res.json"),
            ],
        )
        assert r_ok.returncode == 0, r_ok.stderr
        res = json.loads((tdp / "res.json").read_text(encoding="utf-8"))
        assert res["case_id"] == "case-adv-01"
        assert res["status"] == "partial"
        assert isinstance(res["word_count"], int) and res["word_count"] > 0
        assert isinstance(res["passed"], bool) and res["passed"] is False
        assert isinstance(res["extra_req"], float)
        assert res["manuscript"] == spoof.read_text(encoding="utf-8")
        # Pure-draft fallback ensures fact_source_mapping is non-empty
        assert len(res["fact_source_mapping"]) > 0
        assert "extra_req" in res["version_and_boundaries"]["unmapped_contract_fields"]


def test_example_end_to_end_and_word_boundary() -> None:
    with tempfile.TemporaryDirectory() as td:
        tdp = Path(td)
        r1 = run_py(
            "extract_evidence.py",
            ["--input-dir", str(EXAMPLE_DIR / "inputs"), "--out", str(tdp / "ev.json")],
        )
        assert r1.returncode == 0, r1.stderr
        ev = json.loads((tdp / "ev.json").read_text(encoding="utf-8"))
        assert len(ev["conflicts"]) == 1
        # interdigitated_comb must NOT falsely match "git" and hide missing reproducibility gap
        assert any(g["category"] == "reproducibility_and_limitations" for g in ev["gaps"])
        assert any(g["category"] == "draft_marker" for g in ev["gaps"])

        r2 = run_py(
            "verify_alignment.py",
            [
                "--draft", str(EXAMPLE_DIR / "sample_output_example.md"),
                "--evidence", str(tdp / "ev.json"),
                "--out-json", str(tdp / "aud.json"),
                "--out-md", str(tdp / "aud.md"),
            ],
        )
        assert r2.returncode == 0, r2.stderr
        aud = json.loads((tdp / "aud.json").read_text(encoding="utf-8"))
        assert aud["status"] == "pass", aud
        assert all(aud["six_elements_coverage"].values())
        assert aud["ungrounded_unit_claims"] == []
        assert aud["table_issues"] == []

        r3 = run_py(
            "build_result_json.py",
            [
                "--evidence", str(tdp / "ev.json"),
                "--audit", str(tdp / "aud.json"),
                "--draft", str(EXAMPLE_DIR / "sample_output_example.md"),
                "--audit-md", str(tdp / "aud.md"),
                "--out", str(tdp / "res.json"),
            ],
        )
        assert r3.returncode == 0, r3.stderr
        res = json.loads((tdp / "res.json").read_text(encoding="utf-8"))
        assert res["status"] == "partial"
        assert res["artifacts"]["audit_report_md"] is not None


def test_doc_links_and_harbor_hygiene() -> None:
    # Verify all relative markdown links in SUBMISSION.md exist
    sub_text = (SKILL_DIR / "SUBMISSION.md").read_text(encoding="utf-8")
    for m in re.finditer(r"\]\(([^)]+)\)", sub_text):
        target = m.group(1)
        if target.startswith(("http://", "https://", "#")):
            continue
        assert (SKILL_DIR / target).exists(), f"Broken link in SUBMISSION.md: {target}"

    # Verify SKILL.md audit_report.md path consistency
    skill_text = (SKILL_DIR / "SKILL.md").read_text(encoding="utf-8")
    assert "/app/work/audit_report.md" not in skill_text

    # Verify Harbor limits
    files = [p for p in SKILL_DIR.rglob("*") if p.is_file()]
    assert len(files) <= 50
    total_bytes = sum(p.stat().st_size for p in files)
    assert total_bytes <= 2 * 1024 * 1024
    for p in files:
        assert not p.is_symlink()
        assert p.stat().st_size <= 500 * 1024
        assert "__pycache__" not in p.parts
        assert p.suffix.lower() in {".md", ".txt", ".py", ".json", ".tex", ".bib", ".csv", ".yaml"}


def main() -> int:
    tests = [
        test_empty_dir,
        test_case_json_isolation_and_dirty_inputs,
        test_example_end_to_end_and_word_boundary,
        test_doc_links_and_harbor_hygiene,
    ]
    for fn in tests:
        fn()
        print(f"PASS: {fn.__name__}")
    print(f"ALL {len(tests)}/{len(tests)} SELF-TESTS PASSED")
    return 0


if __name__ == "__main__":
    sys.exit(main())
