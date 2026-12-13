#!/usr/bin/env python3
"""Audit structured literature notes (`literature_notes.json`) against `paper_skeleton.json`.

Enforces Reading 10's four pillars via shared `notes_common` SSOT:
1. 对得上 (Section Alignment): `section_summaries` follow native `sections` order in
   `paper_skeleton.json`, cover core sections, and state `argument_role` & `transition_to_next`.
2. 留得住 (Structured Paper Card): `paper_card` captures all 7 comparable elements, binds
   per-finding preconditions, and honestly tracks `machine_verified` vs `needs_manual_check` / `not_reported`.
3. 找得回 (Fine-Grained Anchor, Unit & Comparator Grounding): Every cited anchor (including
   `checked_anchors` and `precondition_anchors`) resolves in `valid_anchor_index`, and values,
   units, and comparators in claims exist in the bound passages/tables.
4. 用得上 (Searchable Knowledge Units): Consistent canonical keys across all Unicode scripts,
   alias deduplication, and intra-paper contradiction detection across `knowledge_units`.
"""

from __future__ import annotations

import sys

sys.dont_write_bytecode = True

import argparse
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from notes_common import (  # noqa: E402
    ALLOWED_VERIFICATION_STATUSES,
    NotesDataError,
    atomic_write_text,
    build_anchor_lookup,
    extract_numeric_mentions,
    norm_key,
    require_dict,
    strict_json_dumps,
    strict_json_read,
)


def audit_notes(notes: dict[str, Any], skeletons: dict[str, Any] | list[dict[str, Any]]) -> dict[str, Any]:
    skel_list = [skeletons] if isinstance(skeletons, dict) else list(skeletons)
    multi = len(skel_list) > 1
    anchor_nums, alias_to_canon, anchor_units, anchor_comps = build_anchor_lookup(skel_list)

    findings: list[dict[str, Any]] = []
    pillar_errors = {"section_alignment": 0, "paper_card": 0, "anchor_grounding": 0, "knowledge_units": 0}

    def add_finding(severity: str, pillar: str, code: str, target: str, message: str) -> None:
        findings.append(
            {"severity": severity, "pillar": pillar, "code": code, "target": target, "message": message}
        )
        if severity == "error":
            pillar_errors[pillar] += 1

    # --- 1. 对得上: Native Section Order & Argumentative Flow ---
    expected_sec_order: dict[str, int] = {}
    core_secs: list[dict[str, Any]] = []
    total_paragraphs = 0
    ord_counter = 0
    for doc_idx, sk in enumerate(skel_list, start=1):
        if not isinstance(sk, dict):
            continue
        total_paragraphs += len(sk.get("paragraphs") or [])
        for s in sk.get("sections") or []:
            if not isinstance(s, dict):
                continue
            raw_sid = s.get("section_id")
            if not raw_sid:
                continue
            sid = f"DOC{doc_idx}:{raw_sid}" if multi else str(raw_sid)
            expected_sec_order[sid] = ord_counter
            ord_counter += 1
            if s.get("is_core_section", True) and (s.get("paragraph_count") or 0) > 0:
                core_secs.append({**s, "section_id": sid})

    if not core_secs and total_paragraphs > 0:
        add_finding(
            "warning",
            "section_alignment",
            "NO_CORE_SECTIONS_IN_SKELETON",
            "paper_skeleton.sections",
            "Skeleton has paragraphs but zero recognized core sections; coverage rate cannot be credited as 100%.",
        )

    sec_summaries_raw = notes.get("section_summaries")
    if not isinstance(sec_summaries_raw, list) or not sec_summaries_raw:
        add_finding("error", "section_alignment", "EMPTY_SECTION_SUMMARIES", "section_summaries", "section_summaries must cover the paper's sections in original order.")
        sec_summaries: list[Any] = []
    else:
        sec_summaries = sec_summaries_raw

    covered_sec_ids: set[str] = set()
    prev_order = -1
    sec_missing_transition = 0
    for idx, ss in enumerate(sec_summaries, start=1):
        if not isinstance(ss, dict):
            add_finding(
                "error",
                "section_alignment",
                "MALFORMED_NOTE_ENTRY",
                f"section_summaries[{idx}]",
                "Section summary entry must be a JSON object.",
            )
            continue
        raw_sid = str(ss.get("section_id") or "").strip()
        sid = alias_to_canon.get(raw_sid, raw_sid)
        tag = sid or f"section_summaries[{idx}]"
        if sid not in expected_sec_order:
            add_finding("error", "section_alignment", "UNKNOWN_SECTION_ID", tag, f"Section '{raw_sid}' does not exist in paper_skeleton.json.")
        else:
            if sid in covered_sec_ids:
                add_finding("warning", "section_alignment", "DUPLICATE_SECTION_SUMMARY", tag, f"Section '{sid}' appears multiple times in section_summaries.")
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

    # --- 2. 留得住 & 3. 找得回: Grounding Helper ---
    def _resolve_anchors(raw_anchors: Any, owner: str) -> tuple[list[str] | None, list[str]]:
        if not isinstance(raw_anchors, list) or not raw_anchors:
            return None, []
        resolved: list[str] = []
        bad: list[str] = []
        for a in raw_anchors:
            astr = str(a).strip()
            if astr in alias_to_canon:
                resolved.append(alias_to_canon[astr])
            else:
                bad.append(astr)
        return resolved, bad

    def _verify_text_grounding(
        text: str,
        resolved_anchors: list[str],
        owner: str,
        ver_status: str,
    ) -> bool:
        """Check value, unit, and comparator consistency against bound anchors. Returns True if passed."""
        if ver_status in {"not_reported", "unreported_in_source"}:
            return True
        mentions = extract_numeric_mentions(text, strip_structural=True)
        if not mentions:
            return True

        bound_nums: set[str] = set()
        bound_units: set[tuple[str, str]] = set()
        bound_comps: dict[tuple[str, str | None], set[str]] = {}
        for rid in resolved_anchors:
            bound_nums |= anchor_nums.get(rid, set())
            bound_units |= anchor_units.get(rid, set())
            for ck, cv in anchor_comps.get(rid, {}).items():
                bound_comps.setdefault(ck, set()).update(cv)

        missing_nums = sorted({num for num, _u, _c in mentions} - bound_nums)
        missing_units = sorted(
            {
                f"{num} {unit}"
                for num, unit, _c in mentions
                if unit is not None and num in bound_nums and (num, unit) not in bound_units
            }
        )
        comp_conflicts: list[str] = []
        for num, unit, comp in mentions:
            if comp is None:
                continue
            src_c = bound_comps.get((num, unit)) if unit is not None else None
            if not src_c:
                src_c = bound_comps.get((num, None))
            if src_c and comp not in src_c:
                comp_conflicts.append(f"{comp} {num}{(' ' + unit) if unit else ''}")

        if not (missing_nums or missing_units or comp_conflicts):
            return True

        if ver_status == "needs_manual_check" and not comp_conflicts:
            add_finding(
                "warning",
                "anchor_grounding",
                "MANUAL_CHECK_NUMERIC_UNVERIFIED_IN_TEXT",
                owner,
                f"{owner} (needs_manual_check) cites value/unit(s) absent from text layer of {resolved_anchors}: "
                f"nums={missing_nums}, units={missing_units}; manual confirmation required.",
            )
            return True

        if missing_nums:
            add_finding(
                "error",
                "anchor_grounding",
                "UNGROUNDED_NUMERIC_CLAIM",
                owner,
                f"{owner} cites numeric value(s) {missing_nums} absent from bound anchor(s) {resolved_anchors}.",
            )
        if missing_units:
            add_finding(
                "error",
                "anchor_grounding",
                "UNGROUNDED_UNIT_MISMATCH",
                owner,
                f"{owner} cites unit(s) {missing_units} inconsistent with bound anchor(s) {resolved_anchors}.",
            )
        if comp_conflicts:
            add_finding(
                "error",
                "anchor_grounding",
                "UNGROUNDED_COMPARATOR_CONFLICT",
                owner,
                f"{owner} reverses/conflicts comparator polarity {comp_conflicts} against bound anchor(s) {resolved_anchors}.",
            )
        return False

    def check_anchored_entry(
        entry: Any,
        owner: str,
        text_fields: tuple[str, ...],
        check_numbers: bool = True,
        require_explicit_status: bool = False,
    ) -> tuple[int, int]:
        if not isinstance(entry, dict):
            add_finding("error", "anchor_grounding", "MALFORMED_NOTE_ENTRY", owner, "Anchored entry must be a JSON object.")
            return 0, 1

        raw_status = entry.get("verification_status")
        if raw_status is not None and str(raw_status).strip() != "":
            vs = str(raw_status).strip()
            if vs not in ALLOWED_VERIFICATION_STATUSES:
                add_finding(
                    "error",
                    "paper_card",
                    "UNCLASSIFIED_VERIFICATION_STATUS",
                    owner,
                    f"{owner} has invalid verification_status='{vs}'; expected one of {list(ALLOWED_VERIFICATION_STATUSES)}.",
                )
                return 0, 1
        elif require_explicit_status:
            add_finding(
                "warning",
                "paper_card",
                "UNCLASSIFIED_VERIFICATION_STATUS",
                owner,
                f"{owner} omits 'verification_status'; expected one of {list(ALLOWED_VERIFICATION_STATUSES)}.",
            )
            vs = "machine_verified"
        else:
            vs = "machine_verified"

        resolved, bad_anchors = _resolve_anchors(entry.get("anchors"), owner)
        if resolved is None:
            add_finding("error", "anchor_grounding", "MISSING_ANCHORS", owner, f"{owner} lacks provenance anchors.")
            return 0, 1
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
            combined_claim = " ".join(str(entry.get(tf) or "") for tf in text_fields)
            if not _verify_text_grounding(combined_claim, resolved, owner, vs):
                return 0, 1
        return 1, 0

    card_raw = notes.get("paper_card")
    if not isinstance(card_raw, dict):
        add_finding("error", "paper_card", "INCOMPLETE_PAPER_CARD", "paper_card", "paper_card must be a JSON object.")
        card: dict[str, Any] = {}
    else:
        card = card_raw

    required_card_fields = [
        "research_question",
        "data_or_specimens",
        "method_and_setup",
        "validity_preconditions",
        "key_quantitative_findings",
        "concrete_limitations",
        "unreported_items",
    ]
    missing_card_fields = [
        f
        for f in required_card_fields
        if f not in card
        or (f != "unreported_items" and card[f] in (None, "", []))
        or (f == "unreported_items" and not isinstance(card[f], list))
    ]
    if missing_card_fields:
        add_finding(
            "error",
            "paper_card",
            "INCOMPLETE_PAPER_CARD",
            "paper_card",
            f"paper_card missing required comparable fields: {missing_card_fields}.",
        )

    # Collect valid anchors from paper-level preconditions & limitations for optional fallback checks on finding metadata
    global_pre_anchors: list[str] = []
    for p_it in card.get("validity_preconditions") or []:
        if isinstance(p_it, dict):
            res_a, _ = _resolve_anchors(p_it.get("anchors"), "paper_card.validity_preconditions")
            if res_a:
                global_pre_anchors.extend(res_a)
    global_lim_anchors: list[str] = []
    for l_it in card.get("concrete_limitations") or []:
        if isinstance(l_it, dict):
            res_a, _ = _resolve_anchors(l_it.get("anchors"), "paper_card.concrete_limitations")
            if res_a:
                global_lim_anchors.extend(res_a)

    total_grounded_checks = 0
    passed_grounded_checks = 0
    ver_breakdown: Counter[str] = Counter()
    findings_total = 0
    findings_with_precond = 0

    for idx, ss in enumerate(sec_summaries, start=1):
        if not isinstance(ss, dict):
            total_grounded_checks += 1
            continue
        sid = ss.get("section_id") or f"SEC-{idx}"
        p, e = check_anchored_entry(ss, f"section_summaries[{sid}]", ("summary", "key_takeaway"), check_numbers=True)
        total_grounded_checks += p + e
        passed_grounded_checks += p

    for field in (
        "research_question",
        "data_or_specimens",
        "method_and_setup",
        "validity_preconditions",
        "key_quantitative_findings",
        "concrete_limitations",
    ):
        val = card.get(field)
        items_list = [val] if isinstance(val, dict) else (val if isinstance(val, list) else [])
        for idx, item in enumerate(items_list, start=1):
            owner_tag = f"paper_card.{field}" if isinstance(val, dict) else f"paper_card.{field}[{idx}]"
            p, e = check_anchored_entry(
                item,
                owner_tag,
                ("statement", "value", "summary", "precondition", "limitation", "metric"),
                check_numbers=True,
                require_explicit_status=True,
            )
            total_grounded_checks += p + e
            passed_grounded_checks += p
            if isinstance(item, dict):
                vs = str(item.get("verification_status") or "").strip()
                if vs in ALLOWED_VERIFICATION_STATUSES:
                    ver_breakdown[vs] += 1
                else:
                    ver_breakdown["unclassified"] += 1

                if field == "key_quantitative_findings":
                    findings_total += 1
                    pre_txt = str(item.get("preconditions") or item.get("conditions") or "").strip()
                    if pre_txt:
                        findings_with_precond += 1
                        if item.get("precondition_anchors"):
                            pre_res, pre_bad = _resolve_anchors(item.get("precondition_anchors"), f"{owner_tag}.precondition_anchors")
                            if pre_bad:
                                add_finding(
                                    "error",
                                    "anchor_grounding",
                                    "NONEXISTENT_ANCHOR",
                                    f"{owner_tag}.precondition_anchors",
                                    f"{owner_tag}.precondition_anchors cites nonexistent anchor(s) {pre_bad}.",
                                )
                            elif pre_res:
                                _verify_text_grounding(pre_txt, pre_res, f"{owner_tag}.preconditions", vs or "machine_verified")
                        else:
                            item_res, _ = _resolve_anchors(item.get("anchors"), owner_tag)
                            combined_pre_anchors = list(dict.fromkeys((item_res or []) + global_pre_anchors))
                            if combined_pre_anchors:
                                _verify_text_grounding(pre_txt, combined_pre_anchors, f"{owner_tag}.preconditions", vs or "machine_verified")
                    else:
                        add_finding(
                            "warning",
                            "paper_card",
                            "MISSING_PRECONDITION_BINDING",
                            owner_tag,
                            f"{owner_tag} has no per-finding bound validity preconditions.",
                        )

                    lim_txt = str(item.get("counterexample_or_limit") or item.get("boundary") or "").strip()
                    if lim_txt:
                        if item.get("limit_anchors"):
                            lim_res, lim_bad = _resolve_anchors(item.get("limit_anchors"), f"{owner_tag}.limit_anchors")
                            if lim_bad:
                                add_finding(
                                    "error",
                                    "anchor_grounding",
                                    "NONEXISTENT_ANCHOR",
                                    f"{owner_tag}.limit_anchors",
                                    f"{owner_tag}.limit_anchors cites nonexistent anchor(s) {lim_bad}.",
                                )
                            elif lim_res:
                                _verify_text_grounding(lim_txt, lim_res, f"{owner_tag}.counterexample_or_limit", vs or "machine_verified")
                        else:
                            item_res, _ = _resolve_anchors(item.get("anchors"), owner_tag)
                            combined_lim_anchors = list(dict.fromkeys((item_res or []) + global_lim_anchors))
                            if combined_lim_anchors:
                                _verify_text_grounding(lim_txt, combined_lim_anchors, f"{owner_tag}.counterexample_or_limit", vs or "machine_verified")

    for idx, u in enumerate(card.get("unreported_items") or [], start=1):
        owner_u = f"paper_card.unreported_items[{idx}]"
        if not isinstance(u, dict):
            add_finding("error", "paper_card", "MALFORMED_NOTE_ENTRY", owner_u, "unreported_items entry must be a JSON object.")
            continue
        us = str(u.get("status") or "not_reported").strip()
        if us not in ALLOWED_VERIFICATION_STATUSES:
            add_finding(
                "error",
                "paper_card",
                "UNCLASSIFIED_VERIFICATION_STATUS",
                owner_u,
                f"{owner_u} has invalid status='{us}'.",
            )
            ver_breakdown["unclassified"] += 1
        else:
            ver_breakdown[us] += 1
        if u.get("checked_anchors"):
            _res_u, bad_u = _resolve_anchors(u.get("checked_anchors"), owner_u)
            if bad_u:
                add_finding(
                    "error",
                    "anchor_grounding",
                    "NONEXISTENT_ANCHOR",
                    owner_u,
                    f"{owner_u} cites nonexistent checked_anchor(s) {bad_u}.",
                )

    # Optional task_answers audit
    if "task_answers" in notes and notes.get("task_answers") is not None:
        ta_list = notes.get("task_answers")
        if not isinstance(ta_list, list):
            add_finding("error", "anchor_grounding", "MALFORMED_NOTE_ENTRY", "task_answers", "task_answers must be a list.")
        else:
            for idx, qa in enumerate(ta_list, start=1):
                p, e = check_anchored_entry(
                    qa,
                    f"task_answers[{idx}]",
                    ("answer", "statement"),
                    check_numbers=True,
                )
                total_grounded_checks += p + e
                passed_grounded_checks += p

    # --- 4. 用得上: Searchable Knowledge Units & Dedup/Contradiction Check ---
    kus_raw = notes.get("knowledge_units")
    if not isinstance(kus_raw, list) or not kus_raw:
        add_finding("error", "knowledge_units", "EMPTY_KNOWLEDGE_UNITS", "knowledge_units", "knowledge_units must be a non-empty list of searchable items.")
        kus: list[Any] = []
    else:
        kus = kus_raw

    seen_ku_ids: set[str] = set()
    term_entries: dict[str, list[dict[str, Any]]] = defaultdict(list)

    for idx, ku in enumerate(kus, start=1):
        if not isinstance(ku, dict):
            add_finding(
                "error",
                "knowledge_units",
                "MALFORMED_NOTE_ENTRY",
                f"knowledge_units[{idx}]",
                "Knowledge unit entry must be a JSON object.",
            )
            total_grounded_checks += 1
            continue
        uid = str(ku.get("unit_id") or f"KU-{idx:04d}")
        if uid in seen_ku_ids:
            add_finding("error", "knowledge_units", "DUPLICATE_UNIT_ID", uid, f"Duplicate knowledge unit_id '{uid}'.")
        seen_ku_ids.add(uid)

        cterm = str(ku.get("canonical_term") or "").strip()
        utype = str(ku.get("unit_type") or "").strip()
        claim = str(ku.get("definition_or_claim") or "").strip()
        if not cterm or not utype or not claim:
            add_finding(
                "error",
                "knowledge_units",
                "INCOMPLETE_KNOWLEDGE_UNIT",
                uid,
                "Knowledge unit requires 'canonical_term', 'unit_type', and 'definition_or_claim'.",
            )
        else:
            tkey = norm_key(cterm)
            if tkey:
                term_entries[tkey].append(ku)

        p, e = check_anchored_entry(ku, f"knowledge_units[{uid}]", ("definition_or_claim", "conditions"), check_numbers=True)
        total_grounded_checks += p + e
        passed_grounded_checks += p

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
                cond_groups: dict[str, list[set[tuple[str, str | None]]]] = defaultdict(list)
                for g in grp:
                    ck = norm_key(str(g.get("conditions") or ""))
                    c_mentions = {(n, u) for n, u, _c in extract_numeric_mentions(str(g.get("definition_or_claim") or ""), strip_structural=True)}
                    if c_mentions:
                        cond_groups[ck].append(c_mentions)
                for ck, num_sets in cond_groups.items():
                    if len(num_sets) > 1 and any(ns != num_sets[0] for ns in num_sets[1:]):
                        add_finding(
                            "warning",
                            "knowledge_units",
                            "POTENTIAL_INTRA_PAPER_NUMERIC_CONFLICT",
                            tkey,
                            f"Canonical term '{grp[0].get('canonical_term')}' reports differing numbers/units under matching conditions; verify regime boundary.",
                        )

    err_cnt = sum(1 for f in findings if f["severity"] == "error")
    warn_cnt = sum(1 for f in findings if f["severity"] == "warning")
    anchor_rate = round(passed_grounded_checks / total_grounded_checks, 4) if total_grounded_checks else 0.0
    if core_secs:
        sec_cov_rate = round(len(covered_sec_ids & {s["section_id"] for s in core_secs}) / len(core_secs), 4)
    else:
        sec_cov_rate = 0.0
    precond_rate = round(findings_with_precond / findings_total, 4) if findings_total else 1.0

    status = "pass" if err_cnt == 0 else "needs_revision"
    source_label = (
        skel_list[0].get("source_file")
        if len(skel_list) == 1
        else ", ".join(str(sk.get("source_file") or "") for sk in skel_list)
    )
    return {
        "schema_version": "literature-notes-audit/v2",
        "source_file": source_label,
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
        lines.append("- 未发现章节顺序错位、无锚点论断、编造数值/单位、前提脱节或字段缺失。")
    else:
        for f in audit["findings"]:
            lines.append(
                f"- **[{f['severity'].upper()}] `{f['code']}`** (`{f['target']}`, pillar=`{f['pillar']}`): {f['message']}"
            )
    return "\n".join(lines) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(description="Audit structured literature notes against paper_skeleton.json.")
    parser.add_argument("--skeleton", nargs="+", required=True, help="Path(s) to paper_skeleton.json.")
    parser.add_argument("--notes", required=True, help="Path to literature_notes.json.")
    parser.add_argument("--out-json", required=True, help="Output path for notes_audit.json.")
    parser.add_argument("--out-md", required=True, help="Output path for notes_audit.md.")
    parser.add_argument("--strict", action="store_true", help="Exit with code 1 if error_count > 0.")
    args = parser.parse_args()

    try:
        skeletons = [require_dict(strict_json_read(sp), "skeleton", source=sp) for sp in args.skeleton]
        notes = require_dict(strict_json_read(args.notes), "notes", source=args.notes)
    except NotesDataError as exc:
        print(strict_json_dumps({"status": "error", "error": exc.to_dict()}), file=sys.stderr)
        return 1

    audit = audit_notes(notes, skeletons)

    p_json = Path(args.out_json)
    p_md = Path(args.out_md)
    atomic_write_text(p_json, strict_json_dumps(audit))
    atomic_write_text(p_md, render_audit_md(audit))

    print(
        strict_json_dumps(
            {
                "status": audit["status"],
                "error_count": audit["error_count"],
                "warning_count": audit["warning_count"],
                "metrics": audit["metrics"],
                "out_json": p_json.as_posix(),
                "out_md": p_md.as_posix(),
            }
        )
    )
    if args.strict and audit["error_count"] > 0:
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
