#!/usr/bin/env python3
"""Compile a compact sparse `edit_pack.json` into a full `polish_ledger.json`,
and optionally execute the full audit -> render -> Harbor `result.json` closed loop in one command.

Untouched sentences are deterministically preserved byte-for-byte (`action: "unchanged"`),
eliminating 70%+ JSON boilerplate and preventing accidental edits to clean prose.
Uses Python 3.9+ standard library only.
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

from audit_polish_fidelity import (  # noqa: E402
    ALLOWED_EDIT_TYPES,
    audit_polish,
    compute_minimal_edit_metrics,
    render_audit_markdown,
)
from render_polished_outputs import (  # noqa: E402
    reconstruct_manuscript,
    render_confirmation_list,
    render_sentence_edit_ledger,
    render_terminology_sheet,
)

EDIT_TYPE_ALIAS_MAP: dict[str, str] = {
    "grammar": "grammar_syntax",
    "syntax": "grammar_syntax",
    "grammar_syntax": "grammar_syntax",
    "terminology": "terminology_consistency",
    "term": "terminology_consistency",
    "acronym": "terminology_consistency",
    "consistency": "terminology_consistency",
    "terminology_consistency": "terminology_consistency",
    "register": "academic_register",
    "tone": "academic_register",
    "hedging": "academic_register",
    "academic_tone": "academic_register",
    "academic_register": "academic_register",
    "clarity": "minimal_edit_clarity",
    "minimal_edit": "minimal_edit_clarity",
    "conciseness": "minimal_edit_clarity",
    "minimal_edit_clarity": "minimal_edit_clarity",
    "chinglish": "chinglish_idiomaticity",
    "idiomaticity": "chinglish_idiomaticity",
    "expression": "chinglish_idiomaticity",
    "chinglish_idiomaticity": "chinglish_idiomaticity",
    "punctuation": "punctuation_formatting",
    "formatting": "punctuation_formatting",
    "whitespace": "punctuation_formatting",
    "punctuation_formatting": "punctuation_formatting",
}


def normalize_edit_types(raw_types: Any) -> list[str]:
    if isinstance(raw_types, str):
        raw_list = [x.strip() for x in raw_types.split(",") if x.strip()]
    elif isinstance(raw_types, list):
        raw_list = [str(x).strip() for x in raw_types if str(x).strip()]
    else:
        raw_list = []

    out: list[str] = []
    for item in raw_list:
        key = item.lower().replace("-", "_").replace(" ", "_")
        mapped = EDIT_TYPE_ALIAS_MAP.get(key, item)
        if mapped not in out:
            out.append(mapped)
    return out


def extract_pack_edits(pack: dict[str, Any]) -> dict[str, dict[str, Any]]:
    raw = pack.get("edits")
    if raw is None:
        raw = pack.get("entries")
    if raw is None:
        raw = pack.get("sentences")
    if raw is None:
        raw = []

    edits_by_id: dict[str, dict[str, Any]] = {}
    if isinstance(raw, dict):
        for sid, val in raw.items():
            sid_s = str(sid).strip()
            if isinstance(val, str):
                edits_by_id[sid_s] = {"sentence_id": sid_s, "polished": val}
            elif isinstance(val, dict):
                rec = dict(val)
                rec.setdefault("sentence_id", sid_s)
                edits_by_id[sid_s] = rec
    elif isinstance(raw, list):
        for item in raw:
            if not isinstance(item, dict):
                continue
            sid = str(item.get("sentence_id") or item.get("id") or item.get("sid") or "").strip()
            if sid:
                edits_by_id[sid] = item
    return edits_by_id


def merge_glossary(base_glossary: dict[str, Any] | None, pack: dict[str, Any]) -> dict[str, Any] | None:
    terms: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()
    for src_obj in (base_glossary or {}, pack):
        raw_terms = src_obj.get("terms") or src_obj.get("locked_terms") or []
        if not isinstance(raw_terms, list):
            continue
        for t in raw_terms:
            if not isinstance(t, dict):
                continue
            s_key = str(t.get("source") or t.get("en") or "").strip().lower()
            l_key = str(t.get("locked_term") or t.get("zh_locked") or t.get("locked") or "").strip().lower()
            if not s_key or not l_key:
                continue
            if (s_key, l_key) not in seen:
                seen.add((s_key, l_key))
                terms.append(t)
    if not terms:
        return base_glossary
    return {"terms": terms}


def compile_polish_ledger(
    profile: dict[str, Any],
    pack: dict[str, Any],
) -> tuple[dict[str, Any], list[str]]:
    prof_sents = profile.get("sentences") or []
    valid_ids = {s["sentence_id"] for s in prof_sents}
    edits_by_id = extract_pack_edits(pack)

    unknown_ids = sorted(sid for sid in edits_by_id if sid not in valid_ids)
    entries: list[dict[str, Any]] = []
    modified_cnt = 0
    flagged_cnt = 0

    for sent in prof_sents:
        sid = sent["sentence_id"]
        orig = str(sent["original"])
        patch = edits_by_id.get(sid)

        if not patch:
            entries.append(
                {
                    "sentence_id": sid,
                    "section": sent["section"],
                    "action": "unchanged",
                    "original": orig,
                    "polished": orig,
                    "edit_ratio": 0.0,
                    "inline_diff": "",
                    "edit_types": [],
                    "rationale": "",
                    "requires_author_confirmation": False,
                    "author_confirmation_note": "",
                }
            )
            continue

        pol_val = patch.get("polished")
        if pol_val is None:
            pol_val = patch.get("revised")
        if pol_val is None:
            pol_val = patch.get("text")
        pol = orig if pol_val is None else str(pol_val)

        explicit_action = str(patch.get("action") or "").strip().lower()
        is_changed = pol.strip() != orig.strip()
        action = "modified" if (is_changed or explicit_action == "modified") else "unchanged"

        etypes = normalize_edit_types(patch.get("edit_types") or patch.get("types") or patch.get("edit_type"))
        rationale = str(patch.get("rationale") or patch.get("reason") or "").strip()
        req_conf = bool(patch.get("requires_author_confirmation") or patch.get("confirm") or False)
        conf_note = str(patch.get("author_confirmation_note") or patch.get("confirm_note") or "").strip()
        if req_conf:
            flagged_cnt += 1

        diff_m = compute_minimal_edit_metrics(orig, pol) if is_changed else {"edit_ratio": 0.0, "inline_diff": ""}
        if action == "modified":
            modified_cnt += 1

        rec: dict[str, Any] = {
            "sentence_id": sid,
            "section": sent["section"],
            "action": action,
            "original": orig,
            "polished": pol,
            "edit_ratio": diff_m["edit_ratio"],
            "inline_diff": diff_m["inline_diff"],
            "edit_types": etypes if action == "modified" else [],
            "rationale": rationale,
            "requires_author_confirmation": req_conf,
            "author_confirmation_note": conf_note,
        }
        if patch.get("allow_structural_rewrite"):
            rec["allow_structural_rewrite"] = True
        entries.append(rec)

    ledger = {
        "schema_version": "academic-polish-ledger/v2",
        "manuscript_source": profile.get("source_file"),
        "target_register": pack.get("target_register") or profile.get("target_register") or "journal_paper",
        "language": profile.get("language"),
        "global_notes": str(
            pack.get("global_notes")
            or f"Compiled from sparse edit_pack ({modified_cnt}/{len(entries)} sentences modified, {flagged_cnt} flagged for confirmation)."
        ),
        "entries": entries,
    }
    return ledger, unknown_ids


def default_polished_filename(profile: dict[str, Any]) -> str:
    fmt = str(profile.get("format") or "").lower()
    src = str(profile.get("source_file") or "")
    if fmt == "latex" or src.lower().endswith(".tex"):
        return "polished_manuscript.tex"
    if fmt == "plain_text" and src.lower().endswith(".txt"):
        return "polished_manuscript.txt"
    return "polished_manuscript.md"


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Compile sparse edit_pack.json into polish_ledger.json and optionally run full audit+render+result.json."
    )
    parser.add_argument("--profile", required=True, help="Path to manuscript_profile.json.")
    parser.add_argument("--pack", required=True, help="Path to compact sparse edit_pack.json.")
    parser.add_argument("--glossary", default=None, help="Optional path to external glossary.json.")
    parser.add_argument("--out-ledger", required=True, help="Output path for compiled polish_ledger.json.")
    parser.add_argument("--out-glossary", default=None, help="Optional output path for merged glossary.json.")
    parser.add_argument(
        "--finalize-dir",
        default=None,
        help="If set, atomically runs audit + renders all outputs + writes result.json under this output directory.",
    )
    parser.add_argument(
        "--out-manuscript",
        default=None,
        help="Optional explicit output path for polished manuscript when using --finalize-dir.",
    )
    parser.add_argument("--case-json", default=None, help="Optional path to /input/case.json when using --finalize-dir.")
    parser.add_argument("--work-audit-json", default=None, help="Optional path for polish_audit.json (defaults into finalize-dir).")
    parser.add_argument("--strict", action="store_true", help="Return exit code 1 if unknown IDs or audit error_count > 0.")
    args = parser.parse_args()

    profile = json.loads(Path(args.profile).read_text(encoding="utf-8-sig"))
    pack = json.loads(Path(args.pack).read_text(encoding="utf-8-sig"))
    ext_glossary = (
        json.loads(Path(args.glossary).read_text(encoding="utf-8-sig"))
        if args.glossary and Path(args.glossary).exists()
        else None
    )
    merged_glossary = merge_glossary(ext_glossary, pack)

    ledger, unknown_ids = compile_polish_ledger(profile, pack)
    if unknown_ids:
        valid_sample = [s["sentence_id"] for s in (profile.get("sentences") or [])[:12]]
        print(
            json.dumps(
                {
                    "status": "error",
                    "error": "UNKNOWN_SENTENCE_IDS_IN_EDIT_PACK",
                    "unknown_sentence_ids": unknown_ids,
                    "valid_sentence_id_sample": valid_sample,
                },
                ensure_ascii=False,
                indent=2,
            ),
            file=sys.stderr,
        )
        return 1

    out_ledger_p = Path(args.out_ledger)
    out_ledger_p.parent.mkdir(parents=True, exist_ok=True)
    out_ledger_p.write_text(json.dumps(ledger, ensure_ascii=False, indent=2), encoding="utf-8")

    if args.out_glossary and merged_glossary:
        og = Path(args.out_glossary)
        og.parent.mkdir(parents=True, exist_ok=True)
        og.write_text(json.dumps(merged_glossary, ensure_ascii=False, indent=2), encoding="utf-8")

    summary: dict[str, Any] = {
        "status": "compiled",
        "out_ledger": out_ledger_p.as_posix(),
        "total_sentences": len(ledger["entries"]),
        "modified_sentences": sum(1 for e in ledger["entries"] if e["action"] == "modified"),
        "unchanged_sentences": sum(1 for e in ledger["entries"] if e["action"] == "unchanged"),
        "allowed_edit_types": sorted(ALLOWED_EDIT_TYPES),
    }

    if args.finalize_dir:
        out_dir = Path(args.finalize_dir)
        out_dir.mkdir(parents=True, exist_ok=True)

        audit = audit_polish(profile, ledger, glossary=merged_glossary)
        audit_json_p = Path(args.work_audit_json) if args.work_audit_json else (out_dir / "polish_audit.json")
        audit_md_p = out_dir / "polish_audit.md"
        audit_json_p.parent.mkdir(parents=True, exist_ok=True)
        audit_json_p.write_text(json.dumps(audit, ensure_ascii=False, indent=2), encoding="utf-8")
        # Also mirror polish_audit.json into finalize_dir if work_audit_json was elsewhere
        if audit_json_p.resolve() != (out_dir / "polish_audit.json").resolve():
            (out_dir / "polish_audit.json").write_text(json.dumps(audit, ensure_ascii=False, indent=2), encoding="utf-8")
        audit_md_p.write_text(render_audit_markdown(audit), encoding="utf-8")

        ms_p = Path(args.out_manuscript) if args.out_manuscript else (out_dir / default_polished_filename(profile))
        ledger_md_p = out_dir / "sentence_edit_ledger.md"
        term_md_p = out_dir / "terminology_sheet.md"
        confirm_md_p = out_dir / "author_confirmation_list.md"

        ms_p.parent.mkdir(parents=True, exist_ok=True)
        ms_p.write_text(reconstruct_manuscript(profile, ledger), encoding="utf-8")
        ledger_md_p.write_text(render_sentence_edit_ledger(ledger, audit), encoding="utf-8")
        term_md_p.write_text(render_terminology_sheet(profile, merged_glossary, audit), encoding="utf-8")
        confirm_md_p.write_text(render_confirmation_list(ledger, audit), encoding="utf-8")

        # Build Harbor result.json via build_result_json.py
        res_p = out_dir / "result.json"
        cmd = [
            sys.executable,
            "-B",
            str(SCRIPT_DIR / "build_result_json.py"),
            "--profile",
            str(Path(args.profile)),
            "--ledger",
            str(out_ledger_p),
            "--audit",
            str(out_dir / "polish_audit.json"),
            "--manuscript",
            str(ms_p),
            "--ledger-md",
            str(ledger_md_p),
            "--term-md",
            str(term_md_p),
            "--confirm-md",
            str(confirm_md_p),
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
                "before_after_diagnostics": audit.get("before_after_diagnostics"),
                "blocking_errors": [f for f in audit["findings"] if f["severity"] == "error"],
                "outputs": {
                    "polished_manuscript": ms_p.as_posix(),
                    "sentence_edit_ledger_md": ledger_md_p.as_posix(),
                    "terminology_sheet_md": term_md_p.as_posix(),
                    "author_confirmation_list_md": confirm_md_p.as_posix(),
                    "polish_audit_md": audit_md_p.as_posix(),
                    "polish_audit_json": (out_dir / "polish_audit.json").as_posix(),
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
