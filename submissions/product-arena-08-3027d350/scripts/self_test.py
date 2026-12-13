#!/usr/bin/env python3
"""Adversarial self-test suite for research-pdf-parser (runs strictly in temp dirs)."""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "scripts"
DEMO_MAKER = ROOT / "examples" / "minimal_pdf_parsing_example" / "make_demo_pdf.py"

if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))


def make_pdf(pages_streams: list[str]) -> bytes:
    """Build a minimal valid multi-page PDF with Helvetica / Helvetica-Bold."""
    objs: list[bytes] = []
    page_ids = [5 + i * 2 for i in range(len(pages_streams))]
    kids = " ".join(f"{pid} 0 R" for pid in page_ids)
    objs.append(b"1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n")
    objs.append(f"2 0 obj\n<< /Type /Pages /Kids [{kids}] /Count {len(page_ids)} >>\nendobj\n".encode("latin1"))
    objs.append(b"3 0 obj\n<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>\nendobj\n")
    objs.append(b"4 0 obj\n<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold >>\nendobj\n")
    for i, st in enumerate(pages_streams):
        p_id = 5 + i * 2
        c_id = p_id + 1
        data = st.encode("latin1")
        objs.append(
            f"{p_id} 0 obj\n<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 792] "
            f"/Resources << /Font << /F1 3 0 R /F2 4 0 R >> >> /Contents {c_id} 0 R >>\nendobj\n".encode("latin1")
        )
        objs.append(f"{c_id} 0 obj\n<< /Length {len(data)} >>\nstream\n{st}\nendstream\nendobj\n".encode("latin1"))
    buf = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for obj in objs:
        offsets.append(len(buf))
        buf.extend(obj)
    xref_pos = len(buf)
    buf.extend(f"xref\n0 {len(offsets)}\n".encode("latin1"))
    buf.extend(b"0000000000 65535 f \n")
    for off in offsets[1:]:
        buf.extend(f"{off:010d} 00000 n \n".encode("latin1"))
    buf.extend(f"trailer\n<< /Size {len(offsets)} /Root 1 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n".encode("latin1"))
    return bytes(buf)


def run_py(script: Path, args: list[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-B", str(script), *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
    )


def run_all_tests() -> list[tuple[str, bool, str]]:
    import audit_parse
    import parse_pdf
    import text_clean

    results: list[tuple[str, bool, str]] = []

    def check(name: str, cond: bool, detail: str = "") -> None:
        results.append((name, bool(cond), detail))

    # T01: text_clean must not corrupt normal English uppercase acronyms or dotted names
    c1, _ = text_clean.clean_scientific_text("A GPU ACCELERATOR FOR A CNN-BASED METHOD")
    c2, _ = text_clean.clean_scientific_text("Section I II and module foo.Bar v1.Beta")
    check(
        "T01_no_normal_text_corruption",
        c1 == "A GPU ACCELERATOR FOR A CNN-BASED METHOD" and "foo.Bar" in c2 and "I II" in c2,
        f"c1={c1!r}, c2={c2!r}",
    )

    # T02: join_wrapped_lines preserves compound hyphens while de-hyphenating soft breaks
    j_non, _ = text_clean.join_wrapped_lines(["non-", "linear"])
    j_multi, _ = text_clean.join_wrapped_lines(["multi-", "modal"])
    j_self, _ = text_clean.join_wrapped_lines(["self-", "attention"])
    j_soft, d_soft = text_clean.join_wrapped_lines(["control-", "lable"])
    check(
        "T02_compound_hyphen_preservation",
        j_non == "non-linear" and j_multi == "multi-modal" and j_self == "self-attention" and j_soft == "controllable" and d_soft == 1,
        f"non={j_non!r}, multi={j_multi!r}, self={j_self!r}, soft={j_soft!r} (d={d_soft})",
    )

    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)

        # T03: Empty & corrupt PDFs must not crash with uncaught traceback; must emit honest status=failed JSON
        empty_pdf = tmp / "empty.pdf"
        empty_pdf.write_bytes(b"")
        r_emp = run_py(SCRIPTS / "parse_pdf.py", ["--pdf", str(empty_pdf), "--out-json", str(tmp / "emp.json")])
        emp_doc = json.loads((tmp / "emp.json").read_text(encoding="utf-8")) if (tmp / "emp.json").exists() else {}
        corrupt_pdf = tmp / "corrupt.pdf"
        corrupt_pdf.write_text("NOT A REAL PDF\r\n", encoding="utf-8")
        r_cor = run_py(SCRIPTS / "parse_pdf.py", ["--pdf", str(corrupt_pdf), "--out-json", str(tmp / "cor.json")])
        cor_doc = json.loads((tmp / "cor.json").read_text(encoding="utf-8")) if (tmp / "cor.json").exists() else {}
        check(
            "T03_empty_and_corrupt_pdf_graceful_fail",
            r_emp.returncode == 0
            and emp_doc.get("status") == "failed"
            and r_cor.returncode == 0
            and cor_doc.get("status") == "failed",
            f"emp_rc={r_emp.returncode}, emp_status={emp_doc.get('status')}, cor_rc={r_cor.returncode}, cor_status={cor_doc.get('status')}",
        )

        # T04: Missing both fitz and pypdf on a real non-empty PDF must fail gracefully at backend probe (no ImportError crash)
        nd_pdf = tmp / "nodeps.pdf"
        nd_pdf.write_bytes(make_pdf(["BT /F1 10 Tf 40 700 Td (Backend probe text.) Tj ET"]))
        nd_json = tmp / "nodeps.json"
        no_deps_cmd = [
            sys.executable,
            "-B",
            "-c",
            "import sys; sys.meta_path.insert(0, type('B', (), {'find_spec': lambda s, n, p=None, t=None: "
            "(_ for _ in ()).throw(ImportError('blocked')) if n in ('fitz','pypdf') else None})()); "
            f"import runpy; sys.argv = ['parse_pdf.py', '--pdf', {str(nd_pdf)!r}, '--out-json', {str(nd_json)!r}]; "
            f"runpy.run_path({str(SCRIPTS / 'parse_pdf.py')!r}, run_name='__main__')",
        ]
        r_nd = subprocess.run(no_deps_cmd, capture_output=True, text=True, encoding="utf-8")
        nd_doc = json.loads(nd_json.read_text(encoding="utf-8")) if nd_json.exists() else {}
        nd_kinds = [b.get("kind") for b in nd_doc.get("boundaries_and_uncertainty", [])]
        check(
            "T04_missing_backends_graceful_fail",
            r_nd.returncode == 0
            and nd_doc.get("status") == "failed"
            and "missing_pdf_backend" in nd_kinds
            and bool(nd_doc.get("source_sha256")),
            f"rc={r_nd.returncode}, status={nd_doc.get('status')}, kinds={nd_kinds}, sha={nd_doc.get('source_sha256')}, stderr={r_nd.stderr.strip()[-120:]}",
        )

        # T05: Blank 1-page PDF (0 text, 0 images) must NOT report status=completed
        blank_pdf = tmp / "blank.pdf"
        blank_pdf.write_bytes(make_pdf([""]))
        blank_doc = parse_pdf.parse_pdf(blank_pdf)
        check(
            "T05_blank_pdf_not_completed",
            blank_doc.get("status") != "completed" and bool(blank_doc.get("boundaries_and_uncertainty")),
            f"status={blank_doc.get('status')}, boundaries={blank_doc.get('boundaries_and_uncertainty')}",
        )

        # T06: Alternating printed pages: uniform int type & propagated to sections/paragraphs
        p1 = "BT /F1 8 Tf 530 765 Td (11) Tj ET\nBT /F2 11 Tf 40 680 Td (1. Introduction) Tj ET\nBT /F1 10 Tf 40 660 Td (First page text here.) Tj ET"
        p2 = "BT /F1 8 Tf 40 765 Td (JOURNAL HEADER) Tj ET\nBT /F2 11 Tf 40 680 Td (2. Methods) Tj ET\nBT /F1 10 Tf 40 660 Td (Second page text here.) Tj ET"
        p3 = "BT /F1 8 Tf 530 765 Td (13) Tj ET\nBT /F2 11 Tf 40 680 Td (3. Results) Tj ET\nBT /F1 10 Tf 40 660 Td (Third page text here.) Tj ET"
        p4 = "BT /F1 8 Tf 40 765 Td (JOURNAL HEADER) Tj ET\nBT /F2 11 Tf 40 680 Td (4. Discussion) Tj ET\nBT /F1 10 Tf 40 660 Td (Fourth page text here.) Tj ET"
        alt_pdf = tmp / "alt.pdf"
        alt_pdf.write_bytes(make_pdf([p1, p2, p3, p4]))
        alt_doc = parse_pdf.parse_pdf(alt_pdf)
        pm_vals = [pm["printed_page"] for pm in alt_doc["page_map"]]
        sec_pp = [s["printed_page"] for s in alt_doc["sections"]]
        check(
            "T06_printed_page_int_and_propagated",
            pm_vals == [11, 12, 13, 14]
            and all(isinstance(v, int) for v in pm_vals)
            and sec_pp == [11, 12, 13, 14],
            f"pm_vals={pm_vals!r}, sec_pp={sec_pp!r}",
        )

        # T07: Demo PDF printed page 101 after year 2026 & Table S1 + continued table with colspan
        demo_pdf = tmp / "demo.pdf"
        run_py(DEMO_MAKER, ["--out", str(demo_pdf)])
        demo_doc = parse_pdf.parse_pdf(demo_pdf)
        tp1 = "\n".join([
            "BT /F1 8 Tf 520 765 Td (2012) Tj ET",
            "BT /F2 11 Tf 40 710 Td (Voltage Control Strategy) Tj ET",
            "BT /F2 9 Tf 40 680 Td (Table S1. Supplementary results) Tj ET",
            "BT /F1 9 Tf 40 658 Td (Method) Tj ET",
            "BT /F1 9 Tf 150 658 Td (Acc) Tj ET",
            "BT /F1 9 Tf 260 658 Td (F1) Tj ET",
            "BT /F1 9 Tf 40 642 Td (Ours) Tj ET",
            "BT /F1 9 Tf 150 642 Td (95.1) Tj ET",
            "BT /F1 9 Tf 260 642 Td (94.8) Tj ET",
        ])
        tp2 = "\n".join([
            "BT /F1 8 Tf 520 765 Td (2013) Tj ET",
            "BT /F2 9 Tf 40 680 Td (Table 1. Main comparison) Tj ET",
            "BT /F1 9 Tf 40 658 Td (Model) Tj ET",
            "BT /F1 9 Tf 175 658 Td (Ablation Group) Tj ET",
            "BT /F1 9 Tf 150 642 Td (A) Tj ET",
            "BT /F1 9 Tf 260 642 Td (B) Tj ET",
            "BT /F1 9 Tf 40 626 Td (Base) Tj ET",
            "BT /F1 9 Tf 150 626 Td (1.0) Tj ET",
            "BT /F1 9 Tf 260 626 Td (2.0) Tj ET",
            "BT /F1 10 Tf 40 590 Td (Results continue on the next page.) Tj ET",
        ])
        tp3 = "\n".join([
            "BT /F1 8 Tf 520 765 Td (2014) Tj ET",
            "BT /F2 9 Tf 40 680 Td (Table 1 (continued). Main comparison) Tj ET",
            "BT /F1 9 Tf 40 658 Td (Model) Tj ET",
            "BT /F1 9 Tf 150 658 Td (A) Tj ET",
            "BT /F1 9 Tf 260 658 Td (B) Tj ET",
            "BT /F1 9 Tf 40 642 Td (Skill) Tj ET",
            "BT /F1 9 Tf 150 642 Td (3.0) Tj ET",
            "BT /F1 9 Tf 260 642 Td (4.0) Tj ET",
            "BT /F1 10 Tf 40 590 Td (Table evaluation complete.) Tj ET",
        ])
        tab_pdf = tmp / "tables.pdf"
        tab_pdf.write_bytes(make_pdf([tp1, tp2, tp3]))
        tab_doc = parse_pdf.parse_pdf(tab_pdf)
        sec_titles = [s["title"] for s in tab_doc["sections"]]
        t_caps = [t["caption"] for t in tab_doc["tables"]]
        t1_list = [t for t in tab_doc["tables"] if "Table 1" in t["caption"]]
        check(
            "T07_header_page_101_2012_table_s1_and_continued_colspan",
            demo_doc["page_map"][0]["printed_page"] == 101
            and [pm["printed_page"] for pm in tab_doc["page_map"]] == [2012, 2013, 2014]
            and "Voltage Control Strategy" in sec_titles
            and any("Table S1" in c for c in t_caps)
            and len(t1_list) == 1
            and t1_list[0].get("is_continued_table") is True
            and 'colspan="2"' in (t1_list[0].get("html") or ""),
            f"demo_pp={demo_doc['page_map'][0]['printed_page']}, tab_pp={[pm['printed_page'] for pm in tab_doc['page_map']]}, "
            f"secs={sec_titles}, caps={t_caps}, t1_html={(t1_list[0].get('html') if t1_list else None)!r}",
        )

        # T08: audit_parse must report real residual PUA/hyphens across all containers (never hardcode 0)
        dirty = {
            "source_file": "dirty.pdf",
            "backend": "pypdf_layout",
            "status": "completed",
            "page_count": 1,
            "sections": [{"id": "SEC-001", "pdf_page": 1, "title": "Intro\uf061"}],
            "paragraphs": [{"id": "P-0001", "pdf_page": 1, "text": "broken-\nhyphen word"}],
            "tables": [{"id": "TAB-001", "pdf_page": 1, "extraction_status": "extracted_text_table", "rows": [["a\uf062", "b"]]}],
            "equations": [],
            "figures": [],
            "references": [],
            "repair_stats": {"dehyphenations": 0, "pua_replaced": 0, "sub_super_reconstructed": 0, "headers_footers_filtered": 0},
            "boundaries_and_uncertainty": [],
        }
        aud = audit_parse.compute_audit(alt_pdf, dirty)
        aud_md = audit_parse.render_audit_md(aud)
        qi = aud["quality_improvements"]
        check(
            "T08_audit_honest_residuals_not_hardcoded_zero",
            qi.get("residual_pua_total", qi.get("residual_pua_in_paragraphs", 0)) >= 2
            and qi.get("residual_hyphen_linebreaks", 0) >= 1
            and "| Soft-hyphen line breaks | 0 | 0 " not in aud_md,
            f"qi={qi}",
        )

        # T09: build_result_json must reject missing --parsed (non-zero RC) and strictly enforce output_contract
        r_miss = run_py(SCRIPTS / "build_result_json.py", ["--parsed", str(tmp / "missing.json"), "--out", str(tmp / "m.json")])
        case_path = tmp / "case_中文.json"
        case_obj = {
            "case_id": "reading-01-case-01",
            "output_contract": {
                "type": "object",
                "additionalProperties": False,
                "required": ["case_id", "status", "answer", "page_count", "confidence", "task_type"],
                "properties": {
                    "case_id": {"type": "string"},
                    "status": {"type": "string", "enum": ["completed", "partial", "failed"]},
                    "page_count": {"type": "integer"},
                    "confidence": {"type": "number"},
                    "task_type": {"type": "string", "const": "research_pdf_parsing"},
                    "answer": {
                        "type": "object",
                        "required": ["title", "sections"],
                        "properties": {
                            "title": {"type": "string"},
                            "sections": {"type": "array"},
                        },
                    },
                },
            },
        }
        case_path.write_bytes((json.dumps(case_obj, ensure_ascii=False, indent=2) + "\r\n").encode("utf-8-sig"))
        p_ok = tmp / "p_ok.json"
        p_ok.write_text(json.dumps(demo_doc, ensure_ascii=False), encoding="utf-8")
        out_c = tmp / "res_contract.json"
        r_c = run_py(SCRIPTS / "build_result_json.py", ["--case-json", str(case_path), "--parsed", str(p_ok), "--out", str(out_c)])
        res_c = json.loads(out_c.read_text(encoding="utf-8")) if out_c.exists() else {}
        check(
            "T09_contract_strict_types_const_nested_additionalProperties",
            r_miss.returncode != 0
            and r_c.returncode == 0
            and set(res_c.keys()) == {"case_id", "status", "answer", "page_count", "confidence", "task_type"}
            and isinstance(res_c.get("page_count"), int) and not isinstance(res_c.get("page_count"), bool)
            and isinstance(res_c.get("confidence"), (int, float)) and not isinstance(res_c.get("confidence"), bool)
            and res_c.get("task_type") == "research_pdf_parsing"
            and isinstance(res_c.get("answer"), dict)
            and "title" in res_c["answer"]
            and isinstance(res_c["answer"].get("sections"), list),
            f"miss_rc={r_miss.returncode}, c_rc={r_c.returncode}, keys={list(res_c.keys())}, res={res_c}",
        )

        # T10: output_contract with required-only (no properties) must not emit meta-keys 'type'/'required'
        case_np = tmp / "case_np.json"
        case_np.write_text(json.dumps({"case_id": "c2", "output_contract": {"type": "object", "required": ["case_id", "summary"]}}), encoding="utf-8")
        out_np = tmp / "res_np.json"
        r_np = run_py(SCRIPTS / "build_result_json.py", ["--case-json", str(case_np), "--parsed", str(p_ok), "--out", str(out_np)])
        res_np = json.loads(out_np.read_text(encoding="utf-8")) if out_np.exists() else {}
        check(
            "T10_no_properties_contract_no_meta_keys",
            r_np.returncode == 0 and "type" not in res_np and "required" not in res_np and res_np.get("case_id") == "c2",
            f"rc={r_np.returncode}, keys={list(res_np.keys())}",
        )

        # T11: Multi-PDF aggregation, stale audit SHA-256 detection, and monotonic status clamping
        p_fail = tmp / "p_fail.json"
        p_fail.write_text(json.dumps(blank_doc, ensure_ascii=False), encoding="utf-8")
        out_multi = tmp / "res_multi.json"
        r_multi = run_py(
            SCRIPTS / "build_result_json.py",
            ["--parsed", str(p_ok), str(p_fail), "--status", "completed", "--out", str(out_multi)],
        )
        res_multi = json.loads(out_multi.read_text(encoding="utf-8")) if out_multi.exists() else {}

        aud_ok_path = tmp / "aud_ok.json"
        run_py(SCRIPTS / "audit_parse.py", ["--pdf", str(demo_pdf), "--parsed", str(p_ok), "--out-json", str(aud_ok_path)])
        aud_stale = json.loads(aud_ok_path.read_text(encoding="utf-8"))
        aud_stale["parsed_sha256"] = "0" * 64
        aud_stale_path = tmp / "aud_stale.json"
        aud_stale_path.write_text(json.dumps(aud_stale), encoding="utf-8")
        out_stale = tmp / "res_stale.json"
        r_stale = run_py(
            SCRIPTS / "build_result_json.py",
            ["--parsed", str(p_ok), "--audit", str(aud_stale_path), "--out", str(out_stale)],
        )
        res_stale = json.loads(out_stale.read_text(encoding="utf-8")) if out_stale.exists() else {}

        check(
            "T11_multi_pdf_monotonic_status_and_stale_audit_guard",
            r_multi.returncode == 0
            and res_multi.get("status") == "partial"
            and len(res_multi.get("sources", [])) == 2
            and r_stale.returncode == 0
            and res_stale.get("status") == "partial"
            and res_stale.get("audit_summary", {}).get("stale") is True,
            f"multi={res_multi.get('status')}/{len(res_multi.get('sources', []))}, stale={res_stale.get('status')}/{res_stale.get('audit_summary')}",
        )

        # T12: JSON Schema combinators (oneOf / anyOf / allOf + root siblings), bounds, and $ref fail-closed
        case_comb = tmp / "case_comb.json"
        case_comb.write_text(
            json.dumps(
                {
                    "case_id": "comb-case-01",
                    "output_contract": {
                        "type": "object",
                        "additionalProperties": False,
                        "allOf": [
                            {
                                "required": ["summary"],
                                "properties": {"summary": {"type": "string", "minLength": 5}},
                            }
                        ],
                        "required": ["case_id", "status", "confidence", "title", "payload"],
                        "properties": {
                            "case_id": {"type": "string", "minLength": 1},
                            "status": {"type": "string", "enum": ["completed", "partial", "failed"]},
                            "confidence": {"type": "number", "minimum": 0.0, "maximum": 1.0},
                            "title": {"type": "string", "minLength": 1},
                            "payload": {
                                "oneOf": [
                                    {"type": "object", "required": ["sections"], "properties": {"sections": {"type": "array"}}},
                                    {"type": "string", "minLength": 5},
                                ]
                            },
                            "notes": {
                                "anyOf": [
                                    {"type": "array", "items": {"type": "string"}},
                                    {"type": "null"},
                                ]
                            },
                        },
                    },
                }
            ),
            encoding="utf-8",
        )
        p_empty_title = dict(demo_doc)
        p_empty_title["metadata"] = {"title": "", "doi": None, "abstract": ""}
        p_empty_title_path = tmp / "p_empty_title.json"
        p_empty_title_path.write_text(json.dumps(p_empty_title), encoding="utf-8")
        out_comb = tmp / "res_comb.json"
        r_comb = run_py(
            SCRIPTS / "build_result_json.py",
            ["--case-json", str(case_comb), "--parsed", str(p_empty_title_path), "--out", str(out_comb)],
        )
        res_comb = json.loads(out_comb.read_text(encoding="utf-8")) if out_comb.exists() else {}

        # $ref must fail closed rather than silently passing
        case_ref = tmp / "case_ref.json"
        case_ref.write_text(
            json.dumps({"case_id": "ref-1", "output_contract": {"type": "object", "properties": {"x": {"$ref": "#/$defs/X"}}}}),
            encoding="utf-8",
        )
        r_ref = run_py(
            SCRIPTS / "build_result_json.py",
            ["--case-json", str(case_ref), "--parsed", str(p_ok), "--out", str(tmp / "res_ref.json")],
        )
        check(
            "T12_schema_combinators_bounds_and_ref_fail_closed",
            r_comb.returncode == 0
            and 0.0 <= float(res_comb.get("confidence", -1)) <= 1.0
            and len(str(res_comb.get("title", ""))) >= 1
            and len(str(res_comb.get("summary", ""))) >= 5
            and isinstance(res_comb.get("payload"), dict)
            and "sections" in res_comb["payload"]
            and r_ref.returncode != 0,
            f"comb_rc={r_comb.returncode}, stderr={r_comb.stderr.strip()}, res={res_comb}, ref_rc={r_ref.returncode}",
        )

        # T13: Source PDF SHA-256 binding must catch swapped PDF in audit_parse & build_result_json
        other_pdf = tmp / "other.pdf"
        other_pdf.write_bytes(make_pdf(["BT /F1 10 Tf 40 700 Td (Different PDF document body text.) Tj ET"]))
        p_demo_path = tmp / "p_demo.json"
        run_py(SCRIPTS / "parse_pdf.py", ["--pdf", str(demo_pdf), "--out-json", str(p_demo_path)])
        p_demo_loaded = json.loads(p_demo_path.read_text(encoding="utf-8"))
        aud_swap_path = tmp / "aud_swap.json"
        run_py(SCRIPTS / "audit_parse.py", ["--pdf", str(other_pdf), "--parsed", str(p_demo_path), "--out-json", str(aud_swap_path)])
        aud_swap = json.loads(aud_swap_path.read_text(encoding="utf-8")) if aud_swap_path.exists() else {}
        out_swap_res = tmp / "res_swap.json"
        r_swap = run_py(
            SCRIPTS / "build_result_json.py",
            ["--parsed", str(p_demo_path), "--audit", str(aud_swap_path), "--out", str(out_swap_res)],
        )
        res_swap = json.loads(out_swap_res.read_text(encoding="utf-8")) if out_swap_res.exists() else {}
        check(
            "T13_source_pdf_sha256_binding_rejects_swapped_pdf",
            bool(p_demo_loaded.get("source_sha256"))
            and aud_swap.get("source_pdf_verified") is False
            and aud_swap.get("audit_status") == "failed"
            and r_swap.returncode == 0
            and res_swap.get("status") == "partial",
            f"sha={p_demo_loaded.get('source_sha256')}, aud_swap={aud_swap.get('audit_status')}/{aud_swap.get('source_pdf_verified')}, res_status={res_swap.get('status')}",
        )

        # T14: Multi-PDF audit list + builder receipt confirms contract_validated
        aud_demo_path = tmp / "aud_demo.json"
        run_py(SCRIPTS / "audit_parse.py", ["--pdf", str(demo_pdf), "--parsed", str(p_demo_path), "--out-json", str(aud_demo_path)])
        p_other_path = tmp / "p_other.json"
        run_py(SCRIPTS / "parse_pdf.py", ["--pdf", str(other_pdf), "--out-json", str(p_other_path)])
        aud_other_path = tmp / "aud_other.json"
        run_py(SCRIPTS / "audit_parse.py", ["--pdf", str(other_pdf), "--parsed", str(p_other_path), "--out-json", str(aud_other_path)])
        out_maud = tmp / "res_maud.json"
        r_maud = run_py(
            SCRIPTS / "build_result_json.py",
            [
                "--case-json",
                str(case_comb),
                "--parsed",
                str(p_demo_path),
                str(p_other_path),
                "--audit",
                str(aud_demo_path),
                str(aud_other_path),
                "--out",
                str(out_maud),
            ],
        )
        maud_stdout = json.loads(r_maud.stdout) if r_maud.returncode == 0 and r_maud.stdout.strip() else {}
        out_maud_open = tmp / "res_maud_open.json"
        r_maud_open = run_py(
            SCRIPTS / "build_result_json.py",
            [
                "--parsed",
                str(p_demo_path),
                str(p_other_path),
                "--audit",
                str(aud_demo_path),
                str(aud_other_path),
                "--out",
                str(out_maud_open),
            ],
        )
        res_maud_open = json.loads(out_maud_open.read_text(encoding="utf-8")) if out_maud_open.exists() else {}
        aud_list = res_maud_open.get("audit_summary") or []
        check(
            "T14_multi_audit_binding_and_persisted_coverage",
            r_maud.returncode == 0
            and maud_stdout.get("contract_validated") is True
            and maud_stdout.get("case_id") == "comb-case-01"
            and r_maud_open.returncode == 0
            and isinstance(aud_list, list)
            and len(aud_list) == 2
            and all(a.get("source_pdf_verified") is True for a in aud_list)
            and len(res_maud_open.get("sources", [])) == 2
            and all(bool(s.get("source_sha256")) for s in res_maud_open["sources"]),
            f"rc={r_maud.returncode}, open_rc={r_maud_open.returncode}, aud_len={len(aud_list)}, sources={res_maud_open.get('sources')}",
        )

        # T15: False-completion block, no invented numeric defaults, boolean schema false, and nullable-anyOf sibling type
        import contract_guard

        case_enum_only_ok = tmp / "case_enum_ok.json"
        case_enum_only_ok.write_text(
            json.dumps(
                {
                    "case_id": "enum-ok-only",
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
        r_false_comp = run_py(
            SCRIPTS / "build_result_json.py",
            ["--case-json", str(case_enum_only_ok), "--parsed", str(p_fail), "--out", str(tmp / "res_fc.json")],
        )
        case_missing_num = tmp / "case_missing_num.json"
        case_missing_num.write_text(
            json.dumps(
                {
                    "case_id": "miss-num",
                    "output_contract": {
                        "type": "object",
                        "required": ["case_id", "unknown_metric"],
                        "properties": {
                            "case_id": {"type": "string"},
                            "unknown_metric": {"type": "number", "minimum": 0.5},
                        },
                    },
                }
            ),
            encoding="utf-8",
        )
        r_miss_num = run_py(
            SCRIPTS / "build_result_json.py",
            ["--case-json", str(case_missing_num), "--parsed", str(p_ok), "--out", str(tmp / "res_mn.json")],
        )
        err_bool = contract_guard.validate_contract_values(
            {"properties": {"x": {"oneOf": [False, {"type": "integer"}]}}},
            {"x": "bad"},
        )
        err_null_sib = contract_guard.validate_contract_values(
            {"properties": {"s": {"type": "string", "anyOf": [{"type": "string"}, {"type": "null"}]}}},
            {"s": None},
        )
        check(
            "T15_no_false_completion_no_invented_num_and_negative_combinators",
            r_false_comp.returncode != 0 and r_miss_num.returncode != 0 and bool(err_bool) and bool(err_null_sib),
            f"fc_rc={r_false_comp.returncode}, mn_rc={r_miss_num.returncode}, err_bool={err_bool}, err_null_sib={err_null_sib}",
        )

        # T16: Corrupt PDF source_sha256 audit passes identity check, missing audit digests/uncovered multi-PDF/bad page fail
        aud_cor_path = tmp / "aud_cor.json"
        run_py(SCRIPTS / "audit_parse.py", ["--pdf", str(corrupt_pdf), "--parsed", str(tmp / "cor.json"), "--out-json", str(aud_cor_path)])
        aud_cor = json.loads(aud_cor_path.read_text(encoding="utf-8")) if aud_cor_path.exists() else {}

        aud_no_sha = dict(json.loads(aud_demo_path.read_text(encoding="utf-8")))
        aud_no_sha.pop("parsed_sha256", None)
        aud_no_sha.pop("source_pdf_sha256", None)
        aud_no_sha_path = tmp / "aud_no_sha.json"
        aud_no_sha_path.write_text(json.dumps(aud_no_sha), encoding="utf-8")
        out_nosha_res = tmp / "res_nosha.json"
        run_py(SCRIPTS / "build_result_json.py", ["--parsed", str(p_demo_path), "--audit", str(aud_no_sha_path), "--out", str(out_nosha_res)])
        res_nosha = json.loads(out_nosha_res.read_text(encoding="utf-8"))

        out_uncov_res = tmp / "res_uncov.json"
        run_py(
            SCRIPTS / "build_result_json.py",
            ["--parsed", str(p_demo_path), str(p_other_path), "--audit", str(aud_demo_path), "--out", str(out_uncov_res)],
        )
        res_uncov = json.loads(out_uncov_res.read_text(encoding="utf-8"))

        p_bad_page = json.loads(p_demo_path.read_text(encoding="utf-8"))
        p_bad_page["sections"][0]["pdf_page"] = 999
        aud_bad_page = audit_parse.compute_audit(demo_pdf, p_bad_page)
        check(
            "T16_corrupt_sha_audit_missing_digest_uncovered_multi_and_bad_page",
            bool(cor_doc.get("source_sha256"))
            and aud_cor.get("source_pdf_verified") is True
            and res_nosha.get("status") == "partial"
            and res_uncov.get("status") == "partial"
            and aud_bad_page["quality_improvements"]["items_missing_page_provenance"] >= 1
            and aud_bad_page["audit_status"] == "failed",
            f"cor_sha={cor_doc.get('source_sha256')}, aud_cor_ver={aud_cor.get('source_pdf_verified')}, "
            f"nosha={res_nosha.get('status')}, uncov={res_uncov.get('status')}, bad_page={aud_bad_page['audit_status']}",
        )

        # T17: Compound-hyphen suffix preservation vs soft break + CJK/CRLF stream extraction
        j_ev, _ = text_clean.join_wrapped_lines(["evidence-", "based"])
        j_mod, _ = text_clean.join_wrapped_lines(["model-", "ing"])
        cjk_pdf = tmp / "cjk_crlf.pdf"
        cjk_stream = "BT /F2 12 Tf 40 720 Td (1. Introduction) Tj ET\r\nBT /F1 10 Tf 40 690 Td (Evidence-based method CRLF test.) Tj ET\r\n"
        cjk_pdf.write_bytes(make_pdf([cjk_stream]))
        cjk_doc = parse_pdf.parse_pdf(cjk_pdf)
        check(
            "T17_compound_suffix_and_crlf_stream",
            j_ev == "evidence-based" and j_mod == "modeling" and cjk_doc.get("status") == "completed" and len(cjk_doc.get("paragraphs", [])) == 1,
            f"ev={j_ev!r}, mod={j_mod!r}, cjk_status={cjk_doc.get('status')}, paras={cjk_doc.get('paragraphs')}",
        )

        # T18: OCR timeout/OSError safety & pypdf decrypt-before-pages ordering
        import shutil as _shutil
        import subprocess as _sub

        orig_which = _shutil.which
        orig_run = _sub.run
        try:
            _shutil.which = lambda cmd: "/usr/bin/tesseract" if cmd == "tesseract" else orig_which(cmd)
            parse_pdf._TESS_LANG_CACHE["checked"] = "1"
            parse_pdf._TESS_LANG_CACHE["lang"] = "eng"

            def _mock_timeout_run(cmd, *args, **kwargs):
                if isinstance(cmd, list) and cmd and cmd[0] == "tesseract":
                    raise _sub.TimeoutExpired(cmd=cmd, timeout=30)
                return orig_run(cmd, *args, **kwargs)

            orig_render = parse_pdf._render_visual_crop
            parse_pdf._render_visual_crop = lambda *a, **kw: str(tmp / "fake.png")
            _sub.run = _mock_timeout_run
            ocr_txt, ocr_lang, ocr_err = parse_pdf._try_ocr_region(demo_pdf, 1, [0, 0, 100, 100], 595, 792)
        finally:
            _shutil.which = orig_which
            _sub.run = orig_run
            parse_pdf._render_visual_crop = orig_render
            parse_pdf._TESS_LANG_CACHE["checked"] = None
            parse_pdf._TESS_LANG_CACHE["lang"] = None

        # Verify pypdf decrypt happens before reader.pages is accessed
        import pypdf as _pypdf

        class _EncReader:
            is_encrypted = True
            trailer: dict[str, Any] = {}

            def __init__(self, _path: str) -> None:
                self.decrypted_called = False

            @property
            def pages(self):
                if not self.decrypted_called:
                    raise RuntimeError("pages accessed before decrypt")
                return []

            def decrypt(self, _pwd: str) -> int:
                self.decrypted_called = True
                return 0

        orig_reader = _pypdf.PdfReader
        try:
            _pypdf.PdfReader = _EncReader  # type: ignore[misc]
            enc_doc = parse_pdf.parse_pdf(demo_pdf)
        finally:
            _pypdf.PdfReader = orig_reader  # type: ignore[misc]

        enc_kinds = [b.get("kind") for b in enc_doc.get("boundaries_and_uncertainty", [])]
        check(
            "T18_ocr_timeout_graceful_and_decrypt_before_pages",
            ocr_txt is None
            and ocr_lang == "eng"
            and ocr_err == "tesseract_timeout_30s"
            and enc_doc.get("status") == "failed"
            and "encrypted_pdf" in enc_kinds
            and bool(enc_doc.get("source_sha256")),
            f"ocr=({ocr_txt}, {ocr_lang}, {ocr_err}), enc_status={enc_doc.get('status')}, enc_kinds={enc_kinds}, sha={enc_doc.get('source_sha256')}",
        )

    return results


def main() -> int:
    results = run_all_tests()
    passed = 0
    for name, ok, detail in results:
        tag = "PASS" if ok else "FAIL"
        print(f"[{tag}] {name}" + ("" if ok else f" :: {detail}"))
        if ok:
            passed += 1
    print(f"\nSummary: {passed}/{len(results)} passed")
    return 0 if passed == len(results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
