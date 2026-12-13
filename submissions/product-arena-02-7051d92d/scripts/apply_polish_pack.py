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
import os
from pathlib import Path
import subprocess
import tempfile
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
    write_utf8_exact,
)


def _emit_error(code: str, detail: str, **extra: Any) -> int:
    payload: dict[str, Any] = {"status": "error", "error": code, "detail": detail}
    payload.update(extra)
    print(json.dumps(payload, ensure_ascii=False, indent=2), file=sys.stderr)
    return 2


def _load_json_strict(path_str: str, label: str) -> dict[str, Any]:
    p = Path(path_str)
    if not p.exists():
        raise ValueError(f"Missing {label} file: {path_str}")
    if p.is_dir():
        raise ValueError(f"Expected JSON file for {label}, got directory: {path_str}")
    try:
        obj = json.loads(p.read_text(encoding="utf-8-sig"))
    except json.JSONDecodeError as exc:
        raise ValueError(f"Malformed JSON in {label} ({path_str}): {exc}") from exc
    if not isinstance(obj, dict):
        raise ValueError(f"Expected JSON object in {label} ({path_str}), got {type(obj).__name__}")
    return obj


def publish_atomically(file_writes: list[tuple[Path, bytes]]) -> None:
    """Write all artifacts via same-directory exclusive temp files with strict per-target rollback."""
    for target_p, _ in file_writes:
        if target_p.exists() and target_p.is_dir():
            raise OSError(f"Target path is an existing directory: {target_p.as_posix()}")

    staged_tmps: list[tuple[Path, Path]] = []
    backups: dict[Path, Path | None] = {}
    replaced_targets: list[Path] = []
    rollback_errors: list[str] = []
    try:
        # Step 1: stage all temp files in each target's own directory (same volume)
        for target_p, data in file_writes:
            target_p.parent.mkdir(parents=True, exist_ok=True)
            with tempfile.NamedTemporaryFile(
                mode="wb",
                dir=str(target_p.parent),
                prefix=f".{target_p.name}.",
                suffix=".tmp",
                delete=False,
            ) as tf:
                tf.write(data)
                tmp_path = Path(tf.name)
            staged_tmps.append((target_p, tmp_path))

        # Step 2: back up pre-existing targets
        for target_p, _ in staged_tmps:
            if target_p.exists():
                with tempfile.NamedTemporaryFile(
                    mode="wb",
                    dir=str(target_p.parent),
                    prefix=f".{target_p.name}.",
                    suffix=".bak",
                    delete=False,
                ) as bf:
                    bf.write(target_p.read_bytes())
                    bak_path = Path(bf.name)
                backups[target_p] = bak_path
            else:
                backups[target_p] = None

        # Step 3: atomically replace all targets (`result.json` last)
        for target_p, tmp_path in staged_tmps:
            os.replace(tmp_path, target_p)
            replaced_targets.append(target_p)
    except Exception as orig_exc:
        # Roll back ONLY targets that were actually replaced; preserve backup if restore fails
        for target_p in reversed(replaced_targets):
            bak_path = backups.get(target_p)
            try:
                if bak_path is not None and bak_path.exists():
                    os.replace(bak_path, target_p)
                elif bak_path is None and target_p.exists() and not target_p.is_dir():
                    target_p.unlink()
            except OSError as rb_exc:
                rollback_errors.append(
                    f"{target_p.as_posix()}: restore failed ({rb_exc})"
                    + (f" [backup preserved at {bak_path.as_posix()}]" if bak_path else "")
                )
        if rollback_errors:
            raise OSError(f"{orig_exc}; ROLLBACK_INCOMPLETE: {'; '.join(rollback_errors)}") from orig_exc
        raise
    finally:
        for _, tmp_path in staged_tmps:
            if tmp_path.exists():
                try:
                    tmp_path.unlink()
                except OSError:
                    pass
        # Only delete backups that were NOT kept due to rollback failure
        failed_bak_paths = {backups.get(t) for t in replaced_targets if rollback_errors}
        for target_p, bak_path in backups.items():
            if bak_path is not None and bak_path not in failed_bak_paths and bak_path.exists():
                try:
                    bak_path.unlink()
                except OSError:
                    pass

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
    parser.add_argument("--overrides-json", default=None, help="Optional path to contract overrides JSON forwarded to build_result_json.py.")
    parser.add_argument("--work-audit-json", default=None, help="Optional path for polish_audit.json (defaults into finalize-dir).")
    parser.add_argument("--strict", action="store_true", help="Return exit code 1 if unknown IDs or audit error_count > 0.")
    args = parser.parse_args()

    try:
        profile = _load_json_strict(args.profile, "profile")
        pack = _load_json_strict(args.pack, "pack")
        ext_glossary = _load_json_strict(args.glossary, "glossary") if args.glossary else None
        if args.case_json:
            _load_json_strict(args.case_json, "case-json")
        if args.overrides_json:
            _load_json_strict(args.overrides_json, "overrides-json")
    except ValueError as exc:
        return _emit_error("INVALID_INPUT_JSON", str(exc))

    # Pre-write full input/output path collision check (before touching ANY file on disk)
    input_paths: dict[str, Path] = {
        "profile": Path(args.profile).resolve(),
        "pack": Path(args.pack).resolve(),
    }
    src_file_str = str(profile.get("source_file") or "").strip()
    if src_file_str:
        input_paths["source_file"] = Path(src_file_str).resolve()
    if args.glossary:
        input_paths["glossary"] = Path(args.glossary).resolve()
    if args.case_json:
        input_paths["case_json"] = Path(args.case_json).resolve()
    if args.overrides_json:
        input_paths["overrides_json"] = Path(args.overrides_json).resolve()

    out_ledger_p = Path(args.out_ledger)
    planned_outputs: list[tuple[str, Path]] = [("out_ledger", out_ledger_p.resolve())]
    if args.out_glossary:
        planned_outputs.append(("out_glossary", Path(args.out_glossary).resolve()))

    if args.finalize_dir:
        out_dir = Path(args.finalize_dir)
        audit_json_p = Path(args.work_audit_json) if args.work_audit_json else (out_dir / "polish_audit.json")
        audit_md_p = out_dir / "polish_audit.md"
        ms_p = Path(args.out_manuscript) if args.out_manuscript else (out_dir / default_polished_filename(profile))
        ledger_md_p = out_dir / "sentence_edit_ledger.md"
        term_md_p = out_dir / "terminology_sheet.md"
        confirm_md_p = out_dir / "author_confirmation_list.md"
        res_p = out_dir / "result.json"
        planned_outputs.extend(
            [
                ("polished_manuscript", ms_p.resolve()),
                ("sentence_edit_ledger_md", ledger_md_p.resolve()),
                ("terminology_sheet_md", term_md_p.resolve()),
                ("author_confirmation_list_md", confirm_md_p.resolve()),
                ("polish_audit_md", audit_md_p.resolve()),
                ("polish_audit_json", (out_dir / "polish_audit.json").resolve()),
                ("result_json", res_p.resolve()),
            ]
        )
        if audit_json_p.resolve() != (out_dir / "polish_audit.json").resolve():
            planned_outputs.append(("work_audit_json", audit_json_p.resolve()))

    for out_label, out_res in planned_outputs:
        for in_label, in_res in input_paths.items():
            if out_res == in_res:
                return _emit_error(
                    "OUTPUT_PATH_COLLISION",
                    f"Planned output '{out_label}' ({out_res.as_posix()}) collides with input '{in_label}' ({in_res.as_posix()}).",
                )
    seen_out: dict[Path, str] = {}
    for out_label, out_res in planned_outputs:
        if out_res in seen_out:
            return _emit_error(
                "OUTPUT_PATH_COLLISION",
                f"Planned output '{out_label}' collides with '{seen_out[out_res]}' at {out_res.as_posix()}.",
            )
        seen_out[out_res] = out_label

    merged_glossary = merge_glossary(ext_glossary, pack)

    ledger, unknown_ids = compile_polish_ledger(profile, pack)
    if unknown_ids:
        valid_sample = [s["sentence_id"] for s in (profile.get("sentences") or [])[:12]]
        return _emit_error(
            "UNKNOWN_SENTENCE_IDS_IN_EDIT_PACK",
            f"edit_pack.json references unknown sentence_id(s): {unknown_ids}",
            unknown_sentence_ids=unknown_ids,
            valid_sentence_id_sample=valid_sample,
        )

    ledger_payload = json.dumps(ledger, ensure_ascii=False, indent=2)
    glossary_payload = json.dumps(merged_glossary, ensure_ascii=False, indent=2) if merged_glossary else None

    summary: dict[str, Any] = {
        "status": "compiled",
        "out_ledger": out_ledger_p.as_posix(),
        "total_sentences": len(ledger["entries"]),
        "modified_sentences": sum(1 for e in ledger["entries"] if e["action"] == "modified"),
        "unchanged_sentences": sum(1 for e in ledger["entries"] if e["action"] == "unchanged"),
        "allowed_edit_types": sorted(ALLOWED_EDIT_TYPES),
    }

    if args.finalize_dir:
        audit = audit_polish(profile, ledger, glossary=merged_glossary)
        audit_payload = json.dumps(audit, ensure_ascii=False, indent=2)
        ms_text = reconstruct_manuscript(profile, ledger)
        ledger_md_text = render_sentence_edit_ledger(ledger, audit)
        term_md_text = render_terminology_sheet(profile, merged_glossary, audit)
        confirm_md_text = render_confirmation_list(ledger, audit)
        audit_md_text = render_audit_markdown(audit)

        # Atomic staged build: isolate manuscript vs public artifacts in separate subdirs with REAL final filenames
        with tempfile.TemporaryDirectory() as td:
            stage = Path(td)
            stage_pub = stage / "pub"
            stage_ms = stage / "ms"
            st_ledger = stage_pub / "polish_ledger.json"
            st_audit_json = stage_pub / "polish_audit.json"
            st_audit_md = stage_pub / "polish_audit.md"
            st_ms = stage_ms / ms_p.name
            st_ledger_md = stage_pub / "sentence_edit_ledger.md"
            st_term_md = stage_pub / "terminology_sheet.md"
            st_confirm_md = stage_pub / "author_confirmation_list.md"
            st_res = stage_pub / "result.json"

            write_utf8_exact(st_ledger, ledger_payload)
            write_utf8_exact(st_audit_json, audit_payload)
            write_utf8_exact(st_audit_md, audit_md_text)
            write_utf8_exact(st_ms, ms_text)
            write_utf8_exact(st_ledger_md, ledger_md_text)
            write_utf8_exact(st_term_md, term_md_text)
            write_utf8_exact(st_confirm_md, confirm_md_text)

            cmd = [
                sys.executable,
                "-B",
                str(SCRIPT_DIR / "build_result_json.py"),
                "--profile",
                str(Path(args.profile)),
                "--ledger",
                str(st_ledger),
                "--audit",
                str(st_audit_json),
                "--manuscript",
                str(st_ms),
                "--ledger-md",
                str(st_ledger_md),
                "--term-md",
                str(st_term_md),
                "--confirm-md",
                str(st_confirm_md),
                "--audit-md",
                str(st_audit_md),
                "--public-dir",
                str(out_dir),
                "--public-manuscript",
                str(ms_p),
                "--public-ledger",
                str(out_ledger_p),
                "--out",
                str(st_res),
            ]
            if args.case_json:
                cmd.extend(["--case-json", str(Path(args.case_json))])
            if args.overrides_json:
                cmd.extend(["--overrides-json", str(Path(args.overrides_json))])

            proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8")
            if proc.returncode != 0:
                print(proc.stderr or proc.stdout, file=sys.stderr)
                return proc.returncode
            if not proc.stdout.strip():
                return _emit_error("EMPTY_BUILD_RESULT_OUTPUT", "build_result_json.py exited 0 without JSON summary output.")
            try:
                build_info = json.loads(proc.stdout)
            except json.JSONDecodeError as exc:
                return _emit_error("INVALID_BUILD_RESULT_OUTPUT", f"build_result_json.py emitted non-JSON output: {exc}")

            res_bytes = st_res.read_bytes()

        # Publish all outputs atomically with rollback protection (`result.json` committed last)
        publish_list: list[tuple[Path, bytes]] = [
            (out_ledger_p, ledger_payload.encode("utf-8")),
            (audit_json_p, audit_payload.encode("utf-8")),
            (audit_md_p, audit_md_text.encode("utf-8")),
            (ms_p, ms_text.encode("utf-8")),
            (ledger_md_p, ledger_md_text.encode("utf-8")),
            (term_md_p, term_md_text.encode("utf-8")),
            (confirm_md_p, confirm_md_text.encode("utf-8")),
        ]
        if args.out_glossary and glossary_payload:
            publish_list.append((Path(args.out_glossary), glossary_payload.encode("utf-8")))
        if audit_json_p.resolve() != (out_dir / "polish_audit.json").resolve():
            publish_list.append((out_dir / "polish_audit.json", audit_payload.encode("utf-8")))
        publish_list.append((res_p, res_bytes))

        try:
            publish_atomically(publish_list)
        except OSError as exc:
            return _emit_error("ATOMIC_PUBLISH_FAILED", f"Failed to publish outputs atomically (rolled back): {exc}")

        final_status = build_info.get("honest_status") or ("completed" if audit["error_count"] == 0 else "needs_revision")
        summary.update(
            {
                "status": final_status,
                "audit_status": audit["status"],
                "contract_valid": build_info.get("contract_valid", False),
                "unmapped_required": build_info.get("unmapped_required", []),
                "invalid_fields": build_info.get("invalid_fields", []),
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
        if args.strict and (audit["error_count"] > 0 or final_status == "failed"):
            return 1
        return 0

    write_utf8_exact(out_ledger_p, ledger_payload)
    if args.out_glossary and glossary_payload:
        write_utf8_exact(Path(args.out_glossary), glossary_payload)
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
