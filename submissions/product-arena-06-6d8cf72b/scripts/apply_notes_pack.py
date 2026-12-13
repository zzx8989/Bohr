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
from pathlib import Path
import subprocess
import tempfile
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from audit_notes import audit_notes, render_audit_md  # noqa: E402
from notes_common import (  # noqa: E402
    NotesDataError,
    atomic_write_bytes,
    atomic_write_text,
    build_anchor_locator_map,
    build_anchor_lookup,
    normalize_str_list,
    normalize_unit_type,
    normalize_ver_status,
    require_dict,
    strict_json_dumps,
    strict_json_read,
)
from render_notes import (  # noqa: E402
    derive_claim_precondition_matrix,
    render_comparable_card_csv,
    render_notes_markdown,
)


def normalize_anchor_list(raw: Any, alias_to_canon: dict[str, str]) -> list[str]:
    items = normalize_str_list(raw)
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


def compile_literature_notes(skeletons: dict[str, Any] | list[dict[str, Any]], pack: dict[str, Any]) -> dict[str, Any]:
    skel_list = [skeletons] if isinstance(skeletons, dict) else list(skeletons)
    if not skel_list:
        raise NotesDataError("EMPTY_SKELETONS", "At least one paper_skeleton.json is required.")
    primary_skel = skel_list[0]
    multi = len(skel_list) > 1

    _anchor_nums, alias_to_canon, _anchor_units, _anchor_comps = build_anchor_lookup(skel_list)
    loc_map = build_anchor_locator_map(skel_list)
    sec_by_id: dict[str, dict[str, Any]] = {}
    for idx, sk in enumerate(skel_list, start=1):
        for s in sk.get("sections") or []:
            if isinstance(s, dict) and s.get("section_id"):
                sid = str(s["section_id"])
                qual_id = f"DOC{idx}:{sid}"
                sec_by_id[qual_id] = s
                if not multi:
                    sec_by_id[sid] = s

    # 1. Paper Metadata (inherit from skeleton(s), allow pack overrides)
    hints = primary_skel.get("metadata_hints") or {}
    p_meta_raw = pack.get("paper_metadata") or pack.get("metadata") or {}
    p_meta = require_dict(p_meta_raw, "paper_metadata", source="notes_pack.paper_metadata") if p_meta_raw else {}
    authors = normalize_str_list(p_meta.get("authors"))

    default_source = (
        primary_skel.get("source_file")
        if not multi
        else ", ".join(str(sk.get("source_file") or "") for sk in skel_list)
    )
    default_title = (
        primary_skel.get("document_title")
        if not multi
        else " | ".join(str(sk.get("document_title") or "") for sk in skel_list)
    )
    paper_metadata = {
        "source_file": p_meta.get("source_file") or default_source,
        "title": p_meta.get("title") or default_title or "Untitled Paper",
        "authors": authors,
        "year": p_meta.get("year") if p_meta.get("year") is not None else hints.get("year"),
        "doi": p_meta.get("doi") if p_meta.get("doi") is not None else hints.get("doi"),
    }

    # 2. Comparable Paper Card
    raw_card_val = pack.get("paper_card") or pack.get("card") or {}
    raw_card = require_dict(raw_card_val, "paper_card", source="notes_pack.paper_card") if raw_card_val else {}

    def _norm_card_item(item: Any, primary_key: str) -> Any:
        if not isinstance(item, dict):
            return item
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
        if item.get("precondition_anchors"):
            out["precondition_anchors"] = normalize_anchor_list(item.get("precondition_anchors"), alias_to_canon)
        if item.get("counterexample_or_limit") or item.get("boundary"):
            out["counterexample_or_limit"] = str(item.get("counterexample_or_limit") or item.get("boundary")).strip()
        if item.get("limit_anchors"):
            out["limit_anchors"] = normalize_anchor_list(item.get("limit_anchors"), alias_to_canon)
        if item.get("metric"):
            out["metric"] = str(item.get("metric")).strip()
        return out

    def _norm_card_list(val: Any, primary_key: str) -> list[Any]:
        if val is None:
            return []
        if isinstance(val, dict):
            return [_norm_card_item(val, primary_key)]
        if isinstance(val, list):
            return [_norm_card_item(x, primary_key) for x in val]
        return [val]

    rq_raw = raw_card.get("research_question")
    research_question = _norm_card_item(rq_raw, "statement") if rq_raw is not None else None

    unrep_out: list[Any] = []
    for u in raw_card.get("unreported_items") or []:
        if not isinstance(u, dict):
            unrep_out.append(u)
            continue
        checked = normalize_anchor_list(u.get("checked_anchors") or u.get("anchors"), alias_to_canon)
        unrep_out.append(
            {
                "field_or_question": str(u.get("field_or_question") or u.get("field") or u.get("question") or "").strip(),
                "status": normalize_ver_status(u.get("status"), default_when_empty="not_reported"),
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

    # 3. Native-Order Section Summaries (preserve malformed rows for explicit audit error instead of silent skip)
    sec_summaries: list[Any] = []
    raw_secs = pack.get("section_summaries") if "section_summaries" in pack else pack.get("sections", [])
    if raw_secs is not None and not isinstance(raw_secs, list):
        raise NotesDataError("INVALID_FIELD_TYPE", "'section_summaries' must be a list.", source="notes_pack.section_summaries")
    for ss in raw_secs or []:
        if not isinstance(ss, dict):
            sec_summaries.append(ss)
            continue
        raw_sid = str(ss.get("section_id") or ss.get("id") or "").strip()
        sid = alias_to_canon.get(raw_sid, raw_sid)
        skel_sec = sec_by_id.get(sid) or sec_by_id.get(raw_sid) or {}
        ancs = normalize_anchor_list(ss.get("anchors") or ss.get("anchor"), alias_to_canon)
        if not ancs and sid in sec_by_id:
            ancs = [sid]
            if skel_sec.get("anchor_start"):
                a_start = str(skel_sec["anchor_start"])
                ancs.append(alias_to_canon.get(a_start, a_start))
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
    knowledge_units: list[Any] = []
    raw_kus = pack.get("knowledge_units") if "knowledge_units" in pack else pack.get("units", [])
    if raw_kus is not None and not isinstance(raw_kus, list):
        raise NotesDataError("INVALID_FIELD_TYPE", "'knowledge_units' must be a list.", source="notes_pack.knowledge_units")
    for idx, ku in enumerate(raw_kus or [], start=1):
        if not isinstance(ku, dict):
            knowledge_units.append(ku)
            continue
        ancs = normalize_anchor_list(ku.get("anchors") or ku.get("anchor"), alias_to_canon)
        knowledge_units.append(
            {
                "unit_id": str(ku.get("unit_id") or ku.get("id") or f"KU-{idx:04d}").strip(),
                "unit_type": normalize_unit_type(ku.get("unit_type") or ku.get("type")),
                "canonical_term": str(ku.get("canonical_term") or ku.get("term") or "").strip(),
                "aliases": normalize_str_list(ku.get("aliases")),
                "definition_or_claim": str(
                    ku.get("definition_or_claim") or ku.get("claim") or ku.get("definition") or ""
                ).strip(),
                "conditions": str(ku.get("conditions") or ku.get("preconditions") or "").strip(),
                "verification_status": normalize_ver_status(ku.get("verification_status") or ku.get("status")),
                "anchors": ancs,
                "locator": str(ku.get("locator") or format_locator_for_anchors(ancs, loc_map)),
            }
        )

    # 5. Optional Task-Specific Q&A Answers & Contract Overrides
    task_answers: list[Any] = []
    raw_ta = pack.get("task_answers") or pack.get("answers") or []
    if raw_ta and not isinstance(raw_ta, list):
        raise NotesDataError("INVALID_FIELD_TYPE", "'task_answers' must be a list.", source="notes_pack.task_answers")
    for qa in raw_ta or []:
        if not isinstance(qa, dict):
            task_answers.append(qa)
            continue
        ancs = normalize_anchor_list(qa.get("anchors") or qa.get("anchor"), alias_to_canon)
        task_answers.append(
            {
                "question": str(qa.get("question") or qa.get("q") or "").strip(),
                "answer": str(qa.get("answer") or qa.get("a") or qa.get("statement") or "").strip(),
                "verification_status": normalize_ver_status(qa.get("verification_status") or qa.get("status")),
                "anchors": ancs,
                "locator": str(qa.get("locator") or format_locator_for_anchors(ancs, loc_map)),
            }
        )

    notes_obj: dict[str, Any] = {
        "schema_version": "1.1",
        "paper_metadata": paper_metadata,
        "paper_card": paper_card,
        "section_summaries": sec_summaries,
        "knowledge_units": knowledge_units,
    }
    if task_answers:
        notes_obj["task_answers"] = task_answers
    if isinstance(pack.get("contract_overrides"), dict) and pack["contract_overrides"]:
        notes_obj["contract_overrides"] = pack["contract_overrides"]
    if multi:
        notes_obj["source_documents"] = [
            {"doc_id": f"DOC{i}", "source_file": sk.get("source_file"), "document_title": sk.get("document_title")}
            for i, sk in enumerate(skel_list, start=1)
        ]

    notes_obj["claim_precondition_matrix"] = derive_claim_precondition_matrix(notes_obj)
    return notes_obj


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Compile compact notes_pack.json into literature_notes.json and optionally run full audit+render+result.json."
    )
    parser.add_argument("--skeleton", nargs="+", required=True, help="Path(s) to paper_skeleton.json.")
    parser.add_argument("--pack", required=True, help="Path to compact notes_pack.json.")
    parser.add_argument("--out-notes", required=True, help="Output path for compiled literature_notes.json.")
    parser.add_argument(
        "--finalize-dir",
        default=None,
        help="If set, atomically runs strict audit + renders MD/JSONL/CSV + builds Harbor result.json in this directory.",
    )
    parser.add_argument("--case-json", default=None, help="Optional path to /input/case.json when using --finalize-dir.")
    parser.add_argument("--overrides-json", default=None, help="Optional JSON overrides forwarded to build_result_json.py.")
    parser.add_argument("--strict", action="store_true", help="Exit 1 when audit error_count > 0 or contract fields remain unfulfilled.")
    args = parser.parse_args()

    try:
        skeletons = [require_dict(strict_json_read(sp), "skeleton", source=sp) for sp in args.skeleton]
        pack = require_dict(strict_json_read(args.pack), "pack", source=args.pack)
        notes = compile_literature_notes(skeletons, pack)
    except NotesDataError as exc:
        print(strict_json_dumps({"status": "error", "error": exc.to_dict()}), file=sys.stderr)
        return 1

    out_notes_p = Path(args.out_notes)
    notes_json_str = strict_json_dumps(notes)
    atomic_write_text(out_notes_p, notes_json_str)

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
        final_notes_p = out_dir / "literature_notes.json"
        audit_json_p = out_dir / "notes_audit.json"
        audit_md_p = out_dir / "notes_audit.md"
        notes_md_p = out_dir / "literature_notes.md"
        jsonl_p = out_dir / "knowledge_units.jsonl"
        csv_p = out_dir / "comparable_card.csv"
        res_p = out_dir / "result.json"

        try:
            audit = audit_notes(notes, skeletons)
            audit_json_str = strict_json_dumps(audit)
            audit_md_str = render_audit_md(audit)
            notes_md_str = render_notes_markdown(notes, skeletons, audit)
            csv_bytes = render_comparable_card_csv(notes, skeletons, audit).encode("utf-8-sig")

            meta = notes.get("paper_metadata") or {}
            loc_map = build_anchor_locator_map(skeletons)
            jsonl_lines = []
            for ku in notes.get("knowledge_units") or []:
                if not isinstance(ku, dict):
                    continue
                locs = [loc_map[a] for a in (ku.get("anchors") or []) if a in loc_map]
                row = {
                    "source_file": meta.get("source_file") or skeletons[0].get("source_file"),
                    "paper_title": meta.get("title") or skeletons[0].get("document_title"),
                    "doi": meta.get("doi"),
                    "locators": locs,
                    **ku,
                }
                jsonl_lines.append(strict_json_dumps(row, indent=None))
            jsonl_str = "\n".join(jsonl_lines) + ("\n" if jsonl_lines else "")
        except NotesDataError as exc:
            print(strict_json_dumps({"status": "error", "error": exc.to_dict()}), file=sys.stderr)
            return 1

        # Stage all rendered outputs before committing atomically
        if out_notes_p.resolve() != final_notes_p.resolve():
            atomic_write_text(final_notes_p, notes_json_str)
        atomic_write_text(audit_json_p, audit_json_str)
        atomic_write_text(audit_md_p, audit_md_str)
        atomic_write_text(notes_md_p, notes_md_str)
        atomic_write_bytes(csv_p, csv_bytes)
        atomic_write_text(jsonl_p, jsonl_str)

        with tempfile.TemporaryDirectory(prefix="notes_finalize_") as td:
            cmd = [
                sys.executable,
                "-B",
                str(SCRIPT_DIR / "build_result_json.py"),
                "--skeleton",
                *[str(Path(sp)) for sp in args.skeleton],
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
            if args.case_json:
                cmd.extend(["--case-json", str(Path(args.case_json))])
            if args.overrides_json:
                cmd.extend(["--overrides-json", str(Path(args.overrides_json))])
            elif isinstance(pack.get("contract_overrides"), dict) and pack["contract_overrides"]:
                ov_p = Path(td) / "overrides.json"
                ov_p.write_text(strict_json_dumps(pack["contract_overrides"]), encoding="utf-8")
                cmd.extend(["--overrides-json", str(ov_p)])

            proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
            if proc.returncode != 0:
                print(proc.stderr or proc.stdout, file=sys.stderr)
                return proc.returncode

        builder_summary = strict_json_read(res_p)
        all_blocking = [f for f in audit["findings"] if f["severity"] == "error"]
        unfulfilled_cf = builder_summary.get("uncertainty", {}).get("unfulfilled_contract_fields") or []
        max_print_err = 25

        summary.update(
            {
                "status": "completed" if (audit["error_count"] == 0 and not unfulfilled_cf and builder_summary.get("status") != "failed") else "needs_revision",
                "result_status": builder_summary.get("status"),
                "audit_status": audit["status"],
                "error_count": audit["error_count"],
                "warning_count": audit["warning_count"],
                "unfulfilled_contract_fields": unfulfilled_cf,
                "metrics": audit["metrics"],
                "blocking_errors": all_blocking[:max_print_err],
                "truncated_blocking_errors": max(0, len(all_blocking) - max_print_err),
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
        print(strict_json_dumps(summary))
        if args.strict and (audit["error_count"] > 0 or bool(unfulfilled_cf)):
            return 1
        return 0

    print(strict_json_dumps(summary))
    return 0


if __name__ == "__main__":
    sys.exit(main())
