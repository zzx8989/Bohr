#!/usr/bin/env python3
"""Audit structured literature notes (`literature_notes.json`) against `paper_skeleton.json`.

Enforces Reading 10's four pillars:
1. 对得上 (Section Alignment): `section_summaries` follow native `sections` order in
   `paper_skeleton.json`, cover core sections, and state `argument_role` & `transition_to_next`.
2. 留得住 (Structured Paper Card): `paper_card` captures `research_question`,
   `data_or_specimens`, `method_and_setup`, `validity_preconditions`,
   `key_quantitative_findings`, `concrete_limitations`, and explicit `unreported_items`
   (`machine_verified` vs `needs_manual_check` / `not_reported`).
3. 找得回 (Fine-Grained Anchor & Numeric Grounding): Every note anchor resolves to
   `valid_anchor_index`, and numbers in quantitative claims exist in the bound passages/tables.
4. 用得上 (Searchable Knowledge Units): Consistent canonical keys, alias deduplication,
   and intra-paper contradiction detection across `knowledge_units`.
"""

from __future__ import annotations

import sys

sys.dont_write_bytecode = True

import argparse
import json
import re
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

NUMBER_RE = re.compile(r"(?<![A-Za-z0-9_])[-+]?\d+(?:,\d{3})*(?:\.\d+)?(?![0-9.])")
STRUCTURAL_POINTER_RE = re.compile(
    r"(?:"
    r"\b(?:Section|Sections|Sec\.?|Fig\.?|Figures?|Table|Tables|Tab\.?|Eq\.?|Eqs\.?|Equation|Equations|Appendix|Ref\.?|Refs\.?|p\.|pp\.|pdf\s+p\.)\s*\(?[S]?\d+(?:[.\-]\d+)*[a-zA-Z]?\)?|"
    r"\b(?:P|SEC|FIG|TAB|KU)-\d+\b|"
    r"\bL\d+(?:-L\d+)?\b|"
    r"(?:第\s*\d+(?:\.\d+)*\s*[章节]|(?:图|表|公式|式)\s*\(?\d+(?:[.\-]\d+)*[a-zA-Z]?\)?)"
    r")",
    re.IGNORECASE,
)
ALLOWED_VERIFICATION_STATUSES = {"machine_verified", "needs_manual_check", "not_reported"}


def extract_numbers(text: str, strip_structural: bool = False) -> set[str]:
    target = STRUCTURAL_POINTER_RE.sub(" ", text or "") if strip_structural else (text or "")
    out: set[str] = set()
    for raw in NUMBER_RE.findall(target):
        cleaned = raw.replace(",", "").lstrip("+")
        try:
            val = float(cleaned)
            out.add(str(int(val)) if val.is_integer() else f"{val:g}")
        except ValueError:
            continue
    return out


def norm_key(s: str) -> str:
    return re.sub(r"[^a-z0-9\u4e00-\u9fff]+", "", (s or "").lower())


def build_anchor_lookup(skeleton: dict[str, Any]) -> tuple[dict[str, set[str]], dict[str, str]]:
    """Map every valid anchor (and alias) to canonical anchor ID and its numeric tokens."""
    anchor_nums: dict[str, set[str]] = {}
    alias_to_canon: dict[str, str] = {}

    for p in skeleton.get("paragraphs") or []:
        aid = p.get("anchor_id")
        if aid:
            nums = set(str(x) for x in (p.get("numbers_in_text") or []))
            nums |= extract_numbers(p.get("text") or "")
            anchor_nums[aid] = nums
            alias_to_canon[aid] = aid
        spid = p.get("source_paragraph_id")
        if spid:
            alias_to_canon[spid] = aid or spid
            anchor_nums.setdefault(spid, set()).update(extract_numbers(p.get("text") or ""))

    for s in skeleton.get("sections") or []:
        sid = s.get("section_id")
        if sid:
            alias_to_canon[sid] = sid
            sec_nums: set[str] = extract_numbers(s.get("title") or "")
            for pid in s.get("paragraph_ids") or []:
                sec_nums |= anchor_nums.get(pid, set())
            anchor_nums[sid] = sec_nums

    for ft in skeleton.get("figures_and_tables") or []:
        fid = ft.get("anchor_id")
        if fid:
            nums = set(str(x) for x in (ft.get("numbers_in_text") or []))
            nums |= extract_numbers(ft.get("caption") or "")
            for row in ft.get("rows") or []:
                nums |= extract_numbers(json.dumps(row, ensure_ascii=False))
            anchor_nums[fid] = nums
            alias_to_canon[fid] = fid
            for al in ft.get("aliases") or []:
                alias_to_canon[al] = fid

    v_idx = skeleton.get("valid_anchor_index") or {}
    for al, target in (v_idx.get("figure_and_table_aliases") or {}).items():
        alias_to_canon[al] = target
    for pid in v_idx.get("paragraph_anchors") or []:
        alias_to_canon.setdefault(pid, pid)
        anchor_nums.setdefault(pid, set())
    for sid in v_idx.get("section_anchors") or []:
        alias_to_canon.setdefault(sid, sid)
        anchor_nums.setdefault(sid, set())

    return anchor_nums, alias_to_canon


def audit_notes(notes: dict[str, Any], skeleton: dict[str, Any]) -> dict[str, Any]:
    anchor_nums, alias_to_canon = build_anchor_lookup(skeleton)
    findings: list[dict[str, Any]] = []
    pillar_errors = {"section_alignment": 0, "paper_card": 0, "anchor_grounding": 0, "knowledge_units": 0}

    def add_finding(severity: str, pillar: str, code: str, target: str, message: str) -> None:
        findings.append(
            {"severity": severity, "pillar": pillar, "code": code, "target": target, "message": message}
        )
        if severity == "error":
            pillar_errors[pillar] += 1

    # --- 1. 对得上: Native Section Order & Argumentative Flow ---
    skel_sections = skeleton.get("sections") or []
    core_secs = [s for s in skel_sections if s.get("is_core_section", True) and (s.get("paragraph_count") or 0) > 0]
    if not core_secs:
        core_secs = [s for s in skel_sections if (s.get("paragraph_count") or 0) > 0]

    expected_sec_order = {s["section_id"]: idx for idx, s in enumerate(skel_sections) if s.get("section_id")}
    sec_summaries = notes.get("section_summaries") or []
    if not isinstance(sec_summaries, list) or not sec_summaries:
        add_finding("error", "section_alignment", "EMPTY_SECTION_SUMMARIES", "section_summaries", "section_summaries must cover the paper's sections in original order.")
        sec_summaries = []

    covered_sec_ids: set[str] = set()
    prev_order = -1
    sec_missing_transition = 0
    for idx, ss in enumerate(sec_summaries, start=1):
        sid = str(ss.get("section_id") or "").strip()
        tag = sid or f"section_summaries[{idx}]"
        if sid not in expected_sec_order:
            add_finding("error", "section_alignment", "UNKNOWN_SECTION_ID", tag, f"Section '{sid}' does not exist in paper_skeleton.json.")
        else:
            covered_sec_ids.add(sid)
            ord_idx = expected_sec_order[sid]
            if ord_idx < prev_order:
                add_finding(
                    "error",
                    "section_alignment",
                    "SECTION_ORDER_VIOLATION",
                    tag,
                    f"Section '{sid}' appears out of the paper's native argumentative order.",
                )
            prev_order = ord_idx

        if not str(ss.get("argument_role") or "").strip():
            add_finding("warning", "section_alignment", "MISSING_ARGUMENT_ROLE", tag, "Missing 'argument_role' describing section function in paper logic.")
        if idx < len(sec_summaries) and not str(ss.get("transition_to_next") or "").strip():
            sec_missing_transition += 1

        if not (ss.get("anchors") or []):
            add_finding("error", "anchor_grounding", "SECTION_MISSING_ANCHORS", tag, f"Section summary '{tag}' has no provenance anchors.")

    if sec_missing_transition > 0:
        add_finding(
            "warning",
            "section_alignment",
            "MISSING_INTER_SECTION_TRANSITIONS",
            "section_summaries",
            f"{sec_missing_transition} non-final section(s) omit 'transition_to_next'.",
        )

    missing_core = [s["section_id"] for s in core_secs if s.get("section_id") not in covered_sec_ids]
    if missing_core:
        add_finding(
            "error",
            "section_alignment",
            "MISSING_CORE_SECTIONS",
            "section_summaries",
            f"Core section(s) from paper_skeleton.json omitted in notes: {missing_core}.",
        )

    # --- 2. 留得住: Structured Paper Card & Preconditions ---
    card = notes.get("paper_card") or {}
    required_card_fields = [
        "research_question",
        "data_or_specimens",
        "method_and_setup",
        "validity_preconditions",
        "key_quantitative_findings",
        "concrete_limitations",
        "unreported_items",
    ]
    missing_card_fields = [f for f in required_card_fields if f not in card or card[f] in (None, "", [])]
    # Note: unreported_items can legitimately be an empty list ONLY if explicitly present as list; allow [] for unreported_items
    missing_card_fields = [
        f for f in required_card_fields
        if f not in card or (f != "unreported_items" and card[f] in (None, "", [])) or (f == "unreported_items" and not isinstance(card[f], list))
    ]
    if missing_card_fields:
        add_finding(
            "error",
            "paper_card",
            "INCOMPLETE_PAPER_CARD",
            "paper_card",
            f"paper_card missing required comparable fields: {missing_card_fields}.",
        )

    # Check quantitative findings anchors and numeric grounding
    def check_anchored_entry(
        entry: Any,
        owner: str,
        text_fields: tuple[str, ...],
        check_numbers: bool = True,
    ) -> tuple[int, int]:
        if not isinstance(entry, dict):
            add_finding("error", "anchor_grounding", "MALFORMED_NOTE_ENTRY", owner, "Anchored entry must be an object.")
            return 0, 1
        raw_anchors = entry.get("anchors") or []
        if not isinstance(raw_anchors, list) or not raw_anchors:
            add_finding("error", "anchor_grounding", "MISSING_ANCHORS", owner, f"{owner} lacks provenance anchors.")
            return 0, 1

        resolved: list[str] = []
        bad_anchors: list[str] = []
        for a in raw_anchors:
            astr = str(a).strip()
            if astr in alias_to_canon:
                resolved.append(alias_to_canon[astr])
            else:
                bad_anchors.append(astr)
        if bad_anchors:
            add_finding(
                "error",
                "anchor_grounding",
                "NONEXISTENT_ANCHOR",
                owner,
                f"{owner} cites nonexistent anchor(s) {bad_anchors} not in paper_skeleton.json.",
            )
            return 0, 1

        if check_numbers:
            ver_status = str(entry.get("verification_status") or "machine_verified")
            if ver_status not in {"not_reported", "unreported_in_source"}:
                combined_claim = " ".join(str(entry.get(tf) or "") for tf in text_fields)
                claim_nums = extract_numbers(combined_claim, strip_structural=True)
                if claim_nums:
                    bound_nums: set[str] = set()
                    for rid in resolved:
                        bound_nums |= anchor_nums.get(rid, set())
                    missing_nums = sorted(claim_nums - bound_nums)
                    if missing_nums:
                        add_finding(
                            "error",
                            "anchor_grounding",
                            "UNGROUNDED_NUMERIC_CLAIM",
                            owner,
                            f"{owner} cites numeric value(s) {missing_nums} absent from bound anchor(s) {resolved}.",
                        )
                        return 0, 1
        return 1, 0

    total_grounded_checks = 0
    passed_grounded_checks = 0
    ver_breakdown: Counter[str] = Counter()
    findings_total = 0
    findings_with_precond = 0
    has_paper_preconds = bool(card.get("validity_preconditions"))

    for idx, ss in enumerate(sec_summaries, start=1):
        sid = ss.get("section_id") or f"SEC-{idx}"
        p, e = check_anchored_entry(ss, f"section_summaries[{sid}]", ("summary", "key_takeaway"), check_numbers=True)
        total_grounded_checks += p + e
        passed_grounded_checks += p

    for field in ("research_question", "data_or_specimens", "method_and_setup", "validity_preconditions", "key_quantitative_findings", "concrete_limitations"):
        val = card.get(field)
        items_list = [val] if isinstance(val, dict) else (val if isinstance(val, list) else [])
        for idx, item in enumerate(items_list, start=1):
            owner_tag = f"paper_card.{field}" if isinstance(val, dict) else f"paper_card.{field}[{idx}]"
            p, e = check_anchored_entry(
                item,
                owner_tag,
                ("statement", "value", "summary", "precondition", "limitation", "metric"),
                check_numbers=(field == "key_quantitative_findings"),
            )
            total_grounded_checks += p + e
            passed_grounded_checks += p
            if isinstance(item, dict):
                vs = str(item.get("verification_status") or "").strip()
                if vs in ALLOWED_VERIFICATION_STATUSES:
                    ver_breakdown[vs] += 1
                else:
                    ver_breakdown["unclassified"] += 1
                    add_finding(
                        "warning",
                        "paper_card",
                        "UNCLASSIFIED_VERIFICATION_STATUS",
                        owner_tag,
                        f"{owner_tag} has verification_status='{vs}'; expected one of {sorted(ALLOWED_VERIFICATION_STATUSES)}.",
                    )
                if field == "key_quantitative_findings":
                    findings_total += 1
                    if item.get("preconditions") or item.get("conditions") or has_paper_preconds:
                        findings_with_precond += 1
                    else:
                        add_finding(
                            "warning",
                            "paper_card",
                            "MISSING_PRECONDITION_BINDING",
                            owner_tag,
                            f"{owner_tag} has no bound validity preconditions.",
                        )

    for u in card.get("unreported_items") or []:
        if isinstance(u, dict):
            us = str(u.get("status") or "not_reported").strip()
            ver_breakdown[us if us in ALLOWED_VERIFICATION_STATUSES else "not_reported"] += 1

    # --- 4. 用得上: Searchable Knowledge Units & Dedup/Contradiction Check ---
    kus = notes.get("knowledge_units") or []
    if not isinstance(kus, list) or not kus:
        add_finding("error", "knowledge_units", "EMPTY_KNOWLEDGE_UNITS", "knowledge_units", "knowledge_units must be a non-empty list of searchable items.")
        kus = []

    seen_ku_ids: set[str] = set()
    term_entries: dict[str, list[dict[str, Any]]] = defaultdict(list)

    for idx, ku in enumerate(kus, start=1):
        uid = str(ku.get("unit_id") or f"KU-{idx:04d}")
        if uid in seen_ku_ids:
            add_finding("error", "knowledge_units", "DUPLICATE_UNIT_ID", uid, f"Duplicate knowledge unit_id '{uid}'.")
        seen_ku_ids.add(uid)

        cterm = str(ku.get("canonical_term") or "").strip()
        utype = str(ku.get("unit_type") or "").strip()
        claim = str(ku.get("definition_or_claim") or "").strip()
        if not cterm or not utype or not claim:
            add_finding("error", "knowledge_units", "INCOMPLETE_KNOWLEDGE_UNIT", uid, "Knowledge unit requires 'canonical_term', 'unit_type', and 'definition_or_claim'.")
        else:
            tkey = norm_key(cterm)
            term_entries[tkey].append(ku)

        p, e = check_anchored_entry(ku, f"knowledge_units[{uid}]", ("definition_or_claim", "conditions"), check_numbers=True)
        total_grounded_checks += p + e
        passed_grounded_checks += p

    # Duplicate / synonymous canonical term & intra-paper numeric conflict check
    alias_owners: dict[str, list[str]] = defaultdict(list)
    for ku in kus:
        uid = str(ku.get("unit_id") or "")
        for al in ku.get("aliases") or []:
            akey = norm_key(str(al))
            if akey and len(akey) >= 3:
                alias_owners[akey].append(uid)

    for tkey, grp in term_entries.items():
        if len(grp) > 1:
            claims = [norm_key(str(g.get("definition_or_claim") or "")) for g in grp]
            if len(set(claims)) < len(claims):
                add_finding(
                    "warning",
                    "knowledge_units",
                    "DUPLICATE_KNOWLEDGE_UNIT_TERM",
                    tkey,
                    f"Canonical term '{grp[0].get('canonical_term')}' appears {len(grp)} times with duplicate claims; merge or differentiate by condition.",
                )
            else:
                cond_groups: dict[str, list[set[str]]] = defaultdict(list)
                for g in grp:
                    ck = norm_key(str(g.get("conditions") or ""))
                    cnums = extract_numbers(str(g.get("definition_or_claim") or ""), strip_structural=True)
                    if cnums:
                        cond_groups[ck].append(cnums)
                for ck, num_sets in cond_groups.items():
                    if len(num_sets) > 1 and any(ns != num_sets[0] for ns in num_sets[1:]):
                        add_finding(
                            "warning",
                            "knowledge_units",
                            "POTENTIAL_INTRA_PAPER_NUMERIC_CONFLICT",
                            tkey,
                            f"Canonical term '{grp[0].get('canonical_term')}' reports differing numbers under matching conditions; verify regime boundary.",
                        )

    err_cnt = sum(1 for f in findings if f["severity"] == "error")
    warn_cnt = sum(1 for f in findings if f["severity"] == "warning")
    anchor_rate = round(passed_grounded_checks / total_grounded_checks, 4) if total_grounded_checks else 0.0
    sec_cov_rate = round(len(covered_sec_ids & {s["section_id"] for s in core_secs}) / len(core_secs), 4) if core_secs else 1.0
    precond_rate = round(findings_with_precond / findings_total, 4) if findings_total else 1.0

    status = "pass" if err_cnt == 0 else "needs_revision"
    return {
        "schema_version": "literature-notes-audit/v2",
        "source_file": skeleton.get("source_file"),
        "status": status,
        "error_count": err_cnt,
        "warning_count": warn_cnt,
        "metrics": {
            "core_section_coverage_rate": sec_cov_rate,
            "anchor_and_numeric_grounding_rate": anchor_rate,
            "grounded_checks_passed": passed_grounded_checks,
            "grounded_checks_total": total_grounded_checks,
            "precondition_binding_rate": precond_rate,
            "knowledge_unit_count": len(kus),
            "unreported_item_count": len(card.get("unreported_items") or []),
            "verification_status_breakdown": dict(ver_breakdown),
        },
        "pillar_errors": pillar_errors,
        "findings": findings,
    }


def render_audit_md(audit: dict[str, Any]) -> str:
    m = audit["metrics"]
    lines = [
        "# 文献总结与结构化笔记核验报告",
        "",
        f"- **源文献**：`{audit.get('source_file')}`",
        f"- **核验状态**：`{audit['status']}`（错误：`{audit['error_count']}`，警告：`{audit['warning_count']}`）",
        "",
        "## 1. 四维质量指标",
        "",
        "| 维度 | 指标 | 实测值 |",
        "|---|---|---|",
        f"| **对得上（章节对齐）** | 核心章节原序覆盖率 | `{m['core_section_coverage_rate'] * 100:.1f}%` |",
        f"| **找得回（锚点与数值）** | 锚点及数值核验通过率 | `{m['anchor_and_numeric_grounding_rate'] * 100:.1f}%`（`{m['grounded_checks_passed']}/{m['grounded_checks_total']}`） |",
        f"| **留得住（前提与边界）** | 结论前提绑定率 / 核验状态分布 / 未报告项 | `{m.get('precondition_binding_rate', 1.0) * 100:.1f}%` / `{m.get('verification_status_breakdown', {})}` / `{m['unreported_item_count']}` 项 |",
        f"| **用得上（可检索单元）** | 知识点条目数 | `{m['knowledge_unit_count']}` |",
        "",
        "## 2. 核验发现明细",
        "",
    ]
    if not audit["findings"]:
        lines.append("- 未发现章节顺序错位、无锚点论断、编造数值或字段缺失。")
    else:
        for f in audit["findings"]:
            lines.append(
                f"- **[{f['severity'].upper()}] `{f['code']}`** (`{f['target']}`, pillar=`{f['pillar']}`): {f['message']}"
            )
    return "\n".join(lines) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(description="Audit structured literature notes against paper_skeleton.json.")
    parser.add_argument("--skeleton", required=True, help="Path to paper_skeleton.json.")
    parser.add_argument("--notes", required=True, help="Path to literature_notes.json.")
    parser.add_argument("--out-json", required=True, help="Output path for notes_audit.json.")
    parser.add_argument("--out-md", required=True, help="Output path for notes_audit.md.")
    parser.add_argument("--strict", action="store_true", help="Exit with code 1 if error_count > 0.")
    args = parser.parse_args()

    skeleton = json.loads(Path(args.skeleton).read_text(encoding="utf-8-sig"))
    notes = json.loads(Path(args.notes).read_text(encoding="utf-8-sig"))
    audit = audit_notes(notes, skeleton)

    p_json = Path(args.out_json)
    p_md = Path(args.out_md)
    p_json.parent.mkdir(parents=True, exist_ok=True)
    p_md.parent.mkdir(parents=True, exist_ok=True)
    p_json.write_text(json.dumps(audit, ensure_ascii=False, indent=2), encoding="utf-8")
    p_md.write_text(render_audit_md(audit), encoding="utf-8")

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
