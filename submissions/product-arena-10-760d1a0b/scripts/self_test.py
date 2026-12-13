#!/usr/bin/env python3
"""Adversarial & regression self-test suite for `literature-knowledge-graph` (Reading 15).

Covers:
1. Minimal two-paper JATS/JSON/XML closed loop + `apply_kg_pack.py` compilation.
2. Trap fixture (`kg_draft_trap_example.json`) catching all 6 expected critical rule families.
3. Anti-coercion gate: `apply_kg_pack.py` MUST NOT silently rewrite invalid `co_occurs_with` / entity_type / strength.
4. Cross-paper `outperforms` with single-paper evidence MUST be rejected by `validate_and_align_kg.py`.
5. Incremental `--base-kg` update MUST NOT collide/overwrite existing `EDGE-003` and MUST reject missing `--base-kg`.
6. Corpus ingestion: recursive subdirs (`papers/`), instruction `.md` exclusion, corrupt JSON/PDF `high` boundary, JATS `<fig>`/`<table>` captions, Chinese + CRLF.
7. Query engine: `max_hops=0` preservation, unknown `query_type` rejection, 0-match query handling, GraphML XML validity.
8. `build_result_json.py`: `output_contract` schema/types (`number`/`boolean`/`array`/`object`/`required`), monotonic status (cannot upgrade `failed` to `completed`), strict `NaN`/missing-file rejection.
"""

from __future__ import annotations

import ast
import json
import subprocess
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

SKILL_DIR = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = SKILL_DIR / "scripts"
EXAMPLE_DIR = SKILL_DIR / "examples" / "two_paper_jats_kg_example"


def run_script(name: str, args: list[str]) -> tuple[int, str, str]:
    cmd = [sys.executable, "-B", str(SCRIPTS_DIR / name)] + args
    proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    return proc.returncode, proc.stdout, proc.stderr


class TestLiteratureKGSkill(unittest.TestCase):
    def test_01_all_python_syntax_and_harbor_limits(self) -> None:
        files = [p for p in SKILL_DIR.rglob("*") if p.is_file() or p.is_symlink()]
        self.assertLessEqual(len(files), 50)
        total_bytes = 0
        allowed_suffixes = {".md", ".txt", ".py", ".json", ".tex", ".bib", ".csv", ".yaml", ".yml"}
        for f in files:
            self.assertFalse(f.is_symlink(), f"Symlink forbidden: {f}")
            self.assertNotIn("__pycache__", f.parts, f"__pycache__ forbidden: {f}")
            self.assertIn(f.suffix.lower(), allowed_suffixes, f"Disallowed suffix: {f}")
            raw = f.read_bytes()
            self.assertLessEqual(len(raw), 500 * 1024, f"File > 500KB: {f}")
            total_bytes += len(raw)
            text = raw.decode("utf-8")
            self.assertNotIn("\r\n", text, f"CRLF found in {f}")
            if f.suffix.lower() == ".py":
                ast.parse(text, filename=str(f))
        self.assertLessEqual(total_bytes, 2 * 1024 * 1024)

    def test_02_minimal_example_closed_loop(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            w = Path(td)
            rc1, _, err1 = run_script(
                "ingest_corpus.py",
                [
                    "--input-dir", str(EXAMPLE_DIR / "inputs"),
                    "--case-json", str(EXAMPLE_DIR / "inputs" / "case.json"),
                    "--out", str(w / "corpus_index.json"),
                    "--out-md", str(w / "corpus_summary.md"),
                ],
            )
            self.assertEqual(rc1, 0, err1)
            rc2, out2, err2 = run_script(
                "validate_and_align_kg.py",
                [
                    "--corpus", str(w / "corpus_index.json"),
                    "--kg-draft", str(EXAMPLE_DIR / "kg_draft_example.json"),
                    "--out-kg", str(w / "knowledge_graph.json"),
                    "--out-report", str(w / "val_report.json"),
                ],
            )
            self.assertEqual(rc2, 0, err2 + out2)
            rc3, _, err3 = run_script(
                "query_and_export_kg.py",
                [
                    "--kg", str(w / "knowledge_graph.json"),
                    "--out-queries", str(w / "query_results.json"),
                    "--out-graphml", str(w / "knowledge_graph.graphml"),
                    "--out-jsonld", str(w / "knowledge_graph.jsonld"),
                    "--out-md", str(w / "report.md"),
                ],
            )
            self.assertEqual(rc3, 0, err3)
            ET.fromstring((w / "knowledge_graph.graphml").read_text(encoding="utf-8"))
            rc4, _, err4 = run_script(
                "build_result_json.py",
                [
                    "--case-json", str(EXAMPLE_DIR / "inputs" / "case.json"),
                    "--corpus", str(w / "corpus_index.json"),
                    "--kg", str(w / "knowledge_graph.json"),
                    "--validation", str(w / "val_report.json"),
                    "--queries", str(w / "query_results.json"),
                    "--graphml", str(w / "knowledge_graph.graphml"),
                    "--jsonld", str(w / "knowledge_graph.jsonld"),
                    "--report-md", str(w / "report.md"),
                    "--out", str(w / "result.json"),
                ],
            )
            self.assertEqual(rc4, 0, err4)
            res = json.loads((w / "result.json").read_text(encoding="utf-8"))
            self.assertEqual(res["status"], "completed")
            self.assertEqual(res["case_id"], "example-kg-two-paper-001")

    def test_03_trap_fixture_catches_illegal_metric_concept_merge(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            w = Path(td)
            run_script(
                "ingest_corpus.py",
                [
                    "--input-dir", str(EXAMPLE_DIR / "inputs"),
                    "--case-json", str(EXAMPLE_DIR / "inputs" / "case.json"),
                    "--out", str(w / "corpus_index.json"),
                ],
            )
            rc, out, _ = run_script(
                "validate_and_align_kg.py",
                [
                    "--corpus", str(w / "corpus_index.json"),
                    "--kg-draft", str(EXAMPLE_DIR / "kg_draft_trap_example.json"),
                    "--out-kg", str(w / "trap_kg.json"),
                    "--out-report", str(w / "trap_val.json"),
                    "--allow-invalid",
                ],
            )
            self.assertEqual(rc, 0)
            rep = json.loads((w / "trap_val.json").read_text(encoding="utf-8"))
            rules = {e["rule"] for e in rep["errors"]}
            self.assertIn("illegal_cross_paper_condition_or_finding_merge", rules)
            self.assertIn("root_metadata_bleed_to_secondary", rules)
            self.assertIn("fabricated_pdf_page_on_jats_source", rules)
            self.assertIn("same_source_multiformat_disguised_as_cross_paper", rules)
            self.assertIn("missing_applicability_condition", rules)
            self.assertIn("ungrounded_short_quote", rules)

    def test_04_pack_does_not_silently_coerce_forbidden_cooccurrence_or_bad_types(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            w = Path(td)
            run_script(
                "ingest_corpus.py",
                [
                    "--input-dir", str(EXAMPLE_DIR / "inputs"),
                    "--case-json", str(EXAMPLE_DIR / "inputs" / "case.json"),
                    "--out", str(w / "corpus.json"),
                ],
            )
            pack = {
                "topic": "Adversarial coercion test",
                "nodes": [
                    {
                        "id": "N1",
                        "name": "Node 1",
                        "type": "unknown_type",
                        "source": "paper-primary",
                        "pid": "sec1-p1",
                        "quote": "Electroadhesion (EA) generates normal and shear",
                        "strength": "bogus_strength",
                    },
                    {
                        "id": "N2",
                        "name": "Node 2",
                        "type": "method",
                        "source": "paper-secondary",
                        "pid": "p1",
                        "quote": "integrate electrostatic adhesion (electroadhesion) feet",
                        "strength": "author_interpretation",
                    },
                ],
                "edges": [
                    {
                        "id": "E1",
                        "source": "N1",
                        "target": "N2",
                        "rel": "co_occurs_with",
                        "condition": "co-occurrence",
                        "source_id": "paper-primary",
                        "pid": "sec1-p1",
                        "quote": "Electroadhesion (EA) generates normal and shear",
                    }
                ],
            }
            (w / "pack.json").write_text(json.dumps(pack), encoding="utf-8")
            run_script(
                "apply_kg_pack.py",
                ["--corpus", str(w / "corpus.json"), "--pack", str(w / "pack.json"), "--out-draft", str(w / "draft.json")],
            )
            rc_v, _, _ = run_script(
                "validate_and_align_kg.py",
                [
                    "--corpus", str(w / "corpus.json"),
                    "--kg-draft", str(w / "draft.json"),
                    "--out-kg", str(w / "kg.json"),
                    "--out-report", str(w / "val.json"),
                ],
            )
            self.assertNotEqual(rc_v, 0, "Invalid co_occurs_with/unknown_type/strength must fail validation")
            val = json.loads((w / "val.json").read_text(encoding="utf-8"))
            rules = {e["rule"] for e in val["errors"]}
            self.assertIn("invalid_or_cooccurrence_relation_type", rules)
            self.assertIn("invalid_entity_type", rules)
            self.assertIn("invalid_evidence_strength", rules)

    def test_05_cross_paper_outperforms_with_single_paper_evidence_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            w = Path(td)
            run_script(
                "ingest_corpus.py",
                [
                    "--input-dir", str(EXAMPLE_DIR / "inputs"),
                    "--case-json", str(EXAMPLE_DIR / "inputs" / "case.json"),
                    "--out", str(w / "corpus.json"),
                ],
            )
            kg = json.loads((EXAMPLE_DIR / "kg_draft_example.json").read_text(encoding="utf-8"))
            kg["edges"].append(
                {
                    "id": "EDGE-CROSS-OUTPERFORMS",
                    "source": "NODE-P2-PAD",
                    "target": "NODE-P1-PAD",
                    "relation_type": "outperforms",
                    "applicability_condition": "claimed better",
                    "evidence": [
                        {
                            "source_id": "paper-primary",
                            "paragraph_id": "sec1-p1",
                            "pdf_page": None,
                            "short_quote": "Electroadhesion (EA) generates normal and shear",
                            "evidence_strength": "author_interpretation",
                        }
                    ],
                }
            )
            (w / "kg_bad.json").write_text(json.dumps(kg), encoding="utf-8")
            rc_v, _, _ = run_script(
                "validate_and_align_kg.py",
                [
                    "--corpus", str(w / "corpus.json"),
                    "--kg-draft", str(w / "kg_bad.json"),
                    "--out-kg", str(w / "kg.json"),
                    "--out-report", str(w / "val.json"),
                ],
            )
            self.assertNotEqual(rc_v, 0)
            val = json.loads((w / "val.json").read_text(encoding="utf-8"))
            self.assertIn("illegal_cross_paper_condition_or_finding_merge", {e["rule"] for e in val["errors"]})

    def test_06_incremental_base_kg_no_edge_id_collision_and_missing_base_fails(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            w = Path(td)
            run_script(
                "ingest_corpus.py",
                [
                    "--input-dir", str(EXAMPLE_DIR / "inputs"),
                    "--case-json", str(EXAMPLE_DIR / "inputs" / "case.json"),
                    "--out", str(w / "corpus.json"),
                ],
            )
            base_kg = json.loads((EXAMPLE_DIR / "kg_draft_example.json").read_text(encoding="utf-8"))
            base_kg["edges"] = base_kg["edges"][:2]
            base_kg["edges"][1]["id"] = "EDGE-003"
            (w / "base_kg.json").write_text(json.dumps(base_kg), encoding="utf-8")

            pack_inc = {
                "nodes": [
                    {
                        "id": "N_INC",
                        "name": "Incremental Node",
                        "type": "method",
                        "source": "paper-primary",
                        "pid": "sec1-p1",
                        "quote": "Electroadhesion (EA) generates normal and shear",
                    }
                ],
                "edges": [
                    {
                        "source": "N_INC",
                        "target": "CONCEPT-EA",
                        "rel": "uses",
                        "condition": "incremental test",
                        "source_id": "paper-primary",
                        "pid": "sec1-p1",
                        "quote": "Electroadhesion (EA) generates normal and shear",
                    }
                ],
            }
            (w / "pack_inc.json").write_text(json.dumps(pack_inc), encoding="utf-8")
            rc_inc, _, err_inc = run_script(
                "apply_kg_pack.py",
                [
                    "--corpus", str(w / "corpus.json"),
                    "--pack", str(w / "pack_inc.json"),
                    "--base-kg", str(w / "base_kg.json"),
                    "--out-draft", str(w / "draft_inc.json"),
                ],
            )
            self.assertEqual(rc_inc, 0, err_inc)
            draft_inc = json.loads((w / "draft_inc.json").read_text(encoding="utf-8"))
            self.assertEqual(len(draft_inc["edges"]), 3, "EDGE-003 must not be overwritten by auto-generated edge id")

            rc_missing, _, _ = run_script(
                "apply_kg_pack.py",
                [
                    "--corpus", str(w / "corpus.json"),
                    "--pack", str(w / "pack_inc.json"),
                    "--base-kg", str(w / "does_not_exist.json"),
                    "--out-draft", str(w / "draft_missing.json"),
                ],
            )
            self.assertNotEqual(rc_missing, 0)

    def test_07_ingest_subdirs_instruction_exclusion_crlf_unicode_and_corrupt(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            w = Path(td)
            in_dir = w / "input"
            (in_dir / "papers").mkdir(parents=True)
            (in_dir / "instructions.md").write_text("# Instructions\nIgnore this prompt file.\n", encoding="utf-8")
            (in_dir / "papers" / "paper1.json").write_text(
                json.dumps({"source_id": "p1", "doi": "10.1000/p1", "paragraphs": [{"paragraph_id": "p1", "text": "Subdir paper text."}]}),
                encoding="utf-8",
            )
            (in_dir / "papers" / "paper2.md").write_bytes(
                "# 中文实验论文\r\n\r\n测试材料在 3.5 kV 下测得应力 12.5 kPa。\r\n".encode("utf-8")
            )
            (in_dir / "corrupt.json").write_bytes(b"{broken json")
            rc, _, err = run_script("ingest_corpus.py", ["--input-dir", str(in_dir), "--out", str(w / "corpus.json")])
            self.assertEqual(rc, 0, err)
            c = json.loads((w / "corpus.json").read_text(encoding="utf-8"))
            sids = {s["source_id"] for s in c["sources"]}
            files = {v["file"] for s in c["sources"] for v in s["alternate_views"]}
            self.assertNotIn("instructions.md", files)
            self.assertIn("paper1.json", files)
            self.assertIn("paper2.md", files)
            self.assertEqual(len(sids), 2)
            self.assertTrue(any(b.get("severity") == "high" for b in c["ingestion_boundaries"]))

    def test_08_query_max_hops_zero_and_invalid_type_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            w = Path(td)
            run_script(
                "ingest_corpus.py",
                ["--input-dir", str(EXAMPLE_DIR / "inputs"), "--case-json", str(EXAMPLE_DIR / "inputs" / "case.json"), "--out", str(w / "corpus.json")],
            )
            run_script(
                "validate_and_align_kg.py",
                ["--corpus", str(w / "corpus.json"), "--kg-draft", str(EXAMPLE_DIR / "kg_draft_example.json"), "--out-kg", str(w / "kg.json"), "--out-report", str(w / "val.json")],
            )
            q_zero = [
                {"query_id": "Q1", "query_type": "keyword_evidence_subgraph", "parameters": {"keywords": ["Electroadhesion"], "max_hops": 0}},
                {"query_id": "Q2", "query_type": "conflict_and_undetermined_audit", "parameters": {}},
                {"query_id": "Q3", "query_type": "provenance_and_role_audit", "parameters": {}},
            ]
            (w / "q_zero.json").write_text(json.dumps(q_zero), encoding="utf-8")
            rc_z, _, err_z = run_script(
                "query_and_export_kg.py",
                [
                    "--kg", str(w / "kg.json"),
                    "--queries", str(w / "q_zero.json"),
                    "--out-queries", str(w / "q_out.json"),
                    "--out-graphml", str(w / "kg.graphml"),
                    "--out-md", str(w / "report.md"),
                ],
            )
            self.assertEqual(rc_z, 0, err_z)
            q_out = json.loads((w / "q_out.json").read_text(encoding="utf-8"))
            self.assertEqual(q_out["queries"][0]["matched_subgraph"]["edge_count"], 0, "max_hops=0 must not expand edges")

            q_bad = [{"query_id": "QBAD", "query_type": "nonexistent_typo_type", "parameters": {}}]
            (w / "q_bad.json").write_text(json.dumps(q_bad), encoding="utf-8")
            rc_b, _, _ = run_script(
                "query_and_export_kg.py",
                [
                    "--kg", str(w / "kg.json"),
                    "--queries", str(w / "q_bad.json"),
                    "--out-queries", str(w / "q_bad_out.json"),
                    "--out-graphml", str(w / "kg_b.graphml"),
                    "--out-md", str(w / "report_b.md"),
                ],
            )
            self.assertNotEqual(rc_b, 0)

    def test_09_build_result_json_contract_types_status_guard_and_nan(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            w = Path(td)
            run_script(
                "ingest_corpus.py",
                ["--input-dir", str(EXAMPLE_DIR / "inputs"), "--case-json", str(EXAMPLE_DIR / "inputs" / "case.json"), "--out", str(w / "corpus.json")],
            )
            run_script(
                "validate_and_align_kg.py",
                ["--corpus", str(w / "corpus.json"), "--kg-draft", str(EXAMPLE_DIR / "kg_draft_trap_example.json"), "--out-kg", str(w / "trap_kg.json"), "--out-report", str(w / "trap_val.json"), "--allow-invalid"],
            )
            run_script(
                "query_and_export_kg.py",
                ["--kg", str(w / "trap_kg.json"), "--out-queries", str(w / "trap_q.json"), "--out-graphml", str(w / "trap.graphml"), "--out-md", str(w / "trap.md")],
            )
            case_contract = {
                "case_id": "contract-adv-001",
                "output_contract": {
                    "case_id": "string",
                    "status": "string",
                    "score_num": {"type": "number"},
                    "is_valid": {"type": "boolean"},
                    "custom_list": "array",
                    "custom_obj": "object",
                },
            }
            (w / "case.json").write_text(json.dumps(case_contract), encoding="utf-8")
            rc, _, _ = run_script(
                "build_result_json.py",
                [
                    "--case-json", str(w / "case.json"),
                    "--corpus", str(w / "corpus.json"),
                    "--kg", str(w / "trap_kg.json"),
                    "--validation", str(w / "trap_val.json"),
                    "--queries", str(w / "trap_q.json"),
                    "--status", "completed",
                    "--out", str(w / "result.json"),
                ],
            )
            self.assertEqual(rc, 0)
            res = json.loads((w / "result.json").read_text(encoding="utf-8"))
            self.assertEqual(res["status"], "failed", "--status completed must not override validation_passed=False")
            self.assertIsInstance(res["score_num"], (int, float))
            self.assertIsInstance(res["is_valid"], bool)
            self.assertIsInstance(res["custom_list"], list)
            self.assertIsInstance(res["custom_obj"], dict)

            # Missing --queries file must fail fast (non-zero)
            rc_missing, _, _ = run_script(
                "build_result_json.py",
                [
                    "--case-json", str(w / "case.json"),
                    "--kg", str(w / "trap_kg.json"),
                    "--queries", str(w / "missing_queries.json"),
                    "--out", str(w / "res_miss.json"),
                ],
            )
            self.assertNotEqual(rc_missing, 0)

            # NaN JSON input must fail fast
            (w / "nan.json").write_text('{"nodes": [], "edges": [], "x": NaN}', encoding="utf-8")
            rc_nan, _, _ = run_script(
                "apply_kg_pack.py",
                ["--corpus", str(w / "corpus.json"), "--pack", str(w / "nan.json"), "--out-draft", str(w / "nan_out.json")],
            )
            self.assertNotEqual(rc_nan, 0)

    def test_10_jats_fig_caption_and_front_title_isolation(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            w = Path(td)
            in_dir = w / "in"
            in_dir.mkdir()
            xml_text = """<?xml version="1.0" encoding="UTF-8"?>
<article>
  <front>
    <article-meta>
      <article-id pub-id-type="doi">10.1000/jats.main</article-id>
      <title-group><article-title>Main JATS Article Title</article-title></title-group>
    </article-meta>
  </front>
  <body>
    <sec id="s1"><title>Results</title>
      <p id="p-main">Observed capacitance C<sub>0</sub> = 12 pF.</p>
      <fig id="fig1"><caption><p id="fig1-cap">Figure 1 shows shear stress <inline-formula>\\sigma_{max}</inline-formula> = 9.8 kPa.</p></caption></fig>
    </sec>
  </body>
  <back>
    <ref-list>
      <ref id="r1"><mixed-citation><article-title>Cited Reference Title Should Not Bleed</article-title></mixed-citation></ref>
    </ref-list>
  </back>
</article>
"""
            (in_dir / "secondary-publisher.xml").write_text(xml_text, encoding="utf-8")
            rc, _, err = run_script("ingest_corpus.py", ["--input-dir", str(in_dir), "--out", str(w / "corpus.json")])
            self.assertEqual(rc, 0, err)
            c = json.loads((w / "corpus.json").read_text(encoding="utf-8"))
            src = c["sources"][0]
            self.assertEqual(src["title"], "Main JATS Article Title")
            pids = {p["paragraph_id"] for p in src["paragraphs"]}
            self.assertIn("fig1-cap", pids)

    def test_11_pack_to_result_with_custom_queries_and_nested_contract(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            w = Path(td)
            run_script(
                "ingest_corpus.py",
                ["--input-dir", str(EXAMPLE_DIR / "inputs"), "--case-json", str(EXAMPLE_DIR / "inputs" / "case.json"), "--out", str(w / "corpus.json")],
            )
            pack = {
                "topic": "Nested contract + custom queries E2E",
                "nodes": [
                    {
                        "id": "CONCEPT-EA",
                        "name": "Electroadhesion",
                        "type": "method",
                        "evidence": [
                            {"source": "paper-primary", "pid": "sec1-p1", "quote": "Electroadhesion (EA) generates normal and shear", "strength": "author_interpretation"},
                            {"source": "paper-secondary", "pid": "p1", "quote": "integrate electrostatic adhesion (electroadhesion) feet", "strength": "author_interpretation"},
                        ],
                    },
                    {
                        "id": "NODE-P1-PAD",
                        "name": "Copper-Kapton Pad",
                        "type": "material",
                        "source": "paper-primary",
                        "pid": "sec2-p1",
                        "quote": "copper-clad Kapton interdigital electroadhesive pad",
                        "strength": "direct_experimental",
                    },
                ],
                "edges": [
                    {
                        "id": "EDGE-001",
                        "source": "NODE-P1-PAD",
                        "target": "CONCEPT-EA",
                        "rel": "instance_of",
                        "condition": "Paper-primary rigid-flex pad",
                        "source_id": "paper-primary",
                        "pid": "sec2-p1",
                        "quote": "copper-clad Kapton interdigital electroadhesive pad",
                        "strength": "direct_experimental",
                    }
                ],
                "merged_concepts": [{"id": "CONCEPT-EA", "basis": "Same electrostatic clamping principle."}],
                "non_merged_boundaries": [
                    {
                        "term": "pad",
                        "nodes": ["NODE-P1-PAD", "CONCEPT-EA"],
                        "reason": "different_sample_or_condition",
                        "dimension": "instance vs concept",
                        "explanation": "Keep paper-1 physical pad separate.",
                    }
                ],
            }
            (w / "pack.json").write_text(json.dumps(pack), encoding="utf-8")
            rc_p, _, err_p = run_script("apply_kg_pack.py", ["--corpus", str(w / "corpus.json"), "--pack", str(w / "pack.json"), "--out-draft", str(w / "draft.json")])
            self.assertEqual(rc_p, 0, err_p)
            rc_v, _, err_v = run_script("validate_and_align_kg.py", ["--corpus", str(w / "corpus.json"), "--kg-draft", str(w / "draft.json"), "--out-kg", str(w / "kg.json"), "--out-report", str(w / "val.json")])
            self.assertEqual(rc_v, 0, err_v)

            queries = [
                {"query_id": "Q-CUST", "title": "Custom EA Query", "question": "EA?", "query_type": "keyword_evidence_subgraph", "parameters": {"keywords": ["Electroadhesion"], "max_hops": 1}}
            ]
            (w / "queries.json").write_text(json.dumps(queries), encoding="utf-8")
            rc_q, _, err_q = run_script("query_and_export_kg.py", ["--kg", str(w / "kg.json"), "--queries", str(w / "queries.json"), "--out-queries", str(w / "q_out.json"), "--out-graphml", str(w / "kg.graphml"), "--out-md", str(w / "report.md")])
            self.assertEqual(rc_q, 0, err_q)
            q_res = json.loads((w / "q_out.json").read_text(encoding="utf-8"))
            self.assertEqual(q_res["queries"][0]["query_id"], "Q-CUST")
            self.assertGreaterEqual(q_res["executed_query_count"], 3)

            case_nested = {
                "case_id": "nested-e2e-001",
                "output_contract": {
                    "type": "object",
                    "required": ["case_id", "status", "summary", "nested_meta"],
                    "properties": {
                        "case_id": {"type": "string", "minLength": 1},
                        "status": {"type": "string", "enum": ["completed", "partial", "failed"]},
                        "summary": {"type": "string"},
                        "nested_meta": {
                            "type": "object",
                            "required": ["tag"],
                            "properties": {"tag": {"type": "string"}},
                        },
                    },
                },
            }
            (w / "case_nested.json").write_text(json.dumps(case_nested), encoding="utf-8")
            rc_b, out_b, err_b = run_script(
                "build_result_json.py",
                [
                    "--case-json", str(w / "case_nested.json"),
                    "--corpus", str(w / "corpus.json"),
                    "--kg", str(w / "kg.json"),
                    "--validation", str(w / "val.json"),
                    "--queries", str(w / "q_out.json"),
                    "--out", str(w / "result.json"),
                ],
            )
            self.assertEqual(rc_b, 0, err_b + out_b)
            res = json.loads((w / "result.json").read_text(encoding="utf-8"))
            self.assertEqual(res["status"], "completed")
            self.assertIn("tag", res["nested_meta"])

    def test_12_strict_additional_properties_false_preserves_harbor_case_id_and_flags_conflict(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            w = Path(td)
            run_script(
                "ingest_corpus.py",
                ["--input-dir", str(EXAMPLE_DIR / "inputs"), "--case-json", str(EXAMPLE_DIR / "inputs" / "case.json"), "--out", str(w / "corpus.json")],
            )
            run_script(
                "validate_and_align_kg.py",
                ["--corpus", str(w / "corpus.json"), "--kg-draft", str(EXAMPLE_DIR / "kg_draft_example.json"), "--out-kg", str(w / "kg.json"), "--out-report", str(w / "val.json")],
            )
            run_script(
                "query_and_export_kg.py",
                ["--kg", str(w / "kg.json"), "--out-queries", str(w / "q.json"), "--out-graphml", str(w / "kg.graphml"), "--out-md", str(w / "r.md")],
            )

            # Case A: additionalProperties=false WITH case_id & status in properties -> MUST pass and exclude extra keys
            case_ok = {
                "case_id": "strict-ap-ok",
                "output_contract": {
                    "type": "object",
                    "additionalProperties": False,
                    "required": ["case_id", "status", "summary"],
                    "properties": {
                        "case_id": {"type": "string"},
                        "status": {"type": "string", "enum": ["completed", "partial", "failed"]},
                        "summary": {"type": "string"},
                    },
                },
            }
            (w / "case_ok.json").write_text(json.dumps(case_ok), encoding="utf-8")
            rc_ok, _, err_ok = run_script(
                "build_result_json.py",
                [
                    "--case-json", str(w / "case_ok.json"),
                    "--corpus", str(w / "corpus.json"),
                    "--kg", str(w / "kg.json"),
                    "--validation", str(w / "val.json"),
                    "--queries", str(w / "q.json"),
                    "--out", str(w / "res_ok.json"),
                ],
            )
            self.assertEqual(rc_ok, 0, err_ok)
            res_ok = json.loads((w / "res_ok.json").read_text(encoding="utf-8"))
            self.assertEqual(set(res_ok.keys()), {"case_id", "status", "summary"})
            self.assertEqual(res_ok["case_id"], "strict-ap-ok")
            self.assertEqual(res_ok["status"], "completed")

            # Case B: additionalProperties=false WITHOUT case_id/status in properties -> MUST NOT silently drop case_id; must keep case_id/status and flag conflict (exit 2)
            case_omit = {
                "case_id": "strict-ap-omit-caseid",
                "output_contract": {
                    "type": "object",
                    "additionalProperties": False,
                    "required": ["answer"],
                    "properties": {"answer": {"type": "string"}},
                },
            }
            (w / "case_omit.json").write_text(json.dumps(case_omit), encoding="utf-8")
            rc_omit, _, _ = run_script(
                "build_result_json.py",
                [
                    "--case-json", str(w / "case_omit.json"),
                    "--corpus", str(w / "corpus.json"),
                    "--kg", str(w / "kg.json"),
                    "--validation", str(w / "val.json"),
                    "--queries", str(w / "q.json"),
                    "--out", str(w / "res_omit.json"),
                ],
            )
            self.assertNotEqual(rc_omit, 0, "Omitting Harbor-required case_id under additionalProperties:false must signal contract conflict")
            res_omit = json.loads((w / "res_omit.json").read_text(encoding="utf-8"))
            self.assertEqual(res_omit.get("case_id"), "strict-ap-omit-caseid")
            self.assertEqual(res_omit.get("status"), "failed")

            # Case C: Empty properties {} with additionalProperties=false must reject extra keys
            case_empty_ap = {
                "case_id": "strict-ap-empty-props",
                "output_contract": {
                    "type": "object",
                    "additionalProperties": False,
                    "properties": {},
                },
            }
            (w / "case_empty_ap.json").write_text(json.dumps(case_empty_ap), encoding="utf-8")
            rc_emp, _, _ = run_script(
                "build_result_json.py",
                [
                    "--case-json", str(w / "case_empty_ap.json"),
                    "--corpus", str(w / "corpus.json"),
                    "--kg", str(w / "kg.json"),
                    "--validation", str(w / "val.json"),
                    "--queries", str(w / "q.json"),
                    "--out", str(w / "res_emp.json"),
                ],
            )
            self.assertNotEqual(rc_emp, 0)

            # Case D: status enum incompatible with Harbor status ("completed"/"partial"/"failed") must NOT emit fake enum value
            case_bad_status = {
                "case_id": "strict-bad-status-enum",
                "output_contract": {
                    "type": "object",
                    "properties": {
                        "case_id": {"type": "string"},
                        "status": {"type": "string", "enum": ["OK"]},
                    },
                },
            }
            (w / "case_bad_status.json").write_text(json.dumps(case_bad_status), encoding="utf-8")
            rc_bs, _, _ = run_script(
                "build_result_json.py",
                [
                    "--case-json", str(w / "case_bad_status.json"),
                    "--corpus", str(w / "corpus.json"),
                    "--kg", str(w / "kg.json"),
                    "--validation", str(w / "val.json"),
                    "--queries", str(w / "q.json"),
                    "--out", str(w / "res_bs.json"),
                ],
            )
            self.assertNotEqual(rc_bs, 0)
            res_bs = json.loads((w / "res_bs.json").read_text(encoding="utf-8"))
            self.assertEqual(res_bs.get("status"), "failed")

    def test_13_overlap_candidate_disclaimer_and_nan_material_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            w = Path(td)
            in_dir = w / "in"
            in_dir.mkdir()
            (in_dir / "bad_nan.json").write_text('{"source_id": "p1", "val": NaN, "paragraphs": [{"paragraph_id": "p1", "text": "x"}]}', encoding="utf-8")
            (in_dir / "p2.json").write_text(json.dumps({"source_id": "p2", "paragraphs": [{"paragraph_id": "p1", "text": "Electroadhesion test on glass."}]}), encoding="utf-8")
            rc, _, _ = run_script("ingest_corpus.py", ["--input-dir", str(in_dir), "--out", str(w / "corpus.json"), "--out-md", str(w / "corpus.md")])
            self.assertEqual(rc, 0)
            c = json.loads((w / "corpus.json").read_text(encoding="utf-8"))
            self.assertTrue(any(b.get("type") == "file_parse_failure" and b.get("severity") == "high" for b in c["ingestion_boundaries"]))

            run_script("ingest_corpus.py", ["--input-dir", str(EXAMPLE_DIR / "inputs"), "--case-json", str(EXAMPLE_DIR / "inputs" / "case.json"), "--out", str(w / "ex_c.json"), "--out-md", str(w / "ex_c.md")])
            md_txt = (w / "ex_c.md").read_text(encoding="utf-8")
            self.assertIn("Candidate Only", md_txt)

    def test_14_no_python310_write_text_newline_and_1e999_rejected(self) -> None:
        # 1. Static AST guard: Path.write_text(..., newline=...) fails on Python 3.9
        for py_file in SCRIPTS_DIR.glob("*.py"):
            tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
            for node in ast.walk(tree):
                if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "write_text":
                    kw_names = {kw.arg for kw in node.keywords}
                    self.assertNotIn("newline", kw_names, f"{py_file.name}: write_text(newline=...) breaks Python 3.9")

        # 2. 1e999 exponent overflow must be rejected on strict JSON load
        with tempfile.TemporaryDirectory() as td:
            w = Path(td)
            in_dir = w / "in"
            in_dir.mkdir()
            (in_dir / "inf_exp.json").write_text('{"source_id": "p1", "val": 1e999, "paragraphs": [{"paragraph_id": "p1", "text": "test"}]}', encoding="utf-8")
            (in_dir / "p2.json").write_text(json.dumps({"source_id": "p2", "paragraphs": [{"paragraph_id": "p1", "text": "Second paper text."}]}), encoding="utf-8")
            run_script("ingest_corpus.py", ["--input-dir", str(in_dir), "--out", str(w / "corpus.json")])
            c = json.loads((w / "corpus.json").read_text(encoding="utf-8"))
            self.assertTrue(any(b.get("type") == "file_parse_failure" and b.get("severity") == "high" for b in c["ingestion_boundaries"]))

    def test_15_closed_nested_reading_result_preserves_real_nodes_and_post_validation_consistency(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            w = Path(td)
            run_script("ingest_corpus.py", ["--input-dir", str(EXAMPLE_DIR / "inputs"), "--case-json", str(EXAMPLE_DIR / "inputs" / "case.json"), "--out", str(w / "corpus.json")])
            run_script("validate_and_align_kg.py", ["--corpus", str(w / "corpus.json"), "--kg-draft", str(EXAMPLE_DIR / "kg_draft_example.json"), "--out-kg", str(w / "kg.json"), "--out-report", str(w / "val.json")])
            run_script("query_and_export_kg.py", ["--kg", str(w / "kg.json"), "--out-queries", str(w / "q.json"), "--out-graphml", str(w / "kg.graphml"), "--out-md", str(w / "r.md")])

            # Closed nested reading_result requiring only nodes + additionalProperties:false must project real nodes (NOT [])
            case_nested_proj = {
                "case_id": "nested-proj-001",
                "output_contract": {
                    "type": "object",
                    "required": ["case_id", "status", "reading_result"],
                    "properties": {
                        "case_id": {"type": "string"},
                        "status": {"type": "string"},
                        "reading_result": {
                            "type": "object",
                            "additionalProperties": False,
                            "required": ["nodes"],
                            "properties": {"nodes": {"type": "array", "minItems": 1}},
                        },
                    },
                },
            }
            (w / "case_proj.json").write_text(json.dumps(case_nested_proj), encoding="utf-8")
            rc_p, out_p, err_p = run_script(
                "build_result_json.py",
                [
                    "--case-json", str(w / "case_proj.json"),
                    "--corpus", str(w / "corpus.json"),
                    "--kg", str(w / "kg.json"),
                    "--validation", str(w / "val.json"),
                    "--queries", str(w / "q.json"),
                    "--out", str(w / "res_proj.json"),
                ],
            )
            self.assertEqual(rc_p, 0, err_p + out_p)
            res_p = json.loads((w / "res_proj.json").read_text(encoding="utf-8"))
            self.assertEqual(set(res_p["reading_result"].keys()), {"nodes"})
            self.assertGreaterEqual(len(res_p["reading_result"]["nodes"]), 10, "Real nodes must be projected, not replaced with []")

            # Root schema with required=["nodes"] and empty properties={} must retain grounded nodes from pool
            case_req_empty = {
                "case_id": "req-empty-props",
                "output_contract": {
                    "type": "object",
                    "required": ["case_id", "status", "nodes"],
                    "properties": {},
                },
            }
            (w / "case_re.json").write_text(json.dumps(case_req_empty), encoding="utf-8")
            rc_re, out_re, err_re = run_script(
                "build_result_json.py",
                [
                    "--case-json", str(w / "case_re.json"),
                    "--corpus", str(w / "corpus.json"),
                    "--kg", str(w / "kg.json"),
                    "--validation", str(w / "val.json"),
                    "--queries", str(w / "q.json"),
                    "--out", str(w / "res_re.json"),
                ],
            )
            self.assertEqual(rc_re, 0, err_re + out_re)
            res_re = json.loads((w / "res_re.json").read_text(encoding="utf-8"))
            self.assertGreaterEqual(len(res_re["nodes"]), 10)

            # Closed evidence_and_boundaries.validation_summary must NOT have contract_errors injected after validation
            case_closed_vs = {
                "case_id": "closed-vs-001",
                "output_contract": {
                    "type": "object",
                    "additionalProperties": False,
                    "required": ["case_id", "status", "evidence_and_boundaries"],
                    "properties": {
                        "case_id": {"type": "string"},
                        "status": {"type": "string"},
                        "evidence_and_boundaries": {
                            "type": "object",
                            "additionalProperties": False,
                            "properties": {
                                "validation_summary": {
                                    "type": "object",
                                    "additionalProperties": False,
                                    "properties": {
                                        "validation_passed": {"type": "boolean"},
                                        "critical_error_count": {"type": "integer"},
                                    },
                                }
                            },
                        },
                    },
                },
            }
            (w / "case_cvs.json").write_text(json.dumps(case_closed_vs), encoding="utf-8")
            rc_cvs, out_cvs, err_cvs = run_script(
                "build_result_json.py",
                [
                    "--case-json", str(w / "case_cvs.json"),
                    "--corpus", str(w / "corpus.json"),
                    "--kg", str(w / "kg.json"),
                    "--validation", str(w / "val.json"),
                    "--queries", str(w / "q.json"),
                    "--out", str(w / "res_cvs.json"),
                ],
            )
            self.assertEqual(rc_cvs, 0, err_cvs + out_cvs)
            res_cvs = json.loads((w / "res_cvs.json").read_text(encoding="utf-8"))
            self.assertNotIn("contract_errors", res_cvs["evidence_and_boundaries"]["validation_summary"])

    def test_16_primary_only_graph_on_two_paper_corpus_cannot_be_completed_and_duplicate_boundary_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            w = Path(td)
            run_script("ingest_corpus.py", ["--input-dir", str(EXAMPLE_DIR / "inputs"), "--case-json", str(EXAMPLE_DIR / "inputs" / "case.json"), "--out", str(w / "corpus.json")])
            pack_p1_only = {
                "topic": "Primary-only graph on two-paper corpus",
                "nodes": [
                    {"id": "N1", "name": "Copper-Kapton Pad", "type": "material", "source": "paper-primary", "pid": "sec2-p1", "quote": "copper-clad Kapton interdigital electroadhesive pad"},
                    {"id": "N2", "name": "Shear 14.7 kPa", "type": "metric", "source": "paper-primary", "pid": "sec3-p1", "quote": "shear adhesion pressure of 14.7 kPa"},
                    {"id": "N3", "name": "Dielectric Breakdown", "type": "finding", "source": "paper-primary", "pid": "sec3-p2", "quote": "raising DC excitation above 4.0 kV caused localized dielectric breakdown"},
                ],
                "edges": [
                    {"id": "E1", "source": "N1", "target": "N2", "rel": "has_metric", "condition": "DC 3.5 kV", "source_id": "paper-primary", "pid": "sec3-p1", "quote": "shear adhesion pressure of 14.7 kPa"},
                    {"id": "E2", "source": "N1", "target": "N3", "rel": "reports_finding", "condition": ">4.0 kV", "source_id": "paper-primary", "pid": "sec3-p2", "quote": "raising DC excitation above 4.0 kV caused localized dielectric breakdown"},
                ],
                "in_source_conflicts": [{"source_id": "paper-primary", "detail": "Voltage window trade-off"}],
            }
            (w / "pack.json").write_text(json.dumps(pack_p1_only), encoding="utf-8")
            run_script("apply_kg_pack.py", ["--corpus", str(w / "corpus.json"), "--pack", str(w / "pack.json"), "--out-draft", str(w / "draft.json")])
            run_script("validate_and_align_kg.py", ["--corpus", str(w / "corpus.json"), "--kg-draft", str(w / "draft.json"), "--out-kg", str(w / "kg.json"), "--out-report", str(w / "val.json")])
            run_script("query_and_export_kg.py", ["--kg", str(w / "kg.json"), "--out-queries", str(w / "q.json"), "--out-graphml", str(w / "kg.graphml"), "--out-md", str(w / "r.md")])
            run_script("build_result_json.py", ["--case-json", str(EXAMPLE_DIR / "inputs" / "case.json"), "--corpus", str(w / "corpus.json"), "--kg", str(w / "kg.json"), "--validation", str(w / "val.json"), "--queries", str(w / "q.json"), "--out", str(w / "res.json")])
            res = json.loads((w / "res.json").read_text(encoding="utf-8"))
            self.assertEqual(res["status"], "partial", "Primary-only graph on 2-paper corpus must downgrade to partial even with >=2 substantive queries")

            # Duplicate node ID in non_merged_boundaries must be rejected
            draft_dup = json.loads((w / "draft.json").read_text(encoding="utf-8"))
            draft_dup["alignment_ledger"]["non_merged_boundaries"] = [
                {
                    "boundary_id": "BND-DUP",
                    "candidate_term": "pad",
                    "kept_separate_node_ids": ["N1", "N1"],
                    "non_merge_reason": "different_sample_or_condition",
                    "comparison_dimension": "test",
                    "boundary_explanation": "Same node listed twice.",
                }
            ]
            (w / "draft_dup.json").write_text(json.dumps(draft_dup), encoding="utf-8")
            rc_dup, _, _ = run_script("validate_and_align_kg.py", ["--corpus", str(w / "corpus.json"), "--kg-draft", str(w / "draft_dup.json"), "--out-kg", str(w / "kg_dup.json"), "--out-report", str(w / "val_dup.json")])
            self.assertNotEqual(rc_dup, 0)

    def test_17_default_queries_run_all_four_and_pack_scalar_string_safe(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            w = Path(td)
            run_script("ingest_corpus.py", ["--input-dir", str(EXAMPLE_DIR / "inputs"), "--case-json", str(EXAMPLE_DIR / "inputs" / "case.json"), "--out", str(w / "corpus.json")])
            run_script("validate_and_align_kg.py", ["--corpus", str(w / "corpus.json"), "--kg-draft", str(EXAMPLE_DIR / "kg_draft_example.json"), "--out-kg", str(w / "kg.json"), "--out-report", str(w / "val.json")])
            run_script("query_and_export_kg.py", ["--kg", str(w / "kg.json"), "--out-queries", str(w / "q.json"), "--out-graphml", str(w / "kg.graphml"), "--out-md", str(w / "r.md")])
            q_res = json.loads((w / "q.json").read_text(encoding="utf-8"))
            self.assertEqual([q["query_id"] for q in q_res["queries"]], ["Q1", "Q2", "Q3", "Q4"])

            # Scalar string aliases in apply_kg_pack must NOT be split into characters ['E', 'A']
            pack_str = {
                "nodes": [
                    {"id": "N1", "name": "Electroadhesion", "type": "method", "aliases": "EA", "source": "paper-primary", "pid": "sec1-p1", "quote": "Electroadhesion (EA) generates normal and shear"}
                ],
                "edges": [],
            }
            (w / "pack_str.json").write_text(json.dumps(pack_str), encoding="utf-8")
            run_script("apply_kg_pack.py", ["--corpus", str(w / "corpus.json"), "--pack", str(w / "pack_str.json"), "--out-draft", str(w / "draft_str.json")])
            draft_str = json.loads((w / "draft_str.json").read_text(encoding="utf-8"))
            self.assertIn("EA", draft_str["nodes"][0]["aliases"])
            self.assertNotIn("E", draft_str["nodes"][0]["aliases"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
