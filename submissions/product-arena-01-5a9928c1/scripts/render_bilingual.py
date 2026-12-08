#!/usr/bin/env python3
"""Render verified `bilingual_segments.json` + locked `glossary.json` into editable Markdown deliverables.

Outputs:
1. `bilingual_translation.md`: Locked terminology table, section-grouped segment-by-segment
   bilingual alignment (with provenance locators, invariants, and translation notes),
   and human-verification uncertainty checklist.
2. `translated_manuscript.md`: Clean, continuous target-language manuscript ready for reading/editing.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any


def render_bilingual_markdown(
    bilingual_data: dict[str, Any],
    glossary_data: dict[str, Any],
    audit_data: dict[str, Any] | None = None,
) -> str:
    src_file = bilingual_data.get("source_file") or "unknown"
    segs = bilingual_data.get("segments") or []
    terms = [
        t
        for t in (glossary_data.get("terms") or glossary_data.get("locked_terms") or [])
        if isinstance(t, dict) and t.get("en")
    ]

    lines: list[str] = [
        "# 科研文献双语对照译文（Terminology-Locked Bilingual Translation）",
        "",
        f"- **源文献**：`{src_file}`",
        f"- **段落单元总数**：`{len(segs)}`",
    ]
    if audit_data:
        m = audit_data.get("metrics") or {}
        lines.append(
            f"- **核验状态**：`{audit_data.get('overall_status')}` | "
            f"段落覆盖 `{m.get('segment_coverage_rate', 0) * 100:.1f}%` | "
            f"术语一致 `{m.get('term_consistency_rate', 0) * 100:.1f}%` | "
            f"锚点守恒 `{m.get('invariant_conservation_rate', 0) * 100:.1f}%`"
        )
    lines.extend(["", "## 1. 锁定术语表（Locked Domain Glossary）", ""])
    if terms:
        lines.extend(
            [
                "| 英文术语 | 缩写 | 锁定中文译名 | 禁用漂移变体 | 锁定状态 |",
                "|---|---|---|---|---|",
            ]
        )
        for t in terms:
            en = str(t.get("en", "")).replace("|", "\\|")
            abbr = str(t.get("abbr") or "-").replace("|", "\\|")
            zh = str(t.get("zh_locked") or t.get("zh") or "").replace("|", "\\|")
            forb = ", ".join(t.get("forbidden_zh") or []) or "-"
            locked = "✅ 已锁定" if (t.get("locked") or t.get("zh_locked")) else "待确认"
            lines.append(f"| `{en}` | `{abbr}` | {zh} | {forb.replace('|', '\\|')} | {locked} |")
    else:
        lines.append("- 未提供额外术语条目。")

    lines.extend(["", "## 2. 分段双语对照正文（保留原文定位与译法依据）", ""])
    current_sec = None
    for seg in segs:
        sec = seg.get("section_title") or "Document"
        if sec != current_sec:
            current_sec = sec
            lines.extend([f"### {sec}", ""])
        sid = seg.get("segment_id", "SEG-?")
        utype = seg.get("unit_type", "paragraph")
        loc = seg.get("locator", "")
        src_txt = str(seg.get("source_text") or "").strip()
        tgt_txt = str(seg.get("target_text") or "").strip()
        note = str(seg.get("translation_notes") or "").strip()
        uncerts = seg.get("uncertainties") or []

        lines.append(f"#### `[{sid} | {utype} | {loc}]`")
        lines.append(f"- **原文**：{src_txt}")
        lines.append(f"- **译文**：{tgt_txt}")
        if note:
            lines.append(f"- **译法依据 / 锚点说明**：{note}")
        if uncerts:
            u_strs = [u if isinstance(u, str) else str(u.get("detail") or u.get("reason") or u) for u in uncerts]
            lines.append(f"- **待人工复核**：{'; '.join(u_strs)}")
        lines.append("")

    if audit_data:
        ledger = (audit_data.get("pillar_4_verifiability") or {}).get("uncertain_terms_and_sentences") or []
        lines.extend(["## 3. 待人工确认与边界复核清单", ""])
        if ledger:
            for item in ledger:
                lines.append(
                    f"- **[{item.get('severity', 'info')}] `{item.get('segment_id')}` ({item.get('locator')})** "
                    f"`{item.get('issue_type')}`: {item.get('detail')}"
                )
        else:
            lines.append("- 无未决术语或数值逻辑异常。")
        lines.append("")

    return "\n".join(lines)


def render_clean_manuscript(bilingual_data: dict[str, Any]) -> str:
    segs = bilingual_data.get("segments") or []
    lines: list[str] = []
    prev_heading_norm = ""
    for seg in segs:
        utype = seg.get("unit_type", "paragraph")
        tgt = str(seg.get("target_text") or "").strip()
        src = str(seg.get("source_text") or "").strip()
        loc = seg.get("locator", "")
        sid = seg.get("segment_id", "")
        if not tgt:
            continue
        if utype == "title":
            lines.extend([f"# {tgt}", ""])
            prev_heading_norm = tgt.lower()
        elif utype == "heading":
            lines.extend([f"## {tgt} <!-- {sid} | {loc} -->", ""])
            prev_heading_norm = f"{tgt} {src}".lower()
        elif utype == "abstract":
            if "abstract" not in prev_heading_norm and "摘要" not in prev_heading_norm:
                lines.extend(["### 摘要", ""])
            lines.extend([f"{tgt} `[{sid} | {loc}]`", ""])
            prev_heading_norm = ""
        elif utype == "caption":
            lines.extend([f"> **{tgt}** `[{sid} | {loc}]`", ""])
            prev_heading_norm = ""
        else:
            lines.extend([f"{tgt} `[{sid} | {loc}]`", ""])
            prev_heading_norm = ""
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description="Render bilingual markdown and clean translated manuscript.")
    parser.add_argument("--bilingual", required=True, help="Path to bilingual_segments.json.")
    parser.add_argument("--glossary", required=True, help="Path to locked glossary.json.")
    parser.add_argument("--audit", default=None, help="Optional path to translation_audit.json.")
    parser.add_argument("--out-bilingual-md", required=True, help="Output path for bilingual_translation.md.")
    parser.add_argument("--out-clean-md", required=True, help="Output path for translated_manuscript.md.")
    args = parser.parse_args()

    bi_data = json.loads(Path(args.bilingual).read_text(encoding="utf-8-sig"))
    gl_data = json.loads(Path(args.glossary).read_text(encoding="utf-8-sig"))
    au_data = json.loads(Path(args.audit).read_text(encoding="utf-8-sig")) if args.audit and Path(args.audit).exists() else None

    bi_md = render_bilingual_markdown(bi_data, gl_data, au_data)
    clean_md = render_clean_manuscript(bi_data)

    p_bi = Path(args.out_bilingual_md)
    p_clean = Path(args.out_clean_md)
    p_bi.parent.mkdir(parents=True, exist_ok=True)
    p_clean.parent.mkdir(parents=True, exist_ok=True)
    p_bi.write_text(bi_md, encoding="utf-8")
    p_clean.write_text(clean_md, encoding="utf-8")

    print(
        json.dumps(
            {
                "status": "ok",
                "segments_rendered": len(bi_data.get("segments") or []),
                "out_bilingual_md": p_bi.as_posix(),
                "out_clean_md": p_clean.as_posix(),
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
