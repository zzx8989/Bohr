#!/usr/bin/env python3
"""Self-contained reproducible regression suite for latex-writing-and-compilation.

Runs entirely inside a temporary directory (no workspace mutations, no network,
no TeX installation required) to verify contract mapping, encoding guards,
malformed JSON handling, PDF corruption guards, numeric fidelity, and autofix safety.
"""

from __future__ import annotations

import sys

sys.dont_write_bytecode = True

import json
import shutil
import subprocess
import tempfile
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
SKILL_DIR = SCRIPT_DIR.parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

import build_result_json as brj  # noqa: E402
import compile_and_verify as cv  # noqa: E402


def _run_py(script_name: str, args: list[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-B", str(SCRIPT_DIR / script_name), *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )


def run_all_tests() -> list[str]:
    passed: list[str] = []

    # 1. In-memory syntax compilation of all scripts (no __pycache__ created)
    for py_file in sorted(SCRIPT_DIR.glob("*.py")):
        compile(py_file.read_text(encoding="utf-8"), str(py_file), "exec")
    passed.append("syntax_compile_all_scripts")

    with tempfile.TemporaryDirectory(prefix="latex_skill_selftest_") as tmp:
        root = Path(tmp)

        # 2. Example fixed_project passes --strict cleanly
        ex_fixed = SKILL_DIR / "examples" / "minimal_latex_project_example" / "fixed_project"
        ex_broken = SKILL_DIR / "examples" / "minimal_latex_project_example" / "broken_project"
        out2 = root / "t2"
        p_fix = _run_py(
            "compile_and_verify.py",
            [
                "--project-dir", str(ex_fixed),
                "--orig-dir", str(ex_broken),
                "--out-diff", str(out2 / "changes.diff"),
                "--out-manifest", str(out2 / "manifest.json"),
                "--out-report", str(out2 / "build_report.md"),
                "--finalize-result", str(out2 / "result.json"),
                "--strict",
            ],
        )
        assert p_fix.returncode == 0, f"fixed_project failed: {p_fix.stdout}\n{p_fix.stderr}"
        res2 = json.loads((out2 / "result.json").read_text(encoding="utf-8"))
        assert res2["version_and_boundaries"]["case_id_source"] == "fallback_missing_case_json"
        passed.append("example_fixed_project_strict_pass")

        # 3. Heterogeneous Chinese/English output_contract + unmapped required field blocks completed/strict_pass
        t3 = root / "t3"
        shutil.copytree(ex_fixed, t3 / "proj")
        (t3 / "case.json").write_text(
            json.dumps(
                {
                    "case_id": "SELFTEST-01",
                    "output_contract": {
                        "type": "object",
                        "required": ["目标产物", "事实与来源映射", "版本与边界", "custom_required_field"],
                        "properties": {
                            "目标产物": {"type": "object"},
                            "事实与来源映射": {"type": "object"},
                            "版本与边界": {"type": "object"},
                            "custom_required_field": {"type": "string"},
                        },
                    },
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        p_c = _run_py(
            "compile_and_verify.py",
            [
                "--project-dir", str(t3 / "proj"),
                "--out-manifest", str(t3 / "m.json"),
                "--out-report", str(t3 / "r.md"),
                "--finalize-result", str(t3 / "result.json"),
                "--case-json", str(t3 / "case.json"),
                "--strict",
            ],
        )
        assert p_c.returncode == 2 and "UNMAPPED_OUTPUT_CONTRACT_FIELDS" in p_c.stdout
        res3 = json.loads((t3 / "result.json").read_text(encoding="utf-8"))
        assert "main_tex_path" in res3["目标产物"]
        assert "custom_required_field" in res3["contract_coverage"]["unmapped_required_fields"]
        # Direct assemble_result_json check: completed status MUST downgrade to partial when required field unmapped
        man_completed = json.loads((t3 / "m.json").read_text(encoding="utf-8"))
        man_completed["status"] = "completed"
        (t3 / "m_comp.json").write_text(json.dumps(man_completed), encoding="utf-8")
        info_down = brj.assemble_result_json(
            case_json_path=str(t3 / "case.json"),
            manifest_path=str(t3 / "m_comp.json"),
            main_tex_path=str(t3 / "proj" / "fixed_main.tex"),
            out_path=str(t3 / "res_down.json"),
        )
        assert info_down["honest_status"] == "partial", f"Expected downgrade to partial, got {info_down}"
        passed.append("contract_semantic_mapping_and_unmapped_downgrade")

        # 4. Empty directory -> main_tex is None, fidelity checked is False, rate is None
        t4 = root / "t4"
        (t4 / "empty").mkdir(parents=True)
        p_e = _run_py(
            "compile_and_verify.py",
            [
                "--project-dir", str(t4 / "empty"),
                "--out-manifest", str(t4 / "m.json"),
                "--out-report", str(t4 / "r.md"),
                "--finalize-result", str(t4 / "result.json"),
                "--strict",
            ],
        )
        st_e = json.loads(p_e.stdout)
        assert p_e.returncode == 2 and st_e["main_tex"] is None and st_e["fidelity_summary"]["checked"] is False
        assert st_e["fidelity_summary"]["numeric_preservation_rate"] is None
        passed.append("empty_dir_honest_failure")

        # 5. Non-UTF-8 (GBK) source preserved byte-for-byte and blocked with NON_UTF8_ENCODING
        t5 = root / "t5"
        (t5 / "in").mkdir(parents=True)
        gbk_bytes = "\\documentclass{ctexart}\n\\begin{document}\n参数 rig_config 电压 3.0 kV。\n\\end{document}\n".encode("gbk")
        (t5 / "in" / "main.tex").write_bytes(gbk_bytes)
        _run_py("autofix_latex_project.py", ["--project-dir", str(t5 / "in"), "--out-dir", str(t5 / "out")])
        assert (t5 / "out" / "main.tex").read_bytes() == gbk_bytes
        p_gbk = _run_py(
            "compile_and_verify.py",
            [
                "--project-dir", str(t5 / "out"),
                "--out-manifest", str(t5 / "m.json"),
                "--out-report", str(t5 / "r.md"),
                "--strict",
            ],
        )
        assert p_gbk.returncode == 2 and "NON_UTF8_ENCODING" in p_gbk.stdout
        passed.append("gbk_non_utf8_guard")

        # 6. Malformed --decisions-json triggers hard blocking error
        t6 = root / "t6"
        t6.mkdir()
        (t6 / "bad.json").write_text('{"manual_confirmations": [}', encoding="utf-8")
        p_bad = _run_py(
            "compile_and_verify.py",
            [
                "--project-dir", str(ex_fixed),
                "--decisions-json", str(t6 / "bad.json"),
                "--out-manifest", str(t6 / "m.json"),
                "--out-report", str(t6 / "r.md"),
                "--strict",
            ],
        )
        assert p_bad.returncode == 2 and "INVALID_DECISIONS_JSON" in p_bad.stdout
        passed.append("malformed_decisions_json_guard")

        # 7. Corrupt PDF inspection returns text_extracted=False & records parse_errors
        bad_pdf = root / "corrupt.pdf"
        bad_pdf.write_bytes(b"%PDF-1.4\ncorrupt ?? [?]\n%%EOF\n")
        pdf_res = cv.inspect_pdf_pages_and_markers(bad_pdf, cv.collect_tex_environment())
        assert pdf_res["exists"] is True and pdf_res["text_extracted"] is False and pdf_res["page_count"] is None
        passed.append("corrupt_pdf_unverified_guard")

        # 8. Percent & decimal fidelity + \lstinline{} protection + asset preservation (.csv / referenced .txt / .bbl)
        assert [(m.group(1), m.group(2)) for m in cv.NUM_UNIT_RE.finditer("40% RH and 40\\% RH and 12.5\\%.")] == [
            ("40", "%"), ("40", "%"), ("12.5", "%"),
        ]
        assert cv.STANDALONE_DEC_RE.findall("0.873 & 0.912") == ["0.873", "0.912"]
        t8 = root / "t8"
        (t8 / "in").mkdir(parents=True)
        (t8 / "in" / "main.tex").write_text(
            "\\documentclass{article}\n\\usepackage{listings}\n\\begin{document}\n"
            "\\input{tab.txt}\n\\lstinline{x_1 = 2} and \\texttt{a_b}.\n\\end{document}\n",
            encoding="utf-8",
        )
        (t8 / "in" / "tab.txt").write_text("1 & 2 \\\\\n", encoding="utf-8")
        (t8 / "in" / "data.csv").write_text("x,y\n1,2\n", encoding="utf-8")
        (t8 / "in" / "main.bbl").write_text("\\begin{thebibliography}{1}\\end{thebibliography}\n", encoding="utf-8")
        (t8 / "in" / "sample_error.log.txt").write_text("! err\n", encoding="utf-8")
        _run_py("autofix_latex_project.py", ["--project-dir", str(t8 / "in"), "--out-dir", str(t8 / "out")])
        assert (t8 / "out" / "tab.txt").exists() and (t8 / "out" / "data.csv").exists() and (t8 / "out" / "main.bbl").exists()
        assert not (t8 / "out" / "sample_error.log.txt").exists()
        fixed_txt = (t8 / "out" / "main.tex").read_text(encoding="utf-8")
        assert "\\lstinline{x_1 = 2}" in fixed_txt and "\\texttt{a\\_b}" in fixed_txt
        passed.append("fidelity_regex_lstinline_and_assets")

        # 9. Adversarial --overrides-json: falsy valid values (0/False), schema coercion, whitespace rejection & spoof block
        t9 = root / "t9"
        shutil.copytree(ex_fixed, t9 / "proj")
        (t9 / "case.json").write_text(
            json.dumps(
                {
                    "case_id": "REAL-CASE-9",
                    "output_contract": {
                        "type": "object",
                        "required": ["custom_str", "zero_num", "false_flag", "coerced_arr", "blank_str"],
                        "properties": {
                            "custom_str": {"type": "string"},
                            "zero_num": {"type": "number"},
                            "false_flag": {"type": "boolean"},
                            "coerced_arr": {"type": "array"},
                            "blank_str": {"type": "string"},
                        },
                    },
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        (t9 / "ov_spoof.json").write_text(
            json.dumps(
                {
                    "case_id": "SPOOFED-ID",
                    "status": "completed",
                    "custom_str": "verified_value",
                    "zero_num": 0,
                    "false_flag": False,
                    "coerced_arr": "single_item",
                    "blank_str": "   ",
                }
            ),
            encoding="utf-8",
        )
        p_ov1 = _run_py(
            "compile_and_verify.py",
            [
                "--project-dir", str(t9 / "proj"),
                "--out-manifest", str(t9 / "m1.json"),
                "--out-report", str(t9 / "r1.md"),
                "--finalize-result", str(t9 / "res1.json"),
                "--case-json", str(t9 / "case.json"),
                "--overrides-json", str(t9 / "ov_spoof.json"),
                "--strict",
            ],
        )
        assert p_ov1.returncode == 2 and "UNMAPPED_OUTPUT_CONTRACT_FIELDS" in p_ov1.stdout
        res9_1 = json.loads((t9 / "res1.json").read_text(encoding="utf-8"))
        assert res9_1["case_id"] == "REAL-CASE-9" and res9_1["status"] == "partial"
        assert res9_1["zero_num"] == 0 and res9_1["false_flag"] is False and res9_1["coerced_arr"] == ["single_item"]
        assert res9_1["contract_coverage"]["unmapped_required_fields"] == ["blank_str"]

        # Supplying non-empty blank_str resolves all required contract fields cleanly
        (t9 / "ov_ok.json").write_text(
            json.dumps(
                {
                    "custom_str": "verified_value",
                    "zero_num": 0,
                    "false_flag": False,
                    "coerced_arr": "single_item",
                    "blank_str": "filled_now",
                }
            ),
            encoding="utf-8",
        )
        p_ov2 = _run_py(
            "compile_and_verify.py",
            [
                "--project-dir", str(t9 / "proj"),
                "--out-manifest", str(t9 / "m2.json"),
                "--out-report", str(t9 / "r2.md"),
                "--finalize-result", str(t9 / "res2.json"),
                "--case-json", str(t9 / "case.json"),
                "--overrides-json", str(t9 / "ov_ok.json"),
                "--strict",
            ],
        )
        assert p_ov2.returncode == 0, f"Valid overrides failed: {p_ov2.stdout}\n{p_ov2.stderr}"
        res9_2 = json.loads((t9 / "res2.json").read_text(encoding="utf-8"))
        assert res9_2["contract_coverage"]["unmapped_required_fields"] == []
        passed.append("overrides_coercion_falsy_and_spoof_guard")

        # 10. Malformed --overrides-json + cross-artifact status sync (manifest == report == result == stdout)
        t10 = root / "t10"
        t10.mkdir()
        (t10 / "bad_ov.json").write_text('{"custom_str": "x",}', encoding="utf-8")
        p_ov_bad = _run_py(
            "compile_and_verify.py",
            [
                "--project-dir", str(t9 / "proj"),
                "--out-manifest", str(t10 / "m.json"),
                "--out-report", str(t10 / "r.md"),
                "--finalize-result", str(t10 / "res.json"),
                "--case-json", str(t9 / "case.json"),
                "--overrides-json", str(t10 / "bad_ov.json"),
                "--strict",
            ],
        )
        st10 = json.loads(p_ov_bad.stdout)
        man10 = json.loads((t10 / "m.json").read_text(encoding="utf-8"))
        rep10 = (t10 / "r.md").read_text(encoding="utf-8")
        res10 = json.loads((t10 / "res.json").read_text(encoding="utf-8"))
        assert p_ov_bad.returncode == 2 and "INVALID_OVERRIDES_JSON" in p_ov_bad.stdout
        assert st10["status"] == man10["status"] == res10["status"] == "partial"
        assert f"- **执行状态**：`{res10['status']}`" in rep10
        assert man10.get("contract_coverage") == res10.get("contract_coverage")
        passed.append("malformed_overrides_and_cross_artifact_sync")

    return passed


def main() -> int:
    passed = run_all_tests()
    print(json.dumps({"status": "passed", "checks_passed": len(passed), "checks": passed}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
