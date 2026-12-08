#!/usr/bin/env python3
"""Compile a compact semantic `notes_pack.json` into full `literature_notes.json`
with deterministic metadata inheritance, anchor alias resolution, locator attachment,
and Claim-Precondition-Boundary Matrix assembly.

Supports `--finalize-dir` to run compile -> strict audit -> render (MD/JSONL/CSV) -> Harbor `result.json`
in a single cross-platform atomic command. Uses Python 3.9+ standard library only.
"""

from __future__ import annotations

import sys

sys.dont_write_bytecode = True

import argparse
import json
from pathlib import Path
import subprocess
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from audit_notes import ALLOWED_VERIFICATION_STATUSES, audit_notes, build_anchor_lookup, render_audit_md  # noqa: E402
from render_notes import (  # noqa: E402
    build_anchor_locator_map,
    derive_claim_precondition_matrix,
    render_comparable_card_csv,
    render_notes_markdown,
)

UNIT_TYPE_ALIAS_MAP: dict[str, str] = {
    "concept": "concept",
    "term": "concept",
    "definition": "concept",
    "variable": "variable",
    "parameter": "variable",
    "metric": "metric",
    "method": "method",
    "model": "method",
    "algorithm": "method",
    "finding": "finding",
    "result": "finding",
    "conclusion": "finding",
    "claim": "finding",
    "limitation": "limitation",
    "boundary": "limitation",
    "failure": "limitation",
    "dataset": "dataset",
    "material": "material",
    "specimen": "material",
}


def normalize_anchor_list(raw: Any, alias_to_canon: dict[str, str]) -> list[str]:
    if isinstance(raw, str):
        items = [x.strip() for x in raw.split(",") if x.strip()]
    elif isinstance(raw, list):
        items = [str(x).strip() for x in raw if str(x).strip()]
    else:
        items = []
    out: list[str] = []
    for a in items:
        canon = alias_to_canon.get(a, a)
        if canon not in out:
            out.append(canon)
    return out


def format_locator_for_anchors(anchors: list[str], loc_map: dict[str, str]) -> str:
    locs: list[str] = []
    for a in anchors:
        lv = loc_map.get(a)
        if lv and lv not in locs:
            locs.append(lv)
    return "; ".join(locs[:4])


def normalize_ver_status(raw: Any, default: str = "machine_verified") -> str:
    s = str(raw or "").strip().lower()
    if s in ALLOWED_VERIFICATION_STATUSES:
        return s
    if s in {"manual", "manual_check", "needs_check", "uncertain", "ambiguous"}:
        return "needs_manual_check"
    if s in {"unreported", "unreported_in_source", "missing", "na", "n/a"}:
        return "not_reported"
    return default


def normalize_unit_type(raw: Any) -> str:
    s = str(raw or "").strip().lower().replace("-", "_").replace(" ", "_")
    return UNIT_TYPE_ALIAS_MAP.get(s, s or "finding")


def normalize_aliases(raw: Any) -> list[str]:
    if isinstance(raw, str):
        return [x.strip() for x in raw.split(",") if x.strip()]
    if isinstance(raw, list):
        return [str(x).strip() for x in raw if str(x).strip()]
    return []


def compile_literature_notes(skeleton: dict[str, Any], pack: dict[str, Any]) -> dict[str, Any]:
    _anchor_nums, alias_to_canon = build_anchor_lookup(skeleton)
    loc_map = build_anchor_locator_map(skeleton)
    sec_by_id = {s["section_id"]: s for s in (skeleton.get("sections") or []) if s.get("section_id")}

    # 1. Paper Metadata (inherit from skeleton, allow pack overrides)
    hints = skeleton.get("metadata_hints") or {}
    p_meta = pack.get("paper_metadata") or pack.get("metadata") or {}
    authors = p_meta.get("authors")
    if isinstance(authors, str):
        authors = [x.strip() for x in authors.split(",") if x.strip()]
    elif not isinstance(authors, list):
        authors = []
    paper_metadata = {
        "source_file": p_meta.get("source_file") or skeleton.get("source_file"),
        "title": p_meta.get("title") or skeleton.get("document_title") or "Untitled Paper",
        "authors": authors,
        "year": p_meta.get("year") if p_meta.get("year") is not None else hints.get("year"),
        "doi": p_meta.get("doi") if p_meta.get("doi") is not None else hints.get("doi"),
    }

    # 2. Comparable Paper Card
    raw_card = pack.get("paper_card") or pack.get("card") or {}

    def _norm_card_item(item: Any, primary_key: str) -> dict[str, Any]:
        if isinstance(item, str):
            item = {primary_key: item}
        if not isinstance(item, dict):
            return {primary_key: str(item), "verification_status": "machine_verified", "anchors": [], "locator": ""}
        ancs = normalize_anchor_list(item.get("anchors") or item.get("anchor"), alias_to_canon)
        txt = str(
            item.get(primary_key)
            or item.get("statement")
            or item.get("text")
            or item.get("summary")
            or item.get("precondition")
            or item.get("limitation")
            or ""
        ).strip()
        out: dict[str, Any] = {
            primary_key: txt,
            "verification_status": normalize_ver_status(item.get("verification_status") or item.get("status")),
            "anchors": ancs,
            "locator": str(item.get("locator") or format_locator_for_anchors(ancs, loc_map)),
        }
        if item.get("preconditions") or item.get("conditions"):
            out["preconditions"] = str(item.get("preconditions") or item.get("conditions")).strip()
        if item.get("counterexample_or_limit") or item.get("boundary"):
            out["counterexample_or_limit"] = str(item.get("counterexample_or_limit") or item.get("boundary")).strip()
        if item.get("metric"):
            out["metric"] = str(item.get("metric")).strip()
        return out

    def _norm_card_list(val: Any, primary_key: str) -> list[dict[str, Any]]:
        if val is None:
            return []
        if isinstance(val, dict):
            return [_norm_card_item(val, primary_key)]
        if isinstance(val, list):
            return [_norm_card_item(x, primary_key) for x in val]
        return [_norm_card_item(val, primary_key)]

    rq_raw = raw_card.get("research_question")
    research_question = _norm_card_item(rq_raw, "statement") if rq_raw else None

    unrep_out: list[dict[str, Any]] = []
    for u in raw_card.get("unreported_items") or []:
        if isinstance(u, str):
            unrep_out.append(
                {
                    "field_or_question": u,
                    "status": "not_reported",
                    "reason": "Not reported in source text.",
                    "checked_anchors": [],
                }
            )
        elif isinstance(u, dict):
            checked = normalize_anchor_list(u.get("checked_anchors") or u.get("anchors"), alias_to_canon)
            unrep_out.append(
                {
                    "field_or_question": str(u.get("field_or_question") or u.get("field") or u.get("question") or "").strip(),
                    "status": normalize_ver_status(u.get("status"), default="not_reported"),
                    "reason": str(u.get("reason") or u.get("note") or "Not reported in source material.").strip(),
                    "checked_anchors": checked,
                }
            )

    paper_card: dict[str, Any] = {
        "research_question": research_question,
        "data_or_specimens": _norm_card_list(raw_card.get("data_or_specimens") or raw_card.get("data"), "statement"),
        "method_and_setup": _norm_card_list(raw_card.get("method_and_setup") or raw_card.get("method"), "statement"),
        "validity_preconditions": _norm_card_list(
            raw_card.get("validity_preconditions") or raw_card.get("preconditions"), "precondition"
        ),
        "key_quantitative_findings": _norm_card_list(
            raw_card.get("key_quantitative_findings") or raw_card.get("findings"), "statement"
        ),
        "concrete_limitations": _norm_card_list(
            raw_card.get("concrete_limitations") or raw_card.get("limitations"), "limitation"
        ),
        "unreported_items": unrep_out,
    }

    # 3. Native-Order Section Summaries (auto-fill exact title & locator from paper_skeleton.json)
    sec_summaries: list[dict[str, Any]] = []
    for ss in pack.get("section_summaries") or pack.get("sections") or []:
        if not isinstance(ss, dict):
            continue
        sid = str(ss.get("section_id") or ss.get("id") or "").strip()
        skel_sec = sec_by_id.get(sid) or {}
        ancs = normalize_anchor_list(ss.get("anchors") or ss.get("anchor"), alias_to_canon)
        if not ancs and sid in sec_by_id:
            ancs = [sid]
            if skel_sec.get("anchor_start"):
                ancs.append(skel_sec["anchor_start"])
        sec_title = str(ss.get("section_title") or skel_sec.get("title") or sid).strip()
        sec_summaries.append(
            {
                "section_id": sid,
                "section_title": sec_title,
                "argument_role": str(ss.get("argument_role") or ss.get("role") or "").strip(),
                "summary": str(ss.get("summary") or ss.get("text") or "").strip(),
                "transition_to_next": str(ss.get("transition_to_next") or ss.get("next") or "").strip(),
                "anchors": ancs,
                "locator": str(ss.get("locator") or skel_sec.get("locator") or format_locator_for_anchors(ancs, loc_map)),
            }
        )

    # 4. Searchable Knowledge Units
    knowledge_units: list[dict[str, Any]] = []
    for idx, ku in enumerate(pack.get("knowledge_units") or pack.get("units") or [], start=1):
        if not isinstance(ku, dict):
            continue
        ancs = normalize_anchor_list(ku.get("anchors") or ku.get("anchor"), alias_to_canon)
        knowledge_units.append(
            {
                "unit_id": str(ku.get("unit_id") or ku.get("id") or f"KU-{idx:04d}").strip(),
                "unit_type": normalize_unit_type(ku.get("unit_type") or ku.get("type")),
                "canonical_term": str(ku.get("canonical_term") or ku.get("term") or "").strip(),
                "aliases": normalize_aliases(ku.get("aliases")),
                "definition_or_claim": str(
                    ku.get("definition_or_claim") or ku.get("claim") or ku.get("definition") or ""
                ).strip(),
                "conditions": str(ku.get("conditions") or ku.get("preconditions") or "").strip(),
                "verification_status": normalize_ver_status(ku.get("verification_status") or ku.get("status")),
                "anchors": ancs,
                "locator": str(ku.get("locator") or format_locator_for_anchors(ancs, loc_map)),
            }
        )

    notes_obj: dict[str, Any] = {
        "schema_version": "1.1",
        "paper_metadata": paper_metadata,
        "paper_card": paper_card,
        "section_summaries": sec_summaries,
        "knowledge_units": knowledge_units,
    }
    # 5. Claim-Precondition-Boundary Matrix
    notes_obj["claim_precondition_matrix"] = derive_claim_precondition_matrix(notes_obj)
    return notes_obj


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Compile compact notes_pack.json into literature_notes.json and optionally run full audit+render+result.json."
    )
    parser.add_argument("--skeleton", required=True, help="Path to paper_skeleton.json.")
    parser.add_argument("--pack", required=True, help="Path to compact notes_pack.json.")
    parser.add_argument("--out-notes", required=True, help="Output path for compiled literature_notes.json.")
    parser.add_argument(
        "--finalize-dir",
        default=None,
        help="If set, atomically runs strict audit + renders MD/JSONL/CSV + builds Harbor result.json in this directory.",
    )
    parser.add_argument("--case-json", default=None, help="Optional path to /input/case.json when using --finalize-dir.")
    parser.add_argument("--strict", action="store_true", help="Exit 1 when audit error_count > 0.")
    args = parser.parse_args()

    skeleton = json.loads(Path(args.skeleton).read_text(encoding="utf-8-sig"))
    pack = json.loads(Path(args.pack).read_text(encoding="utf-8-sig"))
    notes = compile_literature_notes(skeleton, pack)

    out_notes_p = Path(args.out_notes)
    out_notes_p.parent.mkdir(parents=True, exist_ok=True)
    out_notes_p.write_text(json.dumps(notes, ensure_ascii=False, indent=2), encoding="utf-8")

    summary: dict[str, Any] = {
        "status": "compiled",
        "out_notes": out_notes_p.as_posix(),
        "section_summaries": len(notes["section_summaries"]),
        "knowledge_units": len(notes["knowledge_units"]),
        "claim_precondition_matrix_rows": len(notes["claim_precondition_matrix"]),
    }

    if args.finalize_dir:
        out_dir = Path(args.finalize_dir)
        out_dir.mkdir(parents=True, exist_ok=True)

        # Mirror literature_notes.json inside finalize_dir if written elsewhere
        final_notes_p = out_dir / "literature_notes.json"
        if out_notes_p.resolve() != final_notes_p.resolve():
            final_notes_p.write_text(json.dumps(notes, ensure_ascii=False, indent=2), encoding="utf-8")

        audit = audit_notes(notes, skeleton)
        audit_json_p = out_dir / "notes_audit.json"
        audit_md_p = out_dir / "notes_audit.md"
        audit_json_p.write_text(json.dumps(audit, ensure_ascii=False, indent=2), encoding="utf-8")
        audit_md_p.write_text(render_audit_md(audit), encoding="utf-8")

        notes_md_p = out_dir / "literature_notes.md"
        jsonl_p = out_dir / "knowledge_units.jsonl"
        csv_p = out_dir / "comparable_card.csv"
        notes_md_p.write_text(render_notes_markdown(notes, skeleton, audit), encoding="utf-8")
        csv_p.write_bytes(render_comparable_card_csv(notes, skeleton, audit).encode("utf-8-sig"))

        meta = notes.get("paper_metadata") or {}
        loc_map = build_anchor_locator_map(skeleton)
        jsonl_lines = []
        for ku in notes.get("knowledge_units") or []:
            locs = [loc_map[a] for a in (ku.get("anchors") or []) if a in loc_map]
            row = {
                "source_file": meta.get("source_file") or skeleton.get("source_file"),
                "paper_title": meta.get("title") or skeleton.get("document_title"),
                "doi": meta.get("doi"),
                "locators": locs,
                **ku,
            }
            jsonl_lines.append(json.dumps(row, ensure_ascii=False))
        jsonl_p.write_text("\n".join(jsonl_lines) + ("\n" if jsonl_lines else ""), encoding="utf-8")

        res_p = out_dir / "result.json"
        cmd = [
            sys.executable,
            "-B",
            str(SCRIPT_DIR / "build_result_json.py"),
            "--skeleton",
            str(Path(args.skeleton)),
            "--notes",
            str(final_notes_p),
            "--audit",
            str(audit_json_p),
            "--notes-md",
            str(notes_md_p),
            "--jsonl",
            str(jsonl_p),
            "--csv",
            str(csv_p),
            "--audit-md",
            str(audit_md_p),
            "--out",
            str(res_p),
        ]
        if args.case_json and Path(args.case_json).exists():
            cmd.extend(["--case-json", str(Path(args.case_json))])
        proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8")
        if proc.returncode != 0:
            print(proc.stderr or proc.stdout, file=sys.stderr)
            return proc.returncode

        summary.update(
            {
                "status": "completed" if audit["error_count"] == 0 else "needs_revision",
                "audit_status": audit["status"],
                "error_count": audit["error_count"],
                "warning_count": audit["warning_count"],
                "metrics": audit["metrics"],
                "blocking_errors": [f for f in audit["findings"] if f["severity"] == "error"],
                "outputs": {
                    "literature_notes_json": final_notes_p.as_posix(),
                    "literature_notes_md": notes_md_p.as_posix(),
                    "knowledge_units_jsonl": jsonl_p.as_posix(),
                    "comparable_card_csv": csv_p.as_posix(),
                    "notes_audit_json": audit_json_p.as_posix(),
                    "notes_audit_md": audit_md_p.as_posix(),
                    "result_json": res_p.as_posix(),
                },
            }
        )
        print(json.dumps(summary, ensure_ascii=False, indent=2))
        if args.strict and audit["error_count"] > 0:
            return 1
        return 0

    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
