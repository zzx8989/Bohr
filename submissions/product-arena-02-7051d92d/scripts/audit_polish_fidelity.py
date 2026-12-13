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
import difflib
import json
from pathlib import Path
import re
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from pre_scan_manuscript import (  # noqa: E402
    INLINE_FORMULA_RE,
    LATEX_CITE_RE,
    LATEX_REF_RE,
    detect_acronyms_and_variants,
    detect_epistemic_hedges,
    extract_protected_anchors,
    scan_style_diagnostics,
)

CLAUSE_SPLIT_RE = re.compile(
    r"(?:"
    r",?\s+\b(?:but|yet|however|whereas|while|although|though|because|since|unless)\b"
    r"|,\s+\band\b"
    r"|\b(?:that|which|who|whom|whose|when|where)\b"
    r"|;|；"
    r"|，\s*(?:但|但是|然而|而|不过|且|并且|因为|由于|虽然)"
    r")",
    re.IGNORECASE,
)

# Also split bare `and`/`or` when both sides contain predicate/verb structures (including shared-subject compound predicates)
BARE_AND_RE = re.compile(r"\s+\b(?:and|or)\b\s+", re.IGNORECASE)
PREDICATE_CUE_RE = re.compile(
    r"\b(?:is|are|was|were|be|been|being|do|does|did|has|have|had|can|could|may|might|will|would|should|must|"
    r"reduce|reduces|reduced|improve|improves|improved|retain|retains|retained|release|releases|released|"
    r"remove|removes|removed|show|shows|showed|shown|prove|proves|proved|demonstrate|demonstrates|demonstrated|"
    r"increase|increases|increased|decrease|decreases|decreased|cause|causes|caused|affect|affects|affected)\b",
    re.IGNORECASE,
)
NON_VERB_INFLECT_STOP = {
    "this", "thus", "its", "his", "hers", "ours", "theirs", "yes", "always", "never", "perhaps", "sometimes",
    "years", "months", "days", "hours", "minutes", "seconds", "conditions", "results", "methods", "samples",
    "experiments", "studies", "papers", "authors", "robotics", "systems", "models", "data", "values", "effects",
    "during", "using", "according", "including", "regarding", "following", "among", "between", "across",
}
STOP_LEMMA_WORDS = {
    "the", "a", "an", "and", "or", "but", "yet", "however", "whereas", "while", "although", "though",
    "that", "which", "who", "whom", "whose", "when", "where", "if", "unless", "because", "since",
    "it", "its", "they", "their", "this", "these", "those", "is", "are", "was", "were", "be", "been", "being",
    "do", "does", "did", "can", "could", "may", "might", "will", "would", "should", "must",
    "not", "no", "never", "neither", "nor", "cannot", "by", "in", "on", "at", "to", "for", "of", "with", "from",
}


AUX_BOUNDARY_RE = re.compile(
    r"\s+(?=(?:does\s+not|do\s+not|did\s+not|is\s+not|are\s+not|was\s+not|were\s+not|has\s+not|have\s+not|cannot|can\s+not|"
    r"may|might|could|would|should|must|will|shall|does|do|did|is|are|was|were|has|have|had)\b)",
    re.IGNORECASE,
)


def _has_predicate_verb(seg: str) -> bool:
    if PREDICATE_CUE_RE.search(seg):
        return True
    for w in re.findall(r"\b[A-Za-z]{4,}\b", seg.lower()):
        if w not in NON_VERB_INFLECT_STOP and w.endswith(("s", "es", "ed", "ing")):
            return True
    return False


def _split_bare_and_if_clausal(seg: str) -> list[str]:
    parts: list[str] = []
    start = 0
    for m in BARE_AND_RE.finditer(seg):
        left = seg[start : m.start()].strip()
        right = seg[m.end() :].strip()
        if len(left.split()) >= 2 and len(right.split()) >= 2 and _has_predicate_verb(left) and _has_predicate_verb(right):
            parts.append(left)
            start = m.end()
    tail = seg[start:].strip()
    if tail:
        parts.append(tail)
    return parts if parts else [seg]


def _split_internal_predicate_boundary(seg: str) -> list[str]:
    """Split a relative-clause tail (`<rel_pred> <main_aux_pred>`) into two predicate units."""
    for m in AUX_BOUNDARY_RE.finditer(seg):
        left = seg[: m.start()].strip()
        right = seg[m.start() :].strip()
        # Only split if left already has >= 2 words and its own predicate verb (e.g. 'may retain dye' | 'does not release solvent')
        if len(left.split()) >= 2 and len(right.split()) >= 2 and PREDICATE_CUE_RE.search(left):
            return [left, right]
    return [seg]


def split_clauses(sentence: str) -> list[str]:
    """Split a sentence into aligned predicate/clause units (coordinating + relative/subordinate)."""
    if not sentence:
        return []
    masked = list(sentence)
    for pat in (INLINE_FORMULA_RE, LATEX_CITE_RE, LATEX_REF_RE):
        for m in pat.finditer(sentence):
            for idx in range(m.start(), m.end()):
                masked[idx] = " "
    masked_s = "".join(masked)
    raw_clauses: list[tuple[str, bool]] = []
    start = 0
    for m in CLAUSE_SPLIT_RE.finditer(masked_s):
        seg = sentence[start : m.start()].strip(" ,;，；")
        is_rel = bool(re.match(r"^(?:that|which|who|whom|whose)$", m.group(0).strip(), re.IGNORECASE))
        if seg:
            raw_clauses.append((seg, False if not raw_clauses else raw_clauses[-1][1]))
        start = m.end()
        if is_rel:
            # Mark next segment as relative-clause body
            raw_clauses.append(("__REL_MARKER__", True))
    tail = sentence[start:].strip(" ,;，；")
    if tail:
        is_rel_tail = bool(raw_clauses and raw_clauses[-1][0] == "__REL_MARKER__")
        raw_clauses.append((tail, is_rel_tail))

    clauses: list[str] = []
    for rc, is_rel_body in raw_clauses:
        if rc == "__REL_MARKER__":
            continue
        for sub in _split_bare_and_if_clausal(rc):
            if is_rel_body:
                clauses.extend(_split_internal_predicate_boundary(sub))
            else:
                clauses.append(sub)
    return [c for c in clauses if c]


def _clause_content_tokens(clause: str) -> set[str]:
    toks: set[str] = set()
    for w in re.findall(r"[A-Za-z]{2,}|[\u4e00-\u9fff]", clause.lower()):
        if w in STOP_LEMMA_WORDS:
            continue
        if len(w) > 4 and w.endswith(("ed", "es")):
            w = w[:-2]
        elif len(w) > 4 and w.endswith("s"):
            w = w[:-1]
        toks.add(w)
    return toks


def _audit_clause_scope_conservation(
    orig: str,
    pol: str,
    orig_l1: list[str],
    pol_l1: list[str],
    orig_neg: int,
    pol_neg: int,
) -> list[tuple[str, str, str]]:
    """Align predicate/clause units across sentence reorderings and detect hedge/negation scope migration.

    Returns list of `(severity, code, detail)`:
    - Deterministic scope shift on aligned units -> `error`
    - Symmetric unaligned synonym rewrite preserving hedge/negation counts -> `warning` (review)
    - Asymmetric unaligned hedged/negated units -> `error`
    """
    if not (orig_l1 or pol_l1 or orig_neg or pol_neg):
        return []
    o_units = split_clauses(orig)
    p_units = split_clauses(pol)
    if len(o_units) < 2 and len(p_units) < 2:
        return []

    o_info = [
        {
            "idx": i + 1,
            "toks": _clause_content_tokens(u),
            "l1": detect_epistemic_hedges(u).get("level1_tentative") or [],
            "neg": len(NEGATION_RE.findall(u)),
        }
        for i, u in enumerate(o_units)
    ]
    p_info = [
        {
            "idx": j + 1,
            "toks": _clause_content_tokens(u),
            "l1": detect_epistemic_hedges(u).get("level1_tentative") or [],
            "neg": len(NEGATION_RE.findall(u)),
        }
        for j, u in enumerate(p_units)
    ]

    candidates: list[tuple[float, int, int]] = []
    for i, oi in enumerate(o_info):
        for j, pj in enumerate(p_info):
            union = oi["toks"] | pj["toks"]
            sim = (len(oi["toks"] & pj["toks"]) / len(union)) if union else 0.0
            if sim >= 0.25:
                candidates.append((sim, i, j))
    candidates.sort(key=lambda x: (-x[0], x[1], x[2]))

    used_o: set[int] = set()
    used_p: set[int] = set()
    pairs: list[tuple[int, int]] = []
    for _, i, j in candidates:
        if i not in used_o and j not in used_p:
            used_o.add(i)
            used_p.add(j)
            pairs.append((i, j))

    issues: list[tuple[str, str, str]] = []
    for i, j in pairs:
        oi, pj = o_info[i], p_info[j]
        if oi["l1"] and not pj["l1"] and pol_l1:
            issues.append(
                (
                    "error",
                    "CLAUSE_HEDGING_SCOPE_SHIFT",
                    f"Claim unit {oi['idx']} lost tentative hedge(s) {oi['l1']} while hedging shifted to another claim unit.",
                )
            )
        if (oi["neg"] > 0 and pj["neg"] == 0 and pol_neg > 0) or (oi["neg"] == 0 and pj["neg"] > 0 and orig_neg > 0):
            issues.append(
                (
                    "error",
                    "CLAUSE_NEGATION_SCOPE_SHIFT",
                    f"Claim unit {oi['idx']} flipped negation polarity (orig_neg={oi['neg']} -> pol_neg={pj['neg']}) via scope shift.",
                )
            )

    unmatched_o = [oi for i, oi in enumerate(o_info) if i not in used_o and (oi["l1"] or oi["neg"] > 0)]
    unmatched_p = [pj for j, pj in enumerate(p_info) if j not in used_p and (pj["l1"] or pj["neg"] > 0)]
    if unmatched_o or unmatched_p:
        o_sig = sorted((bool(u["l1"]), u["neg"] > 0) for u in unmatched_o)
        p_sig = sorted((bool(u["l1"]), u["neg"] > 0) for u in unmatched_p)
        if o_sig == p_sig:
            issues.append(
                (
                    "warning",
                    "UNALIGNED_CLAUSE_HEDGING_REVIEW",
                    "Heavy synonym/structural rewrite prevented automatic lexical alignment of hedged/negated clauses; verify scope manually.",
                )
            )
        else:
            for oi in unmatched_o:
                if oi["l1"] and pol_l1:
                    issues.append(
                        (
                            "error",
                            "CLAUSE_HEDGING_SCOPE_SHIFT",
                            f"Original hedged unit {oi['idx']} ({oi['l1']}) could not be aligned after clause restructuring.",
                        )
                    )
                if oi["neg"] > 0 and pol_neg > 0:
                    issues.append(
                        (
                            "error",
                            "CLAUSE_NEGATION_SCOPE_SHIFT",
                            f"Original negated unit {oi['idx']} could not be aligned after clause restructuring.",
                        )
                    )
    return issues

ALLOWED_EDIT_TYPES = {
    "grammar_syntax",
    "terminology_consistency",
    "academic_register",
    "minimal_edit_clarity",
    "chinglish_idiomaticity",
    "punctuation_formatting",
}

NEGATION_RE = re.compile(
    r"\b(?:not|never|no|neither|nor|cannot|can't|won't|does not|do not|did not|fails? to|without|lack(?:s|ing)?|"
    r"unable to|rarely|seldom|hardly|no longer|little evidence|insufficient)\b|"
    r"(?:未|并未|没有|不能|无法|并不|并非|不足以|缺乏|不具|难以|尚无|罕见|几乎不)",
    re.IGNORECASE,
)

_TOKEN_RE = re.compile(r"\\[a-zA-Z]+\*?|\$[^$\n]+\$|[\u4e00-\u9fff]|[A-Za-z0-9_.\-%]+|[^\s]")


def tokenize_for_diff(text: str) -> list[str]:
    return _TOKEN_RE.findall(text or "")


def compute_minimal_edit_metrics(original: str, polished: str) -> dict[str, Any]:
    """Compute token-level edit ratio (0=identical, 1=full rewrite) and compact inline diff snippets."""
    if original == polished:
        return {"edit_ratio": 0.0, "inline_diff": "", "changed_spans": 0}
    a = tokenize_for_diff(original)
    b = tokenize_for_diff(polished)
    if not a and not b:
        return {"edit_ratio": 0.0, "inline_diff": "", "changed_spans": 0}
    sm = difflib.SequenceMatcher(None, a, b, autojunk=False)
    edit_ratio = round(1.0 - sm.ratio(), 4)
    snippets: list[str] = []
    changed_spans = 0
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag == "equal":
            continue
        changed_spans += 1
        old_s = " ".join(a[i1:i2]).strip()
        new_s = " ".join(b[j1:j2]).strip()
        if tag == "replace":
            snippets.append(f"[-{old_s}-] [+{new_s}+]")
        elif tag == "delete":
            snippets.append(f"[-{old_s}-]")
        elif tag == "insert":
            snippets.append(f"[+{new_s}+]")
    return {
        "edit_ratio": edit_ratio,
        "inline_diff": "; ".join(snippets[:8]) + (" ..." if len(snippets) > 8 else ""),
        "changed_spans": changed_spans,
    }


def _is_measured_numeric_anchor(item: dict[str, Any]) -> bool:
    unit = str(item.get("unit") or "").strip()
    val = str(item.get("value") or "")
    raw = str(item.get("raw") or "")
    return bool(unit) or ("." in val) or ("±" in val) or ("e" in val.lower()) or ("%" in raw)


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

    if not prof_sents:
        add_finding(
            "error",
            "completeness",
            "EMPTY_MANUSCRIPT",
            "DOCUMENT",
            "Input manuscript contains 0 prose sentences; cannot certify polishing pass.",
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
    modified_edit_ratios: list[float] = []
    excessive_rewrite_count = 0
    polished_sentences_for_rescan: list[dict[str, Any]] = []

    for s in prof_sents:
        sid = s["sentence_id"]
        entry = entry_map.get(sid)
        if not entry:
            continue

        orig = str(s["original"])
        pol = str(entry.get("polished") if entry.get("polished") is not None else orig)
        action = str(entry.get("action") or ("modified" if pol != orig else "unchanged"))
        is_modified = (pol.strip() != orig.strip()) or action == "modified"
        polished_sentences_for_rescan.append({"sentence_id": sid, "section": s.get("section", ""), "original": pol})

        if orig.strip() and not pol.strip():
            add_finding(
                "error",
                "completeness",
                "EMPTY_POLISHED_SENTENCE",
                sid,
                "Non-empty original sentence was wiped to an empty polished string.",
            )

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

            # Minimal-Edit Ratio Gate ("最小编辑原则")
            diff_m = compute_minimal_edit_metrics(orig, pol)
            er = diff_m["edit_ratio"]
            modified_edit_ratios.append(er)
            if (
                er > 0.68
                and len(tokenize_for_diff(orig)) >= 10
                and "chinglish_idiomaticity" not in etypes
                and not entry.get("allow_structural_rewrite")
            ):
                excessive_rewrite_count += 1
                add_finding(
                    "warning",
                    "minimal_edit",
                    "EXCESSIVE_REWRITE_RISK",
                    sid,
                    f"High sentence edit ratio ({er:.2f} > 0.68) without 'chinglish_idiomaticity'; verify minimal-edit fidelity.",
                )
        else:
            unchanged_count += 1

        # 1. Protected Anchor Conservation + Anti-Fabrication ("没改坏")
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
            # Check newly introduced (potentially fabricated) formulas, citations, cross-refs, or measured numbers+units
            if kind in ("formulas", "citations", "cross_refs"):
                for norm_val, cnt in p_cnt.items():
                    if cnt > o_cnt.get(norm_val, 0):
                        add_finding(
                            "error",
                            "factual_anchors",
                            f"FABRICATED_{kind.upper()}",
                            sid,
                            f"Polished sentence introduced new {kind} anchor '{norm_val}' not present in original.",
                        )
            elif kind == "numbers_and_units":
                measured_pol = Counter(
                    item["norm"] for item in pol_anc.get(kind, []) if _is_measured_numeric_anchor(item)
                )
                for norm_val, cnt in measured_pol.items():
                    if cnt > o_cnt.get(norm_val, 0):
                        add_finding(
                            "error",
                            "factual_anchors",
                            "FABRICATED_MEASURED_NUMBER",
                            sid,
                            f"Polished sentence introduced measured numeric anchor '{norm_val}' absent from original.",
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

        orig_l3_labels = {x.split(":", 1)[0] for x in orig_l3}
        pol_l3_labels = {x.split(":", 1)[0] for x in pol_l3}
        added_l3 = sorted(pol_l3_labels - orig_l3_labels) or (pol_l3 if len(pol_l3) > len(orig_l3) else [])

        if orig_l1 and not pol_l1 and added_l3:
            add_finding(
                "error",
                "hedging_conservation",
                "CLAIM_INFLATION_L1_TO_L3",
                sid,
                f"Tentative hedge(s) {orig_l1} dropped and upgraded to strong causal claim(s) {pol_l3}.",
            )
        elif orig_l1 and not pol_l1:
            if entry.get("requires_author_confirmation"):
                add_finding(
                    "warning",
                    "hedging_conservation",
                    "QUALIFIER_DROPPED_PENDING_CONFIRMATION",
                    sid,
                    f"Tentative hedge(s) {orig_l1} removed with author confirmation flag; verify uncertainty strength is not unintentionally inflated.",
                )
            else:
                add_finding(
                    "error",
                    "hedging_conservation",
                    "QUALIFIER_DROPPED",
                    sid,
                    f"Tentative hedge(s) {orig_l1} disappeared in polished text without preserving uncertainty strength.",
                )
        elif orig_l2 and not pol_l2 and added_l3:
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
        elif orig_neg == 0 and pol_neg > 0:
            add_finding(
                "error",
                "hedging_conservation",
                "NEGATION_ADDED",
                sid,
                "Polished sentence introduced explicit negation absent from original (potential polarity flip).",
            )

        # Predicate/clause-unit hedging & negation scope conservation (handles reordering, clause collapse, & relative clauses)
        if is_modified:
            for sc_sev, sc_code, sc_detail in _audit_clause_scope_conservation(orig, pol, orig_l1, pol_l1, orig_neg, pol_neg):
                add_finding(sc_sev, "hedging_conservation", sc_code, sid, sc_detail)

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

    # 4. Post-Polish Full-Document Terminology & Acronym Re-Scan ("全篇一致性回扫")
    pre_tscan = profile.get("terminology_scan") or {}
    pre_diag = profile.get("diagnostic_summary") or {}
    post_tscan = detect_acronyms_and_variants(polished_sentences_for_rescan)
    for vc in post_tscan.get("variant_clusters") or []:
        add_finding(
            "warning",
            "terminology",
            "RESIDUAL_VARIANT_DRIFT",
            "DOCUMENT",
            f"Hyphenation/spelling drift still present after polishing for '{vc.get('concept_key')}': {vc.get('observed_forms')}",
        )
    for ai in post_tscan.get("acronym_issues") or []:
        if ai.get("type") in {"used_before_definition", "redundant_redefinition"}:
            add_finding(
                "warning",
                "terminology",
                f"RESIDUAL_{str(ai.get('type')).upper()}",
                str(ai.get("first_sentence_id") or "DOCUMENT"),
                str(ai.get("detail") or ""),
            )

    err_cnt = sum(1 for f in findings if f["severity"] == "error")
    warn_cnt = sum(1 for f in findings if f["severity"] == "warning")
    anchor_rate = round(anchors_conserved / anchors_checked, 4) if anchors_checked else 1.0
    term_rate = round(term_passed / term_checks, 4) if term_checks else 1.0
    rationale_rate = round(rationale_complete / modified_count, 4) if modified_count else 1.0
    mean_edit_ratio = round(sum(modified_edit_ratios) / len(modified_edit_ratios), 4) if modified_edit_ratios else 0.0

    before_after = {
        "style_issues_before": int(pre_diag.get("style_and_chinglish_issue_count", 0)),
        "style_issues_after": residual_style_count,
        "variant_clusters_before": len(pre_tscan.get("variant_clusters") or []),
        "variant_clusters_after": len(post_tscan.get("variant_clusters") or []),
        "acronym_issues_before": len(pre_tscan.get("acronym_issues") or []),
        "acronym_issues_after": len(post_tscan.get("acronym_issues") or []),
    }

    status = "pass" if err_cnt == 0 else "needs_revision"
    return {
        "schema_version": "academic-polish-audit/v2",
        "source_file": profile.get("source_file"),
        "target_register": target_register,
        "status": status,
        "error_count": err_cnt,
        "warning_count": warn_cnt,
        "before_after_diagnostics": before_after,
        "post_terminology_scan": post_tscan,
        "metrics": {
            "total_sentences": len(prof_sents),
            "modified_sentences": modified_count,
            "unchanged_sentences": unchanged_count,
            "mean_edit_ratio_modified": mean_edit_ratio,
            "excessive_rewrite_warnings": excessive_rewrite_count,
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
    ba = audit.get("before_after_diagnostics") or {}
    lines = [
        "# 学术语言润色保真度审计报告",
        "",
        f"- **源稿件**：`{audit.get('source_file')}` | **目标语域**：`{audit.get('target_register')}`",
        f"- **审计结论**：`{audit['status']}`（错误：`{audit['error_count']}`，警告：`{audit['warning_count']}`）",
        "",
        "## 1. 四维质量指标与改前/改后对比",
        "",
        "| 维度 | 核心指标 | 实测值 |",
        "|---|---|---|",
        f"| **改得对/最小编辑** | 修改句数 / 平均词级编辑率 | `{m['modified_sentences']} / {m['total_sentences']}`（保留 `{m['unchanged_sentences']}` 句，改句均值编辑率 `{m.get('mean_edit_ratio_modified', 0.0)*100:.1f}%`） |",
        f"| **没改坏（硬事实）** | 数值/公式/引用/图表锚点守恒率 | `{m['anchor_conservation_rate']*100:.1f}%`（`{m['anchors_conserved']}/{m['anchors_total']}`） |",
        f"| **说得像（术语/语域）** | 锁定术语一致率 / 风格与漂移消除 | `{m['terminology_consistency_rate']*100:.1f}%`；风格告警 `{ba.get('style_issues_before', 0)} → {ba.get('style_issues_after', 0)}`，拼写漂移簇 `{ba.get('variant_clusters_before', 0)} → {ba.get('variant_clusters_after', 0)}`，缩写问题 `{ba.get('acronym_issues_before', 0)} → {ba.get('acronym_issues_after', 0)}` |",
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

    try:
        profile = _load_json_strict(args.profile, "profile")
        ledger = _load_json_strict(args.ledger, "ledger")
        glossary = _load_json_strict(args.glossary, "glossary") if args.glossary else None
    except ValueError as exc:
        print(json.dumps({"status": "error", "error": "INVALID_INPUT_JSON", "detail": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 2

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
