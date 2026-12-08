#!/usr/bin/env python3
"""Render structured `literature_notes.json` into reusable Markdown notes and searchable JSONL knowledge units."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any


def fmt_anchors(anchors: list[str] | None, loc_hint: str | None = None) -> str:
    joined = ", ".join(f"`{a}`" for a in (anchors or []))
    return f"{joined} ({loc_hint})" if loc_hint else joined


def render_notes_markdown(
    notes: dict[str, Any],
    skeleton: dict[str, Any] | None = None,
    audit: dict[str, Any] | None = None,
) -> str:
    meta = notes.get("paper_metadata") or {}
    card = notes.get("paper_card") or {}
    sec_sums = notes.get("section_summaries") or []
    kus = notes.get("knowledge_units") or []

    lines: list[str] = [
        f"# 结构化文献阅读笔记：{meta.get('title') or (skeleton or {}).get('document_title') or 'Untitled Paper'}",
        "",
        f"- **源文献**：`{meta.get('source_file') or (skeleton or {}).get('source_file')}`",
        f"- **作者 / 年份**：{', '.join(meta.get('authors') or []) or '未报告'} | `{meta.get('year') or '未报告'}`",
        f"- **DOI / 标识**：`{meta.get('doi') or '未报告'}`",
    ]
    if audit:
        m = audit.get("metrics") or {}
        lines.append(
            f"- **核验状态**：`{audit.get('status')}` | "
            f"核心章节覆盖 `{m.get('core_section_coverage_rate', 0)*100:.1f}%` | "
            f"锚点及数值核验 `{m.get('anchor_and_numeric_grounding_rate', 0)*100:.1f}%`"
        )

    lines.extend(
        [
            "",
            "## 1. 横向可比论文卡片（Comparable Paper Card）",
            "",
            "| 维度 | 结构化内容 | 核验属性 | 原文锚点 |",
            "|---|---|---|---|",
        ]
    )

    def append_card_rows(label: str, val: Any, text_key: str) -> None:
        if isinstance(val, dict):
            txt = str(val.get(text_key) or val.get("statement") or val.get("summary") or "").replace("|", "\\|")
            vst = str(val.get("verification_status") or "machine_verified")
            anc = fmt_anchors(val.get("anchors"), val.get("locator"))
            lines.append(f"| **{label}** | {txt} | `{vst}` | {anc} |")
        elif isinstance(val, list):
            for item in val:
                if isinstance(item, dict):
                    txt = str(item.get(text_key) or item.get("statement") or item.get("summary") or "").replace("|", "\\|")
                    vst = str(item.get("verification_status") or "machine_verified")
                    anc = fmt_anchors(item.get("anchors"), item.get("locator"))
                    lines.append(f"| **{label}** | {txt} | `{vst}` | {anc} |")

    append_card_rows("研究问题", card.get("research_question"), "statement")
    append_card_rows("数据/试样", card.get("data_or_specimens"), "statement")
    append_card_rows("方法与条件", card.get("method_and_setup"), "statement")
    append_card_rows("成立前提条件", card.get("validity_preconditions"), "precondition")
    append_card_rows("关键定量发现", card.get("key_quantitative_findings"), "statement")
    append_card_rows("具体局限与边界", card.get("concrete_limitations"), "limitation")

    lines.extend(["", "## 2. 按原论文论证顺序的章节总结与承接链", ""])
    for ss in sec_sums:
        sid = ss.get("section_id", "")
        title = ss.get("section_title", "")
        role = ss.get("argument_role", "")
        summary = ss.get("summary", "")
        trans = ss.get("transition_to_next", "")
        anc = fmt_anchors(ss.get("anchors"), ss.get("locator"))
        lines.append(f"### `{sid}` {title}")
        lines.append(f"- **论证角色**：{role}")
        lines.append(f"- **核心内容**：{summary}")
        lines.append(f"- **原文锚点**：{anc}")
        if trans:
            lines.append(f"- **向下一节承接**：{trans}")
        lines.append("")

    lines.extend(
        [
            "## 3. 可检索知识点索引（Searchable Knowledge Units）",
            "",
            "| 编号 | 类型 | 规范术语（别名/缩写） | 核心结论/定义 | 适用条件 | 原文锚点 |",
            "|---|---|---|---|---|---|",
        ]
    )
    for ku in kus:
        uid = ku.get("unit_id", "")
        utype = ku.get("unit_type", "")
        cterm = str(ku.get("canonical_term", "")).replace("|", "\\|")
        aliases = ", ".join(ku.get("aliases") or [])
        term_cell = f"**{cterm}**" + (f" ({aliases})" if aliases else "")
        claim = str(ku.get("definition_or_claim", "")).replace("|", "\\|")
        conds = str(ku.get("conditions") or "见原文条件").replace("|", "\\|")
        anc = fmt_anchors(ku.get("anchors"), ku.get("locator"))
        lines.append(f"| `{uid}` | `{utype}` | {term_cell} | {claim} | {conds} | {anc} |")

    unrep = card.get("unreported_items") or []
    lines.extend(["", "## 4. 原文未报告 / 需人工确认项", ""])
    if unrep:
        for u in unrep:
            if isinstance(u, dict):
                lines.append(
                    f"- **[{u.get('status', 'not_reported')}]** `{u.get('field_or_question')}`: "
                    f"{u.get('reason')}（已核查：`{', '.join(u.get('checked_anchors') or [])}`）"
                )
            else:
                lines.append(f"- {u}")
    else:
        lines.append("- 本篇覆盖字段均已在正文定位，无额外未报告项。")
    return "\n".join(lines) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(description="Render structured literature notes to Markdown and JSONL knowledge units.")
    parser.add_argument("--notes", required=True, help="Path to literature_notes.json.")
    parser.add_argument("--skeleton", default=None, help="Optional path to paper_skeleton.json.")
    parser.add_argument("--audit", default=None, help="Optional path to notes_audit.json.")
    parser.add_argument("--out-md", required=True, help="Output path for literature_notes.md.")
    parser.add_argument("--out-jsonl", required=True, help="Output path for knowledge_units.jsonl.")
    args = parser.parse_args()

    notes = json.loads(Path(args.notes).read_text(encoding="utf-8-sig"))
    skeleton = json.loads(Path(args.skeleton).read_text(encoding="utf-8-sig")) if args.skeleton and Path(args.skeleton).exists() else None
    audit = json.loads(Path(args.audit).read_text(encoding="utf-8-sig")) if args.audit and Path(args.audit).exists() else None

    md_text = render_notes_markdown(notes, skeleton, audit)
    p_md = Path(args.out_md)
    p_jsonl = Path(args.out_jsonl)
    p_md.parent.mkdir(parents=True, exist_ok=True)
    p_jsonl.parent.mkdir(parents=True, exist_ok=True)

    p_md.write_text(md_text, encoding="utf-8")

    meta = notes.get("paper_metadata") or {}
    jsonl_lines = []
    for ku in notes.get("knowledge_units") or []:
        row = {
            "source_file": meta.get("source_file") or (skeleton or {}).get("source_file"),
            "doi": meta.get("doi"),
            **ku,
        }
        jsonl_lines.append(json.dumps(row, ensure_ascii=False))
    p_jsonl.write_text("\n".join(jsonl_lines) + ("\n" if jsonl_lines else ""), encoding="utf-8")

    print(
        json.dumps(
            {
                "status": "ok",
                "section_summaries": len(notes.get("section_summaries") or []),
                "knowledge_units_exported": len(jsonl_lines),
                "out_md": p_md.as_posix(),
                "out_jsonl": p_jsonl.as_posix(),
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
