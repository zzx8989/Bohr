#!/usr/bin/env python3
"""Losslessly render polished manuscript and human-verifiable edit ledgers from `polish_ledger.json`."""

from __future__ import annotations

import sys

sys.dont_write_bytecode = True

import argparse
import json
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from audit_polish_fidelity import compute_minimal_edit_metrics  # noqa: E402


def write_utf8_exact(path: Path, content: str) -> None:
    """Write UTF-8 bytes without OS newline translation so LF/CRLF round-trips are byte-exact."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content.encode("utf-8"))


def _load_json_strict(path_str: str, label: str) -> dict[str, Any]:
    p = Path(path_str)
    if not p.exists():
        raise ValueError(f"Missing {label} file: {path_str}")
    try:
        obj = json.loads(p.read_text(encoding="utf-8-sig"))
    except json.JSONDecodeError as exc:
        raise ValueError(f"Malformed JSON in {label} ({path_str}): {exc}") from exc
    if not isinstance(obj, dict):
        raise ValueError(f"Expected JSON object in {label} ({path_str}), got {type(obj).__name__}")
    return obj


def reconstruct_manuscript(profile: dict[str, Any], ledger: dict[str, Any]) -> str:
    entry_map = {
        e["sentence_id"]: e
        for e in (ledger.get("entries") or [])
        if isinstance(e, dict) and e.get("sentence_id")
    }
    chunks: list[str] = []
    for block in profile.get("blocks") or []:
        if block.get("type") != "prose":
            chunks.append(block.get("raw", ""))
            continue
        chunks.append(block.get("prefix", ""))
        for sent in block.get("sentences") or []:
            sid = sent.get("sentence_id")
            orig = sent.get("original", "")
            rec = entry_map.get(sid)
            text_out = str(rec.get("polished")) if (rec and rec.get("polished") is not None) else orig
            chunks.append(text_out)
            chunks.append(sent.get("trailing_sep", ""))
        chunks.append(block.get("suffix", ""))
    return "".join(chunks)


def render_sentence_edit_ledger(ledger: dict[str, Any], audit: dict[str, Any] | None = None) -> str:
    entries = ledger.get("entries") or []
    changed = [
        e
        for e in entries
        if isinstance(e, dict)
        and (
            str(e.get("action")) == "modified"
            or str(e.get("polished") or "").strip() != str(e.get("original") or "").strip()
        )
    ]
    lines = [
        "# 逐句修改对照清单（Sentence-Level Edit Ledger）",
        "",
        f"- **源稿件**：`{ledger.get('manuscript_source')}` | **目标语域**：`{ledger.get('target_register')}`",
        f"- **总句数**：`{len(entries)}` | **实际修改句数**：`{len(changed)}` | **原样保留句数**：`{len(entries) - len(changed)}`",
        "",
        "| 句号 | 章节 | 原文（Original） | 改文（Polished） | 最小编辑率与差异 | 修改类型 | 修改理由 | 需作者确认 |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for e in changed:
        sid = e.get("sentence_id", "")
        sec = str(e.get("section", "")).replace("|", "\\|")
        orig_raw = str(e.get("original", ""))
        pol_raw = str(e.get("polished", ""))
        orig = orig_raw.replace("|", "\\|").replace("\n", " ")
        pol = pol_raw.replace("|", "\\|").replace("\n", " ")
        er = e.get("edit_ratio")
        idiff = e.get("inline_diff")
        if er is None or idiff is None:
            dm = compute_minimal_edit_metrics(orig_raw, pol_raw)
            er = dm["edit_ratio"]
            idiff = dm["inline_diff"]
        diff_cell = f"`{float(er)*100:.1f}%` " + str(idiff or "").replace("|", "\\|").replace("\n", " ")
        etypes = ", ".join(e.get("edit_types") or [])
        rat = str(e.get("rationale", "")).replace("|", "\\|").replace("\n", " ")
        conf = "是: " + str(e.get("author_confirmation_note") or "请核对") if e.get("requires_author_confirmation") else "否"
        lines.append(f"| `{sid}` | {sec} | {orig} | {pol} | {diff_cell} | `{etypes}` | {rat} | {conf} |")

    if not changed:
        lines.append("| - | - | 无修改 | 无修改 | `0.0%` | - | 原句已符合学术规范 | 否 |")

    if audit and audit.get("findings"):
        lines.extend(["", "## 审计提示与冲突", ""])
        for f in audit["findings"]:
            lines.append(f"- **[{f['severity'].upper()}] `{f['sentence_id']}`** `{f['code']}`: {f['detail']}")
    return "\n".join(lines) + "\n"


def render_terminology_sheet(
    profile: dict[str, Any],
    glossary: dict[str, Any] | None = None,
    audit: dict[str, Any] | None = None,
) -> str:
    tscan = profile.get("terminology_scan") or {}
    post_tscan = (audit or {}).get("post_terminology_scan") or {}
    ba = (audit or {}).get("before_after_diagnostics") or {}
    lines = [
        "# 统一术语与缩写核查表（Terminology & Acronym Sheet）",
        "",
        "## 1. 锁定术语表",
        "",
    ]
    terms = (glossary or {}).get("terms") or (glossary or {}).get("locked_terms") or []
    if terms:
        lines.extend(["| 原词/英文 | 缩写 | 锁定规范写法 | 禁用漂移变体 |", "|---|---|---|---|"])
        for t in terms:
            src = str(t.get("source") or t.get("en") or "").replace("|", "\\|")
            abbr = str(t.get("abbr") or "-").replace("|", "\\|")
            locked = str(t.get("locked_term") or t.get("zh_locked") or "").replace("|", "\\|")
            forb = ", ".join(t.get("forbidden_variants") or t.get("forbidden_zh") or []) or "-"
            lines.append(f"| `{src}` | `{abbr}` | {locked} | {forb.replace('|', '\\|')} |")
    else:
        lines.append("- 未传入外部锁定术语表。")

    lines.extend(["", "## 2. 改前检测到的缩写与拼写漂移", ""])
    for issue in tscan.get("acronym_issues") or []:
        lines.append(f"- **[{issue.get('type')}]** `{issue.get('acronym')}` ({issue.get('first_sentence_id', issue.get('sentence_id', '-'))}): {issue.get('detail')}")
    for cl in tscan.get("variant_clusters") or []:
        lines.append(f"- **[variant_drift]** `{cl.get('concept_key')}`: {cl.get('observed_forms')}")
    if not (tscan.get("acronym_issues") or tscan.get("variant_clusters")):
        lines.append("- 改前未检测到未定义缩写或拼写/连字符变体漂移。")

    if post_tscan:
        lines.extend(["", "## 3. 改后全篇一致性回扫结果（Post-Polish Verification）", ""])
        lines.append(
            f"- 拼写/连字符漂移簇：`{ba.get('variant_clusters_before', 0)} → {ba.get('variant_clusters_after', 0)}` | "
            f"缩写问题：`{ba.get('acronym_issues_before', 0)} → {ba.get('acronym_issues_after', 0)}`"
        )
        rem_vc = post_tscan.get("variant_clusters") or []
        rem_ai = post_tscan.get("acronym_issues") or []
        if not rem_vc and not rem_ai:
            lines.append("- 全篇改后回扫通过：无残留拼写漂移簇或缩写定义异常。")
        else:
            for cl in rem_vc:
                lines.append(f"- **[residual_variant_drift]** `{cl.get('concept_key')}`: {cl.get('observed_forms')}")
            for ai in rem_ai:
                lines.append(f"- **[residual_{ai.get('type')}]** `{ai.get('acronym')}`: {ai.get('detail')}")
    return "\n".join(lines) + "\n"


def render_confirmation_list(ledger: dict[str, Any], audit: dict[str, Any] | None = None) -> str:
    flagged = [e for e in (ledger.get("entries") or []) if isinstance(e, dict) and e.get("requires_author_confirmation")]
    lines = ["# 需作者确认清单（Author Confirmation Checklist）", ""]
    if flagged:
        for e in flagged:
            lines.append(
                f"- **`{e.get('sentence_id')}`**（{e.get('section')}）：{e.get('author_confirmation_note') or e.get('rationale')}"
            )
    else:
        lines.append("- 当前润色无待作者确认的语义歧义或限定强弱争议项。")
    if audit:
        errs = [f for f in (audit.get("findings") or []) if f.get("severity") == "error"]
        if errs:
            lines.extend(["", "## 阻断性审计错误（需修改或作者确认）", ""])
            for f in errs:
                lines.append(f"- **`{f['sentence_id']}`** `{f['code']}`: {f['detail']}")
    return "\n".join(lines) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(description="Render polished manuscript and edit ledger Markdown files.")
    parser.add_argument("--profile", required=True, help="Path to manuscript_profile.json.")
    parser.add_argument("--ledger", required=True, help="Path to polish_ledger.json.")
    parser.add_argument("--glossary", default=None, help="Optional path to glossary.json.")
    parser.add_argument("--audit", default=None, help="Optional path to polish_audit.json.")
    parser.add_argument("--out-manuscript", required=True, help="Output path for polished manuscript (.md or .tex).")
    parser.add_argument("--out-ledger-md", required=True, help="Output path for sentence_edit_ledger.md.")
    parser.add_argument("--out-term-md", required=True, help="Output path for terminology_sheet.md.")
    parser.add_argument("--out-confirm-md", required=True, help="Output path for author_confirmation_list.md.")
    args = parser.parse_args()

    try:
        profile = _load_json_strict(args.profile, "profile")
        ledger = _load_json_strict(args.ledger, "ledger")
        glossary = _load_json_strict(args.glossary, "glossary") if args.glossary else None
        audit = _load_json_strict(args.audit, "audit") if args.audit else None
    except ValueError as exc:
        print(json.dumps({"status": "error", "error": "INVALID_INPUT_JSON", "detail": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 2

    polished_text = reconstruct_manuscript(profile, ledger)
    ledger_md = render_sentence_edit_ledger(ledger, audit)
    term_md = render_terminology_sheet(profile, glossary, audit)
    confirm_md = render_confirmation_list(ledger, audit)

    for path_str, content in (
        (args.out_manuscript, polished_text),
        (args.out_ledger_md, ledger_md),
        (args.out_term_md, term_md),
        (args.out_confirm_md, confirm_md),
    ):
        write_utf8_exact(Path(path_str), content)

    print(
        json.dumps(
            {
                "status": "ok",
                "polished_chars": len(polished_text),
                "out_manuscript": Path(args.out_manuscript).as_posix(),
                "out_ledger_md": Path(args.out_ledger_md).as_posix(),
                "out_term_md": Path(args.out_term_md).as_posix(),
                "out_confirm_md": Path(args.out_confirm_md).as_posix(),
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
