#!/usr/bin/env python3
"""Render structured `literature_notes.json` into reusable Markdown notes and searchable JSONL knowledge units."""

from __future__ import annotations

import sys

sys.dont_write_bytecode = True

import argparse
from collections import defaultdict
import csv
import io
import json
from pathlib import Path
from typing import Any


def build_anchor_locator_map(skeleton: dict[str, Any] | None) -> dict[str, str]:
    loc_map: dict[str, str] = {}
    if not skeleton:
        return loc_map
    for p in skeleton.get("paragraphs") or []:
        if p.get("anchor_id") and p.get("locator"):
            loc_map[p["anchor_id"]] = str(p["locator"])
    for s in skeleton.get("sections") or []:
        if s.get("section_id") and s.get("locator"):
            loc_map[s["section_id"]] = str(s["locator"])
    for ft in skeleton.get("figures_and_tables") or []:
        if ft.get("anchor_id") and ft.get("locator"):
            loc_map[ft["anchor_id"]] = str(ft["locator"])
    return loc_map


def fmt_anchors(
    anchors: list[str] | None,
    loc_hint: str | None = None,
    loc_map: dict[str, str] | None = None,
) -> str:
    ancs = anchors or []
    joined = ", ".join(f"`{a}`" for a in ancs)
    if loc_hint:
        return f"{joined} ({loc_hint})"
    if loc_map and ancs:
        locs: list[str] = []
        for a in ancs:
            lv = loc_map.get(a)
            if lv and lv not in locs:
                locs.append(lv)
        if locs:
            return f"{joined} ({'; '.join(locs[:3])})"
    return joined


def derive_claim_precondition_matrix(notes: dict[str, Any]) -> list[dict[str, Any]]:
    explicit = notes.get("claim_precondition_matrix")
    if isinstance(explicit, list) and explicit:
        return explicit
    card = notes.get("paper_card") or {}
    findings = card.get("key_quantitative_findings") or []
    preconds = card.get("validity_preconditions") or []
    limits = card.get("concrete_limitations") or []
    default_precond = "; ".join(
        str(p.get("precondition") or p.get("statement") or "")
        for p in preconds
        if isinstance(p, dict)
    )
    default_limit = "; ".join(
        str(l.get("limitation") or l.get("statement") or "")
        for l in limits
        if isinstance(l, dict)
    )
    matrix: list[dict[str, Any]] = []
    for idx, f in enumerate(findings, start=1):
        if not isinstance(f, dict):
            continue
        matrix.append(
            {
                "claim_id": f.get("claim_id") or f"CLM-{idx:02d}",
                "finding": str(f.get("statement") or f.get("summary") or ""),
                "preconditions": str(f.get("preconditions") or f.get("conditions") or default_precond or "见论文前提条件"),
                "counterexample_or_limit": str(f.get("counterexample_or_limit") or f.get("limitation") or default_limit or "未单列"),
                "verification_status": str(f.get("verification_status") or "machine_verified"),
                "anchors": f.get("anchors") or [],
                "locator": f.get("locator") or "",
            }
        )
    return matrix


def render_comparable_card_csv(
    notes: dict[str, Any],
    skeleton: dict[str, Any] | None = None,
    audit: dict[str, Any] | None = None,
) -> str:
    meta = notes.get("paper_metadata") or {}
    card = notes.get("paper_card") or {}
    metrics = (audit or {}).get("metrics") or {}

    def _flatten(val: Any, key: str) -> str:
        if isinstance(val, dict):
            txt = str(val.get(key) or val.get("statement") or val.get("summary") or "")
            anc = ",".join(val.get("anchors") or [])
            return f"{txt} [{anc}]" if anc else txt
        if isinstance(val, list):
            parts = []
            for item in val:
                if isinstance(item, dict):
                    txt = str(item.get(key) or item.get("statement") or item.get("summary") or item.get("field_or_question") or "")
                    anc = ",".join(item.get("anchors") or item.get("checked_anchors") or [])
                    parts.append(f"{txt} [{anc}]" if anc else txt)
                else:
                    parts.append(str(item))
            return " | ".join(p for p in parts if p)
        return str(val or "")

    buf = io.StringIO()
    writer = csv.writer(buf, lineterminator="\n")
    writer.writerow(
        [
            "source_file",
            "title",
            "year",
            "doi",
            "research_question",
            "data_or_specimens",
            "method_and_setup",
            "validity_preconditions",
            "key_quantitative_findings",
            "concrete_limitations",
            "unreported_items",
            "core_section_coverage",
            "anchor_grounding_rate",
            "knowledge_unit_count",
        ]
    )
    writer.writerow(
        [
            meta.get("source_file") or (skeleton or {}).get("source_file") or "",
            meta.get("title") or (skeleton or {}).get("document_title") or "",
            meta.get("year") or "",
            meta.get("doi") or "",
            _flatten(card.get("research_question"), "statement"),
            _flatten(card.get("data_or_specimens"), "statement"),
            _flatten(card.get("method_and_setup"), "statement"),
            _flatten(card.get("validity_preconditions"), "precondition"),
            _flatten(card.get("key_quantitative_findings"), "statement"),
            _flatten(card.get("concrete_limitations"), "limitation"),
            _flatten(card.get("unreported_items"), "field_or_question"),
            metrics.get("core_section_coverage_rate", ""),
            metrics.get("anchor_and_numeric_grounding_rate", ""),
            len(notes.get("knowledge_units") or []),
        ]
    )
    return buf.getvalue()


def render_notes_markdown(
    notes: dict[str, Any],
    skeleton: dict[str, Any] | None = None,
    audit: dict[str, Any] | None = None,
) -> str:
    meta = notes.get("paper_metadata") or {}
    card = notes.get("paper_card") or {}
    sec_sums = notes.get("section_summaries") or []
    kus = notes.get("knowledge_units") or []
    loc_map = build_anchor_locator_map(skeleton)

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
            f"锚点及数值核验 `{m.get('anchor_and_numeric_grounding_rate', 0)*100:.1f}%` | "
            f"前提绑定率 `{m.get('precondition_binding_rate', 1.0)*100:.1f}%`"
        )

    lines.extend(
        [
            "",
            "## 1. 横向可比论文卡片（Comparable Paper Card）",
            "",
            "| 维度 | 结构化内容 | 核验属性 | 原文锚点与定位 |",
            "|---|---|---|---|",
        ]
    )

    def append_card_rows(label: str, val: Any, text_key: str) -> None:
        if isinstance(val, dict):
            txt = str(val.get(text_key) or val.get("statement") or val.get("summary") or "").replace("|", "\\|")
            vst = str(val.get("verification_status") or "machine_verified")
            anc = fmt_anchors(val.get("anchors"), val.get("locator"), loc_map)
            lines.append(f"| **{label}** | {txt} | `{vst}` | {anc} |")
        elif isinstance(val, list):
            for item in val:
                if isinstance(item, dict):
                    txt = str(item.get(text_key) or item.get("statement") or item.get("summary") or "").replace("|", "\\|")
                    vst = str(item.get("verification_status") or "machine_verified")
                    anc = fmt_anchors(item.get("anchors"), item.get("locator"), loc_map)
                    lines.append(f"| **{label}** | {txt} | `{vst}` | {anc} |")

    append_card_rows("研究问题", card.get("research_question"), "statement")
    append_card_rows("数据/试样", card.get("data_or_specimens"), "statement")
    append_card_rows("方法与条件", card.get("method_and_setup"), "statement")
    append_card_rows("成立前提条件", card.get("validity_preconditions"), "precondition")
    append_card_rows("关键定量发现", card.get("key_quantitative_findings"), "statement")
    append_card_rows("具体局限与边界", card.get("concrete_limitations"), "limitation")

    matrix = derive_claim_precondition_matrix(notes)
    lines.extend(
        [
            "",
            "## 2. 结论—成立前提—失效边界对照矩阵（Claim–Precondition–Boundary Matrix）",
            "",
            "| 编号 | 定量结论 / 核心发现 | 成立前提与实验条件 | 失效边界 / 局限反例 | 核验属性 | 原文锚点 |",
            "|---|---|---|---|---|---|",
        ]
    )
    for row in matrix:
        cid = row.get("claim_id", "")
        fd = str(row.get("finding") or "").replace("|", "\\|")
        pc = str(row.get("preconditions") or "").replace("|", "\\|")
        lm = str(row.get("counterexample_or_limit") or "").replace("|", "\\|")
        vs = str(row.get("verification_status") or "machine_verified")
        anc = fmt_anchors(row.get("anchors"), row.get("locator"), loc_map)
        lines.append(f"| `{cid}` | {fd} | {pc} | {lm} | `{vs}` | {anc} |")

    lines.extend(["", "## 3. 按原论文论证顺序的章节总结与承接链", ""])
    for ss in sec_sums:
        sid = ss.get("section_id", "")
        title = ss.get("section_title", "")
        role = ss.get("argument_role", "")
        summary = ss.get("summary", "")
        trans = ss.get("transition_to_next", "")
        anc = fmt_anchors(ss.get("anchors"), ss.get("locator"), loc_map)
        lines.append(f"### `{sid}` {title}")
        lines.append(f"- **论证角色**：{role}")
        lines.append(f"- **核心内容**：{summary}")
        lines.append(f"- **原文锚点**：{anc}")
        if trans:
            lines.append(f"- **向下一节承接**：{trans}")
        lines.append("")

    lines.extend(
        [
            "## 4. 可检索知识点索引（Searchable Knowledge Units）",
            "",
            "| 编号 | 类型 | 规范术语（别名/缩写） | 核心结论/定义 | 适用条件 | 核验 | 原文锚点 |",
            "|---|---|---|---|---|---|---|",
        ]
    )
    by_type: dict[str, list[str]] = defaultdict(list)
    for ku in kus:
        uid = ku.get("unit_id", "")
        utype = ku.get("unit_type", "")
        cterm = str(ku.get("canonical_term", "")).replace("|", "\\|")
        aliases = ", ".join(ku.get("aliases") or [])
        term_cell = f"**{cterm}**" + (f" ({aliases})" if aliases else "")
        claim = str(ku.get("definition_or_claim", "")).replace("|", "\\|")
        conds = str(ku.get("conditions") or "见原文条件").replace("|", "\\|")
        vs = str(ku.get("verification_status") or "machine_verified")
        anc = fmt_anchors(ku.get("anchors"), ku.get("locator"), loc_map)
        lines.append(f"| `{uid}` | `{utype}` | {term_cell} | {claim} | {conds} | `{vs}` | {anc} |")
        by_type[str(utype)].append(f"`{uid}` {ku.get('canonical_term')}")

    if by_type:
        lines.extend(["", "### 分类倒排快查索引", ""])
        for ktype, items in sorted(by_type.items()):
            lines.append(f"- **`{ktype}`** ({len(items)}): " + " | ".join(items))

    unrep = card.get("unreported_items") or []
    lines.extend(["", "## 5. 原文未报告 / 需人工确认项", ""])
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
    parser.add_argument("--out-csv", default=None, help="Optional output path for comparable_card.csv.")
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

    out_csv_posix = None
    if args.out_csv:
        p_csv = Path(args.out_csv)
        p_csv.parent.mkdir(parents=True, exist_ok=True)
        p_csv.write_bytes(render_comparable_card_csv(notes, skeleton, audit).encode("utf-8-sig"))
        out_csv_posix = p_csv.as_posix()

    meta = notes.get("paper_metadata") or {}
    loc_map = build_anchor_locator_map(skeleton)
    jsonl_lines = []
    for ku in notes.get("knowledge_units") or []:
        locs = [loc_map[a] for a in (ku.get("anchors") or []) if a in loc_map]
        row = {
            "source_file": meta.get("source_file") or (skeleton or {}).get("source_file"),
            "paper_title": meta.get("title") or (skeleton or {}).get("document_title"),
            "doi": meta.get("doi"),
            "locators": locs,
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
                "out_csv": out_csv_posix,
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
