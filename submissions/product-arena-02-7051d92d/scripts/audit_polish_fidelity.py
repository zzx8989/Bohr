#!/usr/bin/env python3
"""Audit polishing fidelity against `manuscript_profile.json` and locked `glossary.json`.

Enforces Writing 02's four core requirements:
1. 没改坏 (Factual Anchor Conservation): 100% preservation of numbers+units, inline
   formulas, citations, and cross-references per sentence.
2. 没改坏 (Epistemic Hedging & Negation Conservation): Detects qualifier drops,
   claim inflation (Level 1/2 -> Level 3), or polarity/negation flips.
3. 说得像 (Terminology & Register Compliance): Checks locked glossary consistency,
   acronym first-use compliance, and residual promotional/colloquial/Chinglish markers.
4. 讲得清 (Sentence-Level Rationale Completeness): Every modified sentence must record
   controlled `edit_types` and non-empty `rationale`.
"""

from __future__ import annotations

import sys

sys.dont_write_bytecode = True

import argparse
from collections import Counter
import json
from pathlib import Path
import re
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from pre_scan_manuscript import (  # noqa: E402
    detect_epistemic_hedges,
    extract_protected_anchors,
    scan_style_diagnostics,
)

ALLOWED_EDIT_TYPES = {
    "grammar_syntax",
    "terminology_consistency",
    "academic_register",
    "minimal_edit_clarity",
    "chinglish_idiomaticity",
    "punctuation_formatting",
}

NEGATION_RE = re.compile(
    r"\b(?:not|never|no|neither|nor|cannot|can't|won't|does not|do not|did not|fails? to|without|lack(?:s|ing)?)\b|"
    r"(?:未|并未|没有|不能|无法|并不|并非|不足以|缺乏|不具)",
    re.IGNORECASE,
)


def _anchor_norms(anchors: dict[str, list[dict[str, Any]]], key: str) -> Counter[str]:
    return Counter(item["norm"] for item in anchors.get(key, []))


def audit_polish(
    profile: dict[str, Any],
    ledger: dict[str, Any],
    glossary: dict[str, Any] | None = None,
) -> dict[str, Any]:
    prof_sents = profile.get("sentences") or []
    prof_map = {s["sentence_id"]: s for s in prof_sents}
    entries = ledger.get("entries") or []
    entry_map = {e["sentence_id"]: e for e in entries if isinstance(e, dict) and e.get("sentence_id")}

    target_register = ledger.get("target_register") or profile.get("target_register") or "journal_paper"
    locked_terms = [
        t
        for t in ((glossary or {}).get("terms") or (glossary or {}).get("locked_terms") or [])
        if isinstance(t, dict) and (t.get("source") or t.get("en")) and (t.get("locked_term") or t.get("zh_locked") or t.get("locked"))
    ]

    findings: list[dict[str, Any]] = []

    def add_finding(severity: str, pillar: str, code: str, sid: str, detail: str) -> None:
        findings.append(
            {"severity": severity, "pillar": pillar, "code": code, "sentence_id": sid, "detail": detail}
        )

    missing_ids = [s["sentence_id"] for s in prof_sents if s["sentence_id"] not in entry_map]
    for mid in missing_ids:
        add_finding("error", "completeness", "MISSING_SENTENCE_ENTRY", mid, f"Sentence {mid} missing from polish_ledger.json.")

    anchors_checked = 0
    anchors_conserved = 0
    modified_count = 0
    unchanged_count = 0
    rationale_complete = 0
    term_checks = 0
    term_passed = 0
    residual_style_count = 0
    confirm_count = 0

    for s in prof_sents:
        sid = s["sentence_id"]
        entry = entry_map.get(sid)
        if not entry:
            continue

        orig = str(s["original"])
        pol = str(entry.get("polished") if entry.get("polished") is not None else orig)
        action = str(entry.get("action") or ("modified" if pol != orig else "unchanged"))
        is_modified = (pol.strip() != orig.strip()) or action == "modified"

        if entry.get("requires_author_confirmation"):
            confirm_count += 1

        if is_modified:
            modified_count += 1
            etypes = entry.get("edit_types") or []
            rat = str(entry.get("rationale") or "").strip()
            invalid_types = [et for et in etypes if et not in ALLOWED_EDIT_TYPES]
            if not etypes:
                add_finding("error", "rationale", "MISSING_EDIT_TYPES", sid, "Modified sentence lacks 'edit_types'.")
            elif invalid_types:
                add_finding("error", "rationale", "INVALID_EDIT_TYPE", sid, f"Invalid edit_types {invalid_types}; allowed={sorted(ALLOWED_EDIT_TYPES)}.")
            if len(rat) < 6:
                add_finding("error", "rationale", "MISSING_RATIONALE", sid, "Modified sentence lacks explanatory 'rationale'.")
            if etypes and not invalid_types and len(rat) >= 6:
                rationale_complete += 1
        else:
            unchanged_count += 1

        # 1. Protected Anchor Conservation ("没改坏")
        orig_anc = s.get("protected_anchors") or extract_protected_anchors(orig)
        pol_anc = extract_protected_anchors(pol)
        for kind in ("numbers_and_units", "formulas", "citations", "cross_refs"):
            o_cnt = _anchor_norms(orig_anc, kind)
            p_cnt = _anchor_norms(pol_anc, kind)
            for norm_val, cnt in o_cnt.items():
                anchors_checked += cnt
                matched = min(cnt, p_cnt.get(norm_val, 0))
                anchors_conserved += matched
                if matched < cnt:
                    add_finding(
                        "error",
                        "factual_anchors",
                        f"DROPPED_OR_ALTERED_{kind.upper()}",
                        sid,
                        f"Protected {kind} anchor '{norm_val}' from original was dropped or altered during polishing.",
                    )

        # 2. Epistemic Hedging & Negation Conservation ("没改坏")
        orig_hedges = s.get("epistemic_hedges") or detect_epistemic_hedges(orig)
        pol_hedges = detect_epistemic_hedges(pol)

        orig_l1 = orig_hedges.get("level1_tentative") or []
        orig_l2 = orig_hedges.get("level2_conditional_correlational") or []
        orig_l3 = orig_hedges.get("level3_strong_causal") or []
        pol_l1 = pol_hedges.get("level1_tentative") or []
        pol_l2 = pol_hedges.get("level2_conditional_correlational") or []
        pol_l3 = pol_hedges.get("level3_strong_causal") or []

        if orig_l1 and not pol_l1 and len(pol_l3) > len(orig_l3):
            add_finding(
                "error",
                "hedging_conservation",
                "CLAIM_INFLATION_L1_TO_L3",
                sid,
                f"Tentative hedge(s) {orig_l1} dropped and upgraded to strong causal claim(s) {pol_l3}.",
            )
        elif orig_l1 and not pol_l1 and not entry.get("requires_author_confirmation"):
            add_finding(
                "error",
                "hedging_conservation",
                "QUALIFIER_DROPPED",
                sid,
                f"Tentative hedge(s) {orig_l1} disappeared in polished text without preserving uncertainty strength.",
            )
        elif orig_l2 and not pol_l2 and len(pol_l3) > len(orig_l3):
            add_finding(
                "error",
                "hedging_conservation",
                "CLAIM_INFLATION_L2_TO_L3",
                sid,
                f"Conditional/correlational hedge(s) {orig_l2} upgraded to causal claim(s) {pol_l3}.",
            )

        orig_neg = len(NEGATION_RE.findall(orig))
        pol_neg = len(NEGATION_RE.findall(pol))
        if orig_neg > 0 and pol_neg == 0:
            add_finding(
                "error",
                "hedging_conservation",
                "NEGATION_DROPPED",
                sid,
                "Original sentence contained explicit negation/scope restriction that disappeared in polished text.",
            )

        # 3. Terminology & Style Register Checks ("说得像")
        for t in locked_terms:
            src_pat = str(t.get("source") or t.get("en") or "").strip()
            locked = str(t.get("locked_term") or t.get("zh_locked") or "").strip()
            forb = [str(f).strip() for f in (t.get("forbidden_variants") or t.get("forbidden_zh") or []) if str(f).strip()]
            if not src_pat or not locked:
                continue
            if re.search(re.escape(src_pat), orig, re.IGNORECASE) or re.search(re.escape(locked), orig, re.IGNORECASE) or any(f in orig for f in forb):
                term_checks += 1
                bad = [
                    f
                    for f in forb
                    if (re.search(rf"\b{re.escape(f)}\b", pol, re.IGNORECASE) if f.isascii() else (f in pol))
                ]
                has_locked = bool(re.search(rf"\b{re.escape(locked)}\b", pol, re.IGNORECASE) if locked.isascii() else (locked in pol))
                if has_locked and not bad:
                    term_passed += 1
                else:
                    add_finding(
                        "error",
                        "terminology",
                        "TERMINOLOGY_DRIFT",
                        sid,
                        f"Polished text failed locked term '{locked}' (forbidden hits={bad}).",
                    )

        diag_after = scan_style_diagnostics(pol, target_register=target_register)
        residual_style_count += len(diag_after)
        for d in diag_after:
            add_finding(
                "warning",
                "register_style",
                f"RESIDUAL_{d['category'].upper()}",
                sid,
                f"Residual style diagnostic '{d['matched']}': {d['hint']}",
            )

    err_cnt = sum(1 for f in findings if f["severity"] == "error")
    warn_cnt = sum(1 for f in findings if f["severity"] == "warning")
    anchor_rate = round(anchors_conserved / anchors_checked, 4) if anchors_checked else 1.0
    term_rate = round(term_passed / term_checks, 4) if term_checks else 1.0
    rationale_rate = round(rationale_complete / modified_count, 4) if modified_count else 1.0

    status = "pass" if err_cnt == 0 else "needs_revision"
    return {
        "schema_version": "academic-polish-audit/v1",
        "source_file": profile.get("source_file"),
        "target_register": target_register,
        "status": status,
        "error_count": err_cnt,
        "warning_count": warn_cnt,
        "metrics": {
            "total_sentences": len(prof_sents),
            "modified_sentences": modified_count,
            "unchanged_sentences": unchanged_count,
            "anchor_conservation_rate": anchor_rate,
            "anchors_conserved": anchors_conserved,
            "anchors_total": anchors_checked,
            "terminology_consistency_rate": term_rate,
            "rationale_completeness_rate": rationale_rate,
            "residual_style_warnings": residual_style_count,
            "author_confirmations_flagged": confirm_count,
        },
        "findings": findings,
    }


def render_audit_markdown(audit: dict[str, Any]) -> str:
    m = audit["metrics"]
    lines = [
        "# 学术语言润色保真度审计报告",
        "",
        f"- **源稿件**：`{audit.get('source_file')}` | **目标语域**：`{audit.get('target_register')}`",
        f"- **审计结论**：`{audit['status']}`（错误：`{audit['error_count']}`，警告：`{audit['warning_count']}`）",
        "",
        "## 1. 四维质量指标总览",
        "",
        "| 维度 | 核心指标 | 实测值 |",
        "|---|---|---|",
        f"| **改得对/最小编辑** | 修改句数 / 总句数 | `{m['modified_sentences']} / {m['total_sentences']}`（保留原句 `{m['unchanged_sentences']}` 句） |",
        f"| **没改坏（硬事实）** | 数值/公式/引用/图表锚点守恒率 | `{m['anchor_conservation_rate']*100:.1f}%`（`{m['anchors_conserved']}/{m['anchors_total']}`） |",
        f"| **说得像（术语/语域）** | 锁定术语一致率 / 残留表达告警 | `{m['terminology_consistency_rate']*100:.1f}%` / `{m['residual_style_warnings']}` 条 |",
        f"| **讲得清（修改理由）** | 改句类型与理由完备率 | `{m['rationale_completeness_rate']*100:.1f}%`（需作者确认 `{m['author_confirmations_flagged']}` 处） |",
        "",
        "## 2. 审计问题明细",
        "",
    ]
    if not audit["findings"]:
        lines.append("- 未发现硬事实丢失、限定强度升级（Claim Inflation）、术语漂移或缺失理由。")
    else:
        for f in audit["findings"]:
            lines.append(
                f"- **[{f['severity'].upper()}] `{f['code']}`** (`{f['sentence_id']}`, pillar=`{f['pillar']}`): {f['detail']}"
            )
    return "\n".join(lines) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(description="Audit academic language polishing fidelity and hedging conservation.")
    parser.add_argument("--profile", required=True, help="Path to manuscript_profile.json.")
    parser.add_argument("--ledger", required=True, help="Path to polish_ledger.json.")
    parser.add_argument("--glossary", default=None, help="Optional path to locked glossary.json.")
    parser.add_argument("--out-json", required=True, help="Output path for polish_audit.json.")
    parser.add_argument("--out-md", required=True, help="Output path for polish_audit.md.")
    parser.add_argument("--strict", action="store_true", help="Exit with code 1 when error_count > 0.")
    args = parser.parse_args()

    profile = json.loads(Path(args.profile).read_text(encoding="utf-8-sig"))
    ledger = json.loads(Path(args.ledger).read_text(encoding="utf-8-sig"))
    glossary = json.loads(Path(args.glossary).read_text(encoding="utf-8-sig")) if args.glossary and Path(args.glossary).exists() else None

    audit = audit_polish(profile, ledger, glossary=glossary)

    p_json = Path(args.out_json)
    p_md = Path(args.out_md)
    p_json.parent.mkdir(parents=True, exist_ok=True)
    p_md.parent.mkdir(parents=True, exist_ok=True)
    p_json.write_text(json.dumps(audit, ensure_ascii=False, indent=2), encoding="utf-8")
    p_md.write_text(render_audit_markdown(audit), encoding="utf-8")

    print(
        json.dumps(
            {
                "status": audit["status"],
                "error_count": audit["error_count"],
                "warning_count": audit["warning_count"],
                "metrics": audit["metrics"],
                "out_json": p_json.as_posix(),
                "out_md": p_md.as_posix(),
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    if args.strict and audit["error_count"] > 0:
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
