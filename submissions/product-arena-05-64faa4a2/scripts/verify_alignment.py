#!/usr/bin/env python3
"""Verify alignment between a drafted Method & Experiments section (Markdown or LaTeX)
and the extracted evidence inventory (`evidence_inventory.json`).

Checks:
1. Coverage of the 6 required elements.
2. Provenance grounding of numeric+unit values in prose and parameter tables.
3. Parameter table completeness (name, value, unit, target, provenance).
4. Anti-cliche limitation check and unsupported superiority claim lint.

Pure Python 3 standard library only.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any

from text_norm import (
    UNIT_PATTERN,
    canonicalize_value_unit,
    clean_latex_math_for_extraction,
)

SIX_ELEMENTS = {
    "method_steps": [
        "方法步骤", "方法原理", "可执行步骤", "操作步骤", "实验流程",
        "method", "procedure", "workflow", "pipeline", "step",
    ],
    "experimental_setup": [
        "实验设置", "experimental setup", "hardware", "software", "environment", "环境", "台架", "随机种子", "seed",
    ],
    "parameters_and_sources": [
        "参数", "parameter", "hyperparameter", "来源", "source", "provenance",
    ],
    "datasets_and_splits": [
        "数据集", "试样", "划分", "dataset", "split", "specimen", "substrate", "基材",
    ],
    "baselines_and_comparisons": [
        "对照", "基线", "消融", "baseline", "ablation", "comparison", "control",
    ],
    "reproducibility_and_limitations": [
        "可复现", "限制", "局限", "失效", "reproduc", "limitation", "failure",
    ],
}

VAGUE_LIMITATION_PHRASES = [
    "进一步优化",
    "未来将改进",
    "有待进一步研究",
    "仍存在一定不足",
    "will be improved in future work",
    "further research is needed",
]

ABSOLUTE_CLAIM_PHRASES = [
    "显著优于",
    "全面超越",
    "大幅领先",
    "state-of-the-art",
    "outperforms all",
]

PENDING_MARKERS = ("待确认", "待补充", "GAP-", "TBD", "TODO")
UNCONFIRMED_MARKERS = ("待确认", "待补充", "GAP-", "CONFLICT-", "TBD", "TODO")


def _index_si_for_items(items: list[dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    si_index: dict[str, list[dict[str, Any]]] = {}
    summary_stat_re = re.compile(r"\b(?:min|max|mean|std)=([+-]?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?)")
    for item in items:
        cleaned_raw = clean_latex_math_for_extraction(
            f"{item.get('value', '')} {item.get('raw_snippet', '')}"
        )
        for um in UNIT_PATTERN.finditer(cleaned_raw):
            try:
                uval = float(um.group(1))
            except ValueError:
                continue
            cval, cunit = canonicalize_value_unit(abs(uval), um.group(2))
            si_index.setdefault(f"{cval:.6g}|{cunit}", []).append(item)
        unit = str(item.get("unit") or "").strip()
        if unit:
            val = item.get("value")
            if isinstance(val, (int, float)) and not isinstance(val, bool):
                cval, cunit = canonicalize_value_unit(abs(float(val)), unit)
                si_index.setdefault(f"{cval:.6g}|{cunit}", []).append(item)
            elif isinstance(val, str):
                for sm in summary_stat_re.finditer(val):
                    try:
                        sval = float(sm.group(1))
                    except ValueError:
                        continue
                    cval, cunit = canonicalize_value_unit(abs(sval), unit)
                    si_index.setdefault(f"{cval:.6g}|{cunit}", []).append(item)
    return si_index


def build_numeric_index(
    evidence_items: list[dict[str, Any]],
) -> tuple[
    dict[str, list[dict[str, Any]]],
    dict[str, list[dict[str, Any]]],
    dict[str, list[dict[str, Any]]],
    str,
]:
    """Index dimensionless raw numbers and unit-aware canonical SI (value, unit) keys.

    If primary (non-draft, non-envelope) items exist, index only primary items;
    otherwise fall back to draft notes and record `provenance_mode = draft_only_needs_primary_check`.
    """
    primary_items = [x for x in evidence_items if x.get("source_kind") not in {"draft", "case"}]
    draft_items = [x for x in evidence_items if x.get("source_kind") == "draft"]
    source_pool = primary_items if primary_items else evidence_items
    mode = "primary_sources" if primary_items else "draft_only_needs_primary_check"

    raw_index: dict[str, list[dict[str, Any]]] = {}
    num_re = re.compile(r"[+-]?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?")

    for item in source_pool:
        cleaned_raw = clean_latex_math_for_extraction(
            f"{item.get('value', '')} {item.get('raw_snippet', '')}"
        )
        for m in num_re.finditer(cleaned_raw):
            try:
                val = float(m.group(0))
            except ValueError:
                continue
            raw_index.setdefault(f"{val:.6g}", []).append(item)
            raw_index.setdefault(f"{abs(val):.6g}", []).append(item)

    si_index = _index_si_for_items(source_pool)
    draft_si_index = _index_si_for_items(draft_items)
    return raw_index, si_index, draft_si_index, mode


def lookup_numeric_matches(
    num_str: str,
    unit: str,
    raw_index: dict[str, list[dict[str, Any]]],
    si_index: dict[str, list[dict[str, Any]]],
) -> list[dict[str, Any]]:
    try:
        val = float(num_str)
    except ValueError:
        return []
    clean_unit = unit.strip()
    if clean_unit and clean_unit not in {"-", "--", "N/A", "无"}:
        cval, cunit = canonicalize_value_unit(abs(val), clean_unit)
        return si_index.get(f"{cval:.6g}|{cunit}", [])
    return raw_index.get(f"{val:.6g}", []) or raw_index.get(f"{abs(val):.6g}", [])


def check_six_elements(draft_text: str) -> dict[str, bool]:
    """Require substantive multi-line / section-level coverage (anti-1-line keyword spoofing)."""
    non_empty = [ln.strip() for ln in draft_text.splitlines() if ln.strip()]
    if len(non_empty) < 6:
        return {cat: False for cat in SIX_ELEMENTS}

    heading_re = re.compile(r"^(?:#{1,6}\s+.+|\\(?:sub)*section\*?\{.+\})")
    result: dict[str, bool] = {}
    for cat, keywords in SIX_ELEMENTS.items():
        kws = [kw.lower() for kw in keywords]
        heading_covered = False
        matching_content_lines = 0
        for idx, line in enumerate(non_empty):
            low = line.lower()
            is_heading = bool(heading_re.match(line))
            if is_heading and any(kw in low for kw in kws):
                # Require at least one non-heading body line after the heading
                if idx + 1 < len(non_empty) and not heading_re.match(non_empty[idx + 1]):
                    heading_covered = True
                    break
            elif not is_heading and any(kw in low for kw in kws):
                matching_content_lines += 1
        result[cat] = heading_covered or matching_content_lines >= 2
    return result


def extract_param_rows(draft_text: str) -> list[dict[str, str]]:
    """Extract parameter table rows from both Markdown pipes and LaTeX tabular blocks."""
    rows: list[dict[str, str]] = []
    lines = draft_text.splitlines()
    in_md_table = False
    headers: list[str] = []

    for lineno, line in enumerate(lines, start=1):
        s = line.strip()
        if s.startswith("|") and s.endswith("|"):
            cells = [c.strip() for c in s.strip("|").split("|")]
            if not in_md_table:
                headers = [h.lower() for h in cells]
                in_md_table = True
            elif all(re.fullmatch(r":?-+:?", c.replace(" ", "")) for c in cells if c):
                continue
            elif len(cells) == len(headers):
                row = dict(zip(headers, cells))
                row["_line"] = str(lineno)
                rows.append(row)
        else:
            in_md_table = False
            headers = []

    # Also parse LaTeX tabular environments
    in_tabular = False
    tex_headers: list[str] = []
    for lineno, line in enumerate(lines, start=1):
        s = line.strip()
        if r"\begin{tabular}" in s:
            in_tabular = True
            tex_headers = []
            continue
        if r"\end{tabular}" in s:
            in_tabular = False
            tex_headers = []
            continue
        if not in_tabular or s.startswith("%") or s in {r"\toprule", r"\midrule", r"\bottomrule", r"\hline"}:
            continue
        if "&" in s and r"\\" in s:
            clean_row = s.split(r"\\", 1)[0]
            cells = [c.strip() for c in clean_row.split("&")]
            if not tex_headers:
                tex_headers = [h.lower() for h in cells]
            elif len(cells) == len(tex_headers):
                row = dict(zip(tex_headers, cells))
                row["_line"] = str(lineno)
                rows.append(row)
    return rows


def check_unit_claims(
    draft_text: str,
    raw_index: dict[str, list[dict[str, Any]]],
    si_index: dict[str, list[dict[str, Any]]],
    draft_si_index: dict[str, list[dict[str, Any]]] | None = None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    grounded: list[dict[str, Any]] = []
    ungrounded: list[dict[str, Any]] = []
    draft_idx = draft_si_index or {}

    for lineno, line in enumerate(draft_text.splitlines(), start=1):
        s = line.strip()
        if not s or s.startswith("#") or s.startswith("<!--") or s.startswith("%") or s.startswith("$$"):
            continue
        is_conflict_line = "CONFLICT-" in s
        is_marked_pending = any(tok in s for tok in PENDING_MARKERS)
        cleaned = clean_latex_math_for_extraction(s)
        for m in UNIT_PATTERN.finditer(cleaned):
            num_str, unit = m.group(1), m.group(2)
            matches = lookup_numeric_matches(num_str, unit, raw_index, si_index)
            if not matches and is_conflict_line:
                matches = lookup_numeric_matches(num_str, unit, raw_index, draft_idx)
            entry = {
                "line": lineno,
                "claim": f"{num_str} {unit}",
                "snippet": s[:140],
            }
            if matches:
                entry["matched_evidence_ids"] = [x["id"] for x in matches[:3]]
                grounded.append(entry)
            elif not is_marked_pending:
                ungrounded.append(entry)
    return grounded, ungrounded


def check_param_tables(
    rows: list[dict[str, str]],
    raw_index: dict[str, list[dict[str, Any]]],
    si_index: dict[str, list[dict[str, Any]]],
    valid_ev_ids: set[str] | None = None,
    valid_files: set[str] | None = None,
) -> list[dict[str, Any]]:
    issues: list[dict[str, Any]] = []
    ev_ids = valid_ev_ids or set()
    files = valid_files or set()
    for row in rows:
        joined_keys = " ".join(row.keys())
        if not any(k in joined_keys for k in ("参数", "param", "name", "取值", "value")):
            continue
        source_col = next(
            (v for k, v in row.items() if any(t in k for t in ("来源", "source", "provenance", "依据"))),
            "",
        )
        val_col = next(
            (v for k, v in row.items() if any(t in k for t in ("取值", "value", "数值"))),
            "",
        )
        unit_col = next(
            (v for k, v in row.items() if any(t in k for t in ("单位", "unit"))),
            "",
        )
        line_no = row.get("_line", "?")
        if not source_col or source_col in {"-", "N/A", "无", "--"}:
            issues.append(
                {
                    "line": line_no,
                    "type": "missing_provenance",
                    "detail": f"参数表第 {line_no} 行缺少可追溯来源（需填写文件/行号或 `[待作者确认]`）。",
                }
            )
            continue

        if any(tok in (val_col + " " + source_col) for tok in UNCONFIRMED_MARKERS):
            continue

        if ev_ids or files:
            cited_evs = set(re.findall(r"\bEV-\d{4}\b", source_col))
            has_valid_ev = bool(cited_evs & ev_ids)
            has_valid_file = any(fname and fname in source_col for fname in files)
            if not has_valid_ev and not has_valid_file:
                issues.append(
                    {
                        "line": line_no,
                        "type": "unverified_provenance_ref",
                        "detail": f"参数表第 {line_no} 行来源 `{source_col}` 未匹配任何已扫描文件或有效 EV 编号。",
                    }
                )
                continue

        cleaned_val = clean_latex_math_for_extraction(val_col)
        for m in re.finditer(r"[+-]?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?", cleaned_val):
            if not lookup_numeric_matches(m.group(0), unit_col.strip(), raw_index, si_index):
                issues.append(
                    {
                        "line": line_no,
                        "type": "unverified_table_value",
                        "detail": f"参数表第 {line_no} 行的数值 `{val_col}` 未在原始材料中匹配到记录。",
                    }
                )
    return issues


def check_rhetoric(draft_text: str) -> list[dict[str, Any]]:
    warnings: list[dict[str, Any]] = []
    for lineno, line in enumerate(draft_text.splitlines(), start=1):
        s = line.strip()
        if not s:
            continue
        for phrase in VAGUE_LIMITATION_PHRASES:
            if phrase in s and not any(
                c in s for c in ("当", "大于", "小于", "超过", ">", "<", "失效", "下降", "when", "if ")
            ):
                warnings.append(
                    {
                        "line": lineno,
                        "type": "vague_limitation",
                        "phrase": phrase,
                        "snippet": s[:140],
                    }
                )
        for phrase in ABSOLUTE_CLAIM_PHRASES:
            if phrase in s and not re.search(r"\d", s):
                warnings.append(
                    {
                        "line": lineno,
                        "type": "unsupported_superiority",
                        "phrase": phrase,
                        "snippet": s[:140],
                    }
                )
    return warnings


def render_markdown_report(report: dict[str, Any]) -> str:
    lines = [
        "# 方法与实验章节对齐核验报告",
        "",
        f"- 核验草稿：`{report['draft_file']}`",
        f"- 证据清单：`{report['evidence_file']}`",
        f"- 整体状态：**{report['status']}**",
        f"- 证据引用标记数（`EV-xxxx`）：{report['ev_citation_count']}",
        f"- 待作者确认/冲突标记数：{report['pending_marker_count']}",
        "",
        "## 1. 六大要素覆盖检查",
        "",
        "| 要素 | 是否覆盖 |",
        "|---|---|",
    ]
    for cat, ok in report["six_elements_coverage"].items():
        lines.append(f"| `{cat}` | {'✅ 已覆盖' if ok else '❌ 缺失'} |")

    lines.extend(["", "## 2. 数值与单位溯源结果", ""])
    lines.append(f"- 已匹配原始证据的带单位数值：{len(report['grounded_unit_claims'])} 处")
    lines.append(f"- **未匹配且未标待确认的带单位数值**：{len(report['ungrounded_unit_claims'])} 处")
    for item in report["ungrounded_unit_claims"]:
        lines.append(f"  - 第 {item['line']} 行 `{item['claim']}`：`{item['snippet']}`")

    lines.extend(["", "## 3. 参数表核验问题", ""])
    if report["table_issues"]:
        for iss in report["table_issues"]:
            lines.append(f"- [{iss['type']}] 第 {iss['line']} 行：{iss['detail']}")
    else:
        lines.append("- 未发现参数表缺失来源或数值未对齐问题。")

    lines.extend(["", "## 4. 表述与局限性检查", ""])
    if report["rhetoric_warnings"]:
        for w in report["rhetoric_warnings"]:
            lines.append(f"- [{w['type']}] 第 {w['line']} 行（`{w['phrase']}`）：`{w['snippet']}`")
    else:
        lines.append("- 未发现空泛套话或无数字支撑的绝对化表述。")

    if report.get("parse_errors"):
        lines.extend(["", "## 5. 输入文件解析异常", ""])
        for pe in report["parse_errors"]:
            lines.append(f"- `{pe.get('file')}` ({pe.get('type')}): {pe.get('error')}")

    return "\n".join(lines) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(description="Verify alignment between draft and evidence inventory.")
    parser.add_argument("--draft", required=True, help="Path to drafted Markdown or LaTeX file.")
    parser.add_argument("--evidence", required=True, help="Path to evidence_inventory.json.")
    parser.add_argument("--out-json", default="audit_report.json", help="Output JSON report path.")
    parser.add_argument("--out-md", default="audit_report.md", help="Output Markdown report path.")
    args = parser.parse_args()

    draft_path = Path(args.draft)
    evidence_path = Path(args.evidence)
    draft_text = draft_path.read_text(encoding="utf-8-sig")
    evidence_data = json.loads(evidence_path.read_text(encoding="utf-8-sig"))
    evidence_items = evidence_data.get("evidence_items", [])
    parse_errors = evidence_data.get("parse_errors", [])
    valid_ev_ids = {str(x.get("id")) for x in evidence_items if x.get("id")}
    valid_files: set[str] = set()
    for f in evidence_data.get("scanned_files", []):
        fp = str(f.get("file") or "")
        if fp:
            valid_files.add(fp)
            valid_files.add(Path(fp).name)

    raw_index, si_index, draft_si_index, provenance_mode = build_numeric_index(evidence_items)
    coverage = check_six_elements(draft_text)
    grounded, ungrounded = check_unit_claims(draft_text, raw_index, si_index, draft_si_index)
    table_rows = extract_param_rows(draft_text)
    table_issues = check_param_tables(table_rows, raw_index, si_index, valid_ev_ids, valid_files)
    rhetoric_warnings = check_rhetoric(draft_text)

    ev_citations = len(re.findall(r"\bEV-\d{4}\b", draft_text))
    pending_markers = len(re.findall(r"(GAP-\d{3}|CONFLICT-\d{3}|待作者确认)", draft_text))

    all_covered = all(coverage.values())
    status = (
        "pass"
        if all_covered and not ungrounded and not table_issues
        else "needs_revision"
    )

    report = {
        "schema_version": "method-exp-audit/v1",
        "draft_file": draft_path.as_posix(),
        "evidence_file": evidence_path.as_posix(),
        "provenance_mode": provenance_mode,
        "status": status,
        "ev_citation_count": ev_citations,
        "pending_marker_count": pending_markers,
        "six_elements_coverage": coverage,
        "grounded_unit_claims": grounded,
        "ungrounded_unit_claims": ungrounded,
        "table_issues": table_issues,
        "rhetoric_warnings": rhetoric_warnings,
        "parse_errors": parse_errors,
    }

    out_json = Path(args.out_json)
    out_json.parent.mkdir(parents=True, exist_ok=True)
    out_json.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    out_md = Path(args.out_md)
    out_md.parent.mkdir(parents=True, exist_ok=True)
    out_md.write_text(render_markdown_report(report), encoding="utf-8")

    print(
        json.dumps(
            {
                "status": status,
                "all_six_elements_covered": all_covered,
                "grounded_unit_claims": len(grounded),
                "ungrounded_unit_claims": len(ungrounded),
                "table_issues": len(table_issues),
                "rhetoric_warnings": len(rhetoric_warnings),
                "out_json": out_json.as_posix(),
                "out_md": out_md.as_posix(),
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
