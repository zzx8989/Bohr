#!/usr/bin/env python3
"""Deterministic 4-pillar quality verifier for scientific paper translations.

Audits `bilingual_segments.json` against `segments.json` and locked `glossary.json`:
1. 段落全 (Completeness & Alignment): 1:1 SEG-xxxx coverage, 0 missing/duplicate/shifted
   segments, untranslated English prose detection, reference/equation policy compliance.
2. 术语稳 (Terminology Consistency): Full-document locked-term enforcement across title,
   abstract, body, captions, tables, and conclusions; drift/forbidden-variant detection;
   first-occurrence `Full Term (ABBR)` convention check.
3. 关系准 (Relational & Invariant Conservation): Exact conservation of numbers+units,
   equation numbers/symbols, figure/table sub-labels, bibliographic citations, and
   negation / scope-qualifier / epistemic-hedging / concessive-conditional logic.
4. 可核验 (Verifiability & Uncertainty Ledger): Locator provenance check and unified
   `uncertain_terms_and_sentences` checklist for human review.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

CJK_RE = re.compile(r"[\u4e00-\u9fff]")

UNIT_EQUIV_MAP: dict[str, tuple[str, ...]] = {
    "kv": ("kv", "千伏"),
    "mv": ("mv", "毫伏"),
    "v": ("v", "伏"),
    "ma": ("ma", "毫安"),
    "μa": ("μa", "ua", "微安"),
    "ua": ("ua", "μa", "微安"),
    "a": ("a", "安"),
    "mw": ("mw", "毫瓦"),
    "kw": ("kw", "千瓦"),
    "w": ("w", "瓦"),
    "mhz": ("mhz", "兆赫"),
    "khz": ("khz", "千赫"),
    "ghz": ("ghz", "吉赫"),
    "hz": ("hz", "赫兹", "赫"),
    "nm": ("nm", "纳米"),
    "μm": ("μm", "um", "微米"),
    "um": ("um", "μm", "微米"),
    "mm": ("mm", "毫米"),
    "cm": ("cm", "厘米"),
    "km": ("km", "千米", "公里"),
    "m": ("m", "米"),
    "mg": ("mg", "毫克"),
    "kg": ("kg", "千克", "公斤"),
    "g": ("g", "克"),
    "mn": ("mn", "毫牛"),
    "kn": ("kn", "千牛"),
    "n": ("n", "牛"),
    "kpa": ("kpa", "千帕"),
    "mpa": ("mpa", "兆帕"),
    "gpa": ("gpa", "吉帕"),
    "pa": ("pa", "帕"),
    "°c": ("°c", "℃", "摄氏度"),
    "deg": ("deg", "°", "度"),
    "°": ("°", "度"),
    "%": ("%", "％", "百分之"),
    "rh": ("rh", "相对湿度"),
    "ms": ("ms", "毫秒"),
    "μs": ("μs", "us", "微秒"),
    "ns": ("ns", "纳秒"),
    "min": ("min", "分钟", "分"),
    "hr": ("hr", "h", "小时"),
    "h": ("h", "小时"),
    "s": ("s", "秒"),
    "db": ("db", "分贝"),
    "ω": ("ω", "欧姆", "欧"),
}


def _role_bucket(unit_type: str, section_title: str) -> str:
    sec_low = section_title.lower()
    if unit_type == "title":
        return "title"
    if unit_type == "abstract" or "abstract" in sec_low:
        return "abstract"
    if unit_type in {"caption", "table"}:
        return "caption_or_table"
    if "conclu" in sec_low or "summary" in sec_low:
        return "conclusion"
    return "body"


def _singularize(word: str) -> str:
    w = word.lower()
    if len(w) <= 3:
        return w
    if w.endswith("ies") and len(w) > 4:
        return w[:-3] + "y"
    if w.endswith(("ses", "xes", "zes", "ches", "shes")):
        return w[:-2]
    if w.endswith("s") and not w.endswith(("ss", "us", "is", "as", "os")):
        return w[:-1]
    return w


def _compile_term_regex(en_term: str) -> re.Pattern[str]:
    words = [_singularize(w) if idx == len(en_term.split()) - 1 else w.lower() for idx, w in enumerate(en_term.strip().split())]
    if not words:
        return re.compile(re.escape(en_term), re.IGNORECASE)
    parts = [re.escape(w).replace(r"\-", r"[\-\s]") for w in words[:-1]]
    last = words[-1]
    if last.endswith("y") and len(last) > 3:
        last_pat = re.escape(last[:-1]) + r"(?:y|ies)"
    else:
        last_pat = re.escape(last) + r"(?:es|s)?"
    last_pat = last_pat.replace(r"\-", r"[\-\s]")
    parts.append(last_pat)
    body = r"\s+".join(parts)
    return re.compile(rf"(?<![A-Za-z\-]){body}(?![A-Za-z\-])", re.IGNORECASE)


# ---------------------------------------------------------------------------
# Pillar 3 Helpers: Numbers+Units, Equations, Fig/Tab, Citations, Logic
# ---------------------------------------------------------------------------

def check_number_unit_token(token: str, target_text: str) -> tuple[bool, str]:
    """Verify exact numeric literals, ±/% signs, and unit semantics are conserved."""
    # Extract all numeric literals (preserve decimals like 3.0 vs 30)
    nums = re.findall(r"\d+(?:\.\d+)?", token)
    for num in nums:
        # Strict digit boundary: 3.0 must appear as 3.0 (not 30 or 13.0 or 3.05)
        num_pat = re.compile(rf"(?<![0-9.]){re.escape(num)}(?![0-9])")
        if not num_pat.search(target_text):
            return False, f"Missing or altered numeric value '{num}' from '{token}'"

    if ("±" in token or "+/-" in token) and not any(k in target_text for k in ("±", "+/-", "正负")):
        return False, f"Missing tolerance symbol '±' from '{token}'"

    if "%" in token and not any(k in target_text for k in ("%", "％", "百分之")):
        return False, f"Missing percentage marker '%' from '{token}'"

    # Check primary unit token if alphabetic/symbol unit exists
    tgt_low = target_text.lower()
    # Extract trailing unit letters/symbols after numbers
    unit_tokens = re.findall(r"(?:°C|μm|um|mm|cm|nm|km|kV|mV|MHz|kHz|GHz|Hz|kPa|MPa|GPa|Pa|mN|kN|mW|kW|ms|μs|ns|min|RH|dB|[VAWNgs%°Ω])", token)
    for ut in unit_tokens:
        ut_key = ut.lower()
        accepted = UNIT_EQUIV_MAP.get(ut_key, (ut_key,))
        if not any(acc in tgt_low for acc in accepted):
            return False, f"Missing unit '{ut}' (or Chinese equivalent) from '{token}'"
    return True, ""


def check_equation_token(token: str, target_text: str) -> tuple[bool, str]:
    """Verify equation numbers and core symbolic variables are conserved."""
    # Equation reference like "Eq. (1)" or "(2a)"
    eq_nums = re.findall(r"\((\d{1,3}[a-z]?)\)", token)
    for en in eq_nums:
        pat = re.compile(rf"[\(（]\s*{re.escape(en)}\s*[\)）]|\b{re.escape(en)}\b")
        if not pat.search(target_text):
            return False, f"Missing equation number '({en})' from '{token}'"

    # Inline LaTeX $...$
    if token.startswith("$") and token.endswith("$"):
        inner = token.strip("$").strip()
        # Extract primary ASCII/Greek variable symbols (exclude LaTeX command names like \frac)
        cleaned_inner = re.sub(r"\\[A-Za-z]+", " ", inner)
        vars_found = [v for v in re.findall(r"[A-Za-zα-ωΑ-Ω]", cleaned_inner) if v not in {"d"}]
        if inner not in target_text and vars_found:
            missing_vars = [v for v in vars_found[:3] if v not in target_text]
            if len(missing_vars) == len(vars_found[:3]):
                return False, f"Inline math expression '{token}' variables missing in target"
    return True, ""


def check_fig_table_token(token: str, target_text: str) -> tuple[bool, str]:
    """Verify figure/table category AND exact index + sub-label (e.g. Fig. 2a -> 图2a)."""
    is_fig = bool(re.match(r"^(?:Supplementary\s+)?Figs?\.?|^Figures?", token, re.IGNORECASE))
    is_tab = bool(re.match(r"^(?:Supplementary\s+)?Tables?|^TABLE", token))

    tgt_low = target_text.lower()
    if is_fig and not ("图" in target_text or "fig" in tgt_low):
        return False, f"Missing figure reference keyword ('图'/'Fig.') for '{token}'"
    if is_tab and not ("表" in target_text or "table" in tgt_low):
        return False, f"Missing table reference keyword ('表'/'Table') for '{token}'"

    # Remove prefix words "Supplementary", "Figures", "Figure", "Figs.", "Fig.", "Tables", "Table", "TABLE"
    tail = re.sub(
        r"^(?:Supplementary\s+)?(?:Figures?|Figs?\.?|Tables?|TABLE)\s*",
        "",
        token.strip(),
        flags=re.IGNORECASE,
    )
    # Extract identifiers like "2a", "3(b)", "S1", "I", "II", "1"
    ids = re.findall(r"S?\d+[A-Za-z]?(?:\([a-z]\))?|[IVXLCDM]+", tail)
    for ident in ids:
        if ident in {"AND"}:
            continue
        # If identifier has subfigure letter like "2a" or "2(a)", accept "2a", "2(a)", "2（a）"
        m_sub = re.match(r"^(S?\d+)([A-Za-z]|\([a-z]\))$", ident)
        if m_sub:
            num_part = m_sub.group(1)
            sub_letter = m_sub.group(2).strip("()")
            sub_pat = re.compile(
                rf"(?<![0-9]){re.escape(num_part)}\s*(?:[\(（]\s*{re.escape(sub_letter)}\s*[\)）]|{re.escape(sub_letter)})(?![A-Za-z0-9])",
                re.IGNORECASE,
            )
            if not sub_pat.search(target_text):
                return False, f"Missing exact figure/table sub-identifier '{ident}' from '{token}'"
        else:
            # Pure number or Roman numeral: must match without being altered to another number/sub-letter check
            # Note: if source is "Fig. 2", "图2" matches; ensure digit boundary
            id_pat = re.compile(rf"(?<![0-9A-Za-z]){re.escape(ident)}(?![0-9])")
            # Also accept Arabic equivalent for small Roman numerals I..V in Table I -> 表1 or 表I
            roman_map = {"I": "1", "II": "2", "III": "3", "IV": "4", "V": "5", "VI": "6"}
            alt_arabic = roman_map.get(ident)
            matched = bool(id_pat.search(target_text))
            if not matched and alt_arabic:
                matched = bool(re.search(rf"(?<![0-9]){alt_arabic}(?![0-9])", target_text))
            if not matched:
                return False, f"Missing figure/table index '{ident}' from '{token}'"
    return True, ""


def check_citation_token(token: str, target_text: str) -> tuple[bool, str]:
    """Verify bracketed numeric citations `[1, 2]` or author-year `(Guo et al., 2020)`."""
    if token.startswith("["):
        nums = re.findall(r"\d{1,3}", token)
        # Check all citation numbers appear inside brackets [...] or ［...］ or superscript/text
        bracket_spans = " ".join(re.findall(r"[\[\［][^\]\］]+[\]\］]", target_text))
        search_space = bracket_spans if bracket_spans else target_text
        for n in nums:
            if not re.search(rf"(?<!\d){re.escape(n)}(?!\d)", search_space):
                return False, f"Missing citation index '{n}' from '{token}'"
        return True, ""

    # Author-year citation
    years = re.findall(r"(?:19|20)\d{2}[a-z]?", token)
    surnames = re.findall(r"([A-Z][A-Za-z\-]+)(?:\s+et\s+al\.|\s*(?:,|&|and))", token)
    for yr in years:
        if yr not in target_text:
            return False, f"Missing citation year '{yr}' from '{token}'"
    for sn in surnames:
        if sn.lower() not in target_text.lower():
            return False, f"Missing cited author '{sn}' from '{token}'"
    return True, ""


# Negation, Qualifier, Modality & Logical Relation Rule Engine
NECESSARY_NOT_SUFFICIENT_RE = re.compile(
    r"\bnecessary\s+(?:but|yet)\s+not\s+sufficient\b", re.IGNORECASE
)
SUFFICIENT_NOT_NECESSARY_RE = re.compile(
    r"\bsufficient\s+(?:but|yet)\s+not\s+necessary\b", re.IGNORECASE
)
NOT_ONLY_RE = re.compile(r"\bnot\s+only\b", re.IGNORECASE)

NEGATION_EN_RE = re.compile(
    r"\b(?:"
    r"not|never|neither|nor|without|none|cannot|can't|won't|doesn't|don't|didn't|isn't|aren't|wasn't|weren't|"
    r"fail(?:s|ed|ing)?\s+to|lack(?:s|ed|ing)?|rarely|seldom|hardly|scarcely|"
    r"no\s+(?!more\s+than\b|less\s+than\b|longer\b)[a-z]{2,}"
    r")\b",
    re.IGNORECASE,
)
NEGATION_ZH_MARKERS = (
    "不", "未", "无", "非", "没", "勿", "莫", "并非", "并未", "缺乏", "缺少",
    "未能", "难以", "无法", "极少", "罕见", "几乎不", "鲜有", "免于", "避免", "零",
)

ONLY_EN_RE = re.compile(r"\b(?:only|solely|exclusively|merely)\b", re.IGNORECASE)
ONLY_ZH_MARKERS = ("仅", "只", "唯", "专", "单", "不过", "纯粹")

UPPER_BOUND_EN_RE = re.compile(r"\b(?:at\s+most|no\s+more\s+than|upper\s+limit)\b", re.IGNORECASE)
UPPER_BOUND_ZH_MARKERS = ("至多", "最多", "不超过", "不高于", "不大于", "上限", "最高", "≤")

LOWER_BOUND_EN_RE = re.compile(r"\b(?:at\s+least|no\s+less\s+than|lower\s+limit)\b", re.IGNORECASE)
LOWER_BOUND_ZH_MARKERS = ("至少", "不少于", "不低于", "不小于", "下限", "最低", "≥")

HEDGING_EN_RE = re.compile(
    r"\b(?:may|might|could\s+potentially|suggest(?:s|ed)?|appear(?:s|ed)?\s+to|seem(?:s|ed)?\s+to|"
    r"plausibly|tentatively|preliminary|hypothesize(?:s|d)?|potentially)\b",
    re.IGNORECASE,
)
STRONG_CERTAINTY_EN_RE = re.compile(
    r"\b(?:prove(?:s|d|n)?|confirm(?:s|ed)?|undoubtedly|inevitably|always|must)\b",
    re.IGNORECASE,
)
HEDGING_ZH_MARKERS = (
    "可能", "或", "也许", "有望", "表明", "提示", "暗示", "似乎", "初步",
    "推测", "假设", "假说", "倾向", "潜在", "可", "有助于", "预计",
)
ABSOLUTIZED_ZH_MARKERS = (
    "完全证明", "彻底证实", "充分证明", "毫无疑问", "必然导致", "绝对", "铁证", "百分之百证明",
)

CONCESSIVE_CONTRAST_EN_RE = re.compile(
    r"\b(?:although|though|even\s+though|despite|in\s+spite\s+of|whereas|however|nevertheless|nonetheless|conversely|in\s+contrast)\b",
    re.IGNORECASE,
)
CONCESSIVE_CONTRAST_ZH_MARKERS = (
    "尽管", "虽然", "即使", "纵使", "哪怕", "然而", "但", "不过", "却", "而", "反之", "相比之下", "相反",
)

CONDITIONAL_EN_RE = re.compile(
    r"\b(?:unless|provided\s+that|as\s+long\s+as|if\s+and\s+only\s+if)\b",
    re.IGNORECASE,
)
CONDITIONAL_ZH_MARKERS = (
    "除非", "只要", "前提", "当且仅当", "若非", "只有在", "倘若不",
)


def check_logical_and_modality_relations(source_text: str, target_text: str) -> list[dict[str, Any]]:
    """Detect negation drops, scope-qualifier omissions, hedging absolutization, and logic flips."""
    issues: list[dict[str, Any]] = []

    # 1. Compound necessary/sufficient condition traps
    if NECESSARY_NOT_SUFFICIENT_RE.search(source_text):
        if any(bad in target_text for bad in ("充分必要", "充要")) or not any(
            ok in target_text for ok in ("不充分", "非充分", "并非充分", "不足以")
        ):
            issues.append(
                {
                    "category": "logical_relation_inversion",
                    "severity": "critical",
                    "trigger_en": "necessary but not sufficient",
                    "detail": "Source specifies 'necessary but not sufficient', but translation inverted or lost 'not sufficient' (e.g. '充分必要').",
                }
            )
    if SUFFICIENT_NOT_NECESSARY_RE.search(source_text):
        if any(bad in target_text for bad in ("充分必要", "充要")) or not any(
            ok in target_text for ok in ("不必要", "非必要", "并非必要")
        ):
            issues.append(
                {
                    "category": "logical_relation_inversion",
                    "severity": "critical",
                    "trigger_en": "sufficient but not necessary",
                    "detail": "Source specifies 'sufficient but not necessary', but translation inverted or lost 'not necessary'.",
                }
            )

    # Mask "not only" so neither "not" nor "only" fires falsely on progressive clauses
    masked_src = NOT_ONLY_RE.sub("__PROGRESSIVE__", source_text)
    if "__PROGRESSIVE__" in masked_src:
        if not any(k in target_text for k in ("不仅", "不但", "不止", "不光", "既")):
            issues.append(
                {
                    "category": "correlative_logic_weakened",
                    "severity": "medium",
                    "trigger_en": "not only",
                    "detail": "Source contains correlative 'not only', but target lacks progressive marker ('不仅'/'不但').",
                }
            )

    # 2. Negation conservation
    neg_matches = [m.group(0) for m in NEGATION_EN_RE.finditer(masked_src)]
    if neg_matches:
        if not any(m in target_text for m in NEGATION_ZH_MARKERS):
            issues.append(
                {
                    "category": "negation_dropped",
                    "severity": "critical",
                    "trigger_en": ", ".join(dict.fromkeys(neg_matches)),
                    "detail": f"Source contains negation ({', '.join(dict.fromkeys(neg_matches))}), but no Chinese negation marker was found in target.",
                }
            )

    # 3. Scope qualifiers: only / at most / at least
    only_matches = [m.group(0) for m in ONLY_EN_RE.finditer(masked_src)]
    if only_matches and not any(m in target_text for m in ONLY_ZH_MARKERS):
        issues.append(
            {
                "category": "scope_qualifier_dropped",
                "severity": "high",
                "trigger_en": ", ".join(dict.fromkeys(only_matches)),
                "detail": f"Restrictive qualifier ({', '.join(dict.fromkeys(only_matches))}) omitted in target ('仅'/'只').",
            }
        )

    ub_matches = [m.group(0) for m in UPPER_BOUND_EN_RE.finditer(masked_src)]
    if ub_matches and not any(m in target_text for m in UPPER_BOUND_ZH_MARKERS):
        issues.append(
            {
                "category": "upper_bound_qualifier_dropped",
                "severity": "high",
                "trigger_en": ", ".join(dict.fromkeys(ub_matches)),
                "detail": f"Upper-bound qualifier ({', '.join(dict.fromkeys(ub_matches))}) omitted or altered in target ('至多'/'不超过').",
            }
        )

    lb_matches = [m.group(0) for m in LOWER_BOUND_EN_RE.finditer(masked_src)]
    if lb_matches and not any(m in target_text for m in LOWER_BOUND_ZH_MARKERS):
        issues.append(
            {
                "category": "lower_bound_qualifier_dropped",
                "severity": "high",
                "trigger_en": ", ".join(dict.fromkeys(lb_matches)),
                "detail": f"Lower-bound qualifier ({', '.join(dict.fromkeys(lb_matches))}) omitted in target ('至少'/'不低于').",
            }
        )

    # 4. Epistemic hedging vs absolutization tampering
    hedge_matches = [m.group(0) for m in HEDGING_EN_RE.finditer(source_text)]
    if hedge_matches:
        has_strong_en = STRONG_CERTAINTY_EN_RE.search(source_text) is not None
        abs_hits = [bad for bad in ABSOLUTIZED_ZH_MARKERS if bad in target_text]
        if abs_hits and not has_strong_en:
            issues.append(
                {
                    "category": "modality_absolutized",
                    "severity": "high",
                    "trigger_en": ", ".join(dict.fromkeys(hedge_matches)),
                    "detail": f"Cautious scientific hedging ({', '.join(dict.fromkeys(hedge_matches))}) was absolutized into '{', '.join(abs_hits)}'.",
                }
            )
        elif not any(h in target_text for h in HEDGING_ZH_MARKERS):
            issues.append(
                {
                    "category": "hedging_weakened",
                    "severity": "medium",
                    "trigger_en": ", ".join(dict.fromkeys(hedge_matches)),
                    "detail": f"Epistemic hedging ({', '.join(dict.fromkeys(hedge_matches))}) lacks cautious modality cue ('可能'/'表明'/'有望' etc.) in target.",
                }
            )

    # 5. Concessive / contrastive & strict conditional connectors
    conc_matches = [m.group(0) for m in CONCESSIVE_CONTRAST_EN_RE.finditer(source_text)]
    if conc_matches and not any(c in target_text for c in CONCESSIVE_CONTRAST_ZH_MARKERS):
        issues.append(
            {
                "category": "concessive_contrast_dropped",
                "severity": "medium",
                "trigger_en": ", ".join(dict.fromkeys(conc_matches)),
                "detail": f"Concessive/contrastive relation ({', '.join(dict.fromkeys(conc_matches))}) lacks matching Chinese connector ('尽管'/'然而'/'而'/'但').",
            }
        )

    cond_matches = [m.group(0) for m in CONDITIONAL_EN_RE.finditer(source_text)]
    if cond_matches and not any(c in target_text for c in CONDITIONAL_ZH_MARKERS):
        issues.append(
            {
                "category": "strict_condition_dropped",
                "severity": "high",
                "trigger_en": ", ".join(dict.fromkeys(cond_matches)),
                "detail": f"Strict conditional qualifier ({', '.join(dict.fromkeys(cond_matches))}) lacks matching Chinese condition marker ('除非'/'只要'/'前提').",
            }
        )

    return issues


# ---------------------------------------------------------------------------
# Full 4-Pillar Verification Engine
# ---------------------------------------------------------------------------

def run_verification(
    segments_data: dict[str, Any],
    glossary_data: dict[str, Any],
    bilingual_data: dict[str, Any],
) -> dict[str, Any]:
    src_segments = segments_data.get("segments", [])
    bi_segments = bilingual_data.get("segments", [])
    ref_policy = bilingual_data.get("reference_policy", "keep_original")

    src_map: dict[str, dict[str, Any]] = {s["segment_id"]: s for s in src_segments}
    src_order = [s["segment_id"] for s in src_segments]

    # ---- Pillar 1: 段落全 (Completeness & Alignment) ----
    bi_seen_counts: Counter[str] = Counter()
    bi_map: dict[str, dict[str, Any]] = {}
    bi_order: list[str] = []
    for item in bi_segments:
        sid = str(item.get("segment_id", ""))
        if not sid:
            continue
        bi_seen_counts[sid] += 1
        bi_order.append(sid)
        if sid not in bi_map:
            bi_map[sid] = item

    missing_segments = [sid for sid in src_order if sid not in bi_map]
    duplicate_segments = [sid for sid, cnt in bi_seen_counts.items() if cnt > 1]
    extra_segments = [sid for sid in bi_order if sid not in src_map]

    common_src_order = [sid for sid in src_order if sid in bi_map]
    common_bi_order = [sid for sid in dict.fromkeys(bi_order) if sid in src_map]
    order_mismatches = [
        {"expected": a, "actual": b}
        for a, b in zip(common_src_order, common_bi_order)
        if a != b
    ]

    empty_translations: list[str] = []
    untranslated_passthrough: list[str] = []
    source_text_drifts: list[dict[str, str]] = []
    locator_missing: list[str] = []

    for sid in common_src_order:
        s_rec = src_map[sid]
        b_rec = bi_map[sid]
        utype = s_rec.get("unit_type", "paragraph")
        s_txt = s_rec.get("source_text", "").strip()
        t_txt = str(b_rec.get("target_text") or "").strip()
        b_src_txt = str(b_rec.get("source_text") or "").strip()

        if b_src_txt and b_src_txt[:60] != s_txt[:60]:
            source_text_drifts.append(
                {
                    "segment_id": sid,
                    "expected_prefix": s_txt[:60],
                    "found_prefix": b_src_txt[:60],
                }
            )

        if not str(b_rec.get("locator") or "").strip():
            locator_missing.append(sid)

        if not t_txt:
            empty_translations.append(sid)
            continue

        if utype in {"title", "abstract", "paragraph", "caption"}:
            if not CJK_RE.search(t_txt) and len(s_txt) >= 12:
                untranslated_passthrough.append(sid)
        elif utype == "heading":
            # Heading with alphabetic words should contain Chinese (unless pure Roman/number/symbol)
            if re.search(r"[A-Za-z]{3,}", s_txt) and not CJK_RE.search(t_txt):
                untranslated_passthrough.append(sid)

    covered_count = len(src_order) - len(missing_segments) - len(empty_translations)
    coverage_rate = round(max(0, covered_count) / len(src_order), 4) if src_order else 1.0

    # ---- Pillar 2: 术语稳 (Terminology Consistency & Abbreviation First-Use) ----
    raw_terms = glossary_data.get("terms") or glossary_data.get("locked_terms") or []
    locked_terms = [
        t for t in raw_terms
        if isinstance(t, dict) and t.get("en") and (t.get("locked") or t.get("zh_locked"))
    ]

    term_violations: list[dict[str, Any]] = []
    abbr_violations: list[dict[str, Any]] = []
    total_term_checks = 0
    passed_term_checks = 0
    section_term_stats: dict[str, dict[str, int]] = defaultdict(lambda: {"checked": 0, "passed": 0})

    for term in locked_terms:
        en_str = str(term["en"]).strip()
        zh_locked = str(term.get("zh_locked") or term.get("zh") or "").strip()
        if not zh_locked:
            continue
        allowed = [zh_locked] + [str(v).strip() for v in term.get("allowed_variants", []) if str(v).strip()]
        forbidden = [str(f).strip() for f in term.get("forbidden_zh", []) if str(f).strip()]
        abbr = str(term.get("abbr") or "").strip()
        pat = _compile_term_regex(en_str)

        first_abbr_def_checked = False
        abbr_def_re = (
            re.compile(rf"{pat.pattern}\s*\(\s*{re.escape(abbr)}s?\s*\)", re.IGNORECASE)
            if abbr
            else None
        )

        for sid in common_src_order:
            s_rec = src_map[sid]
            utype = s_rec.get("unit_type", "paragraph")
            if utype in {"reference", "equation"}:
                continue
            s_txt = s_rec["source_text"]
            t_txt = str(bi_map[sid].get("target_text") or "")
            if not t_txt:
                continue

            if pat.search(s_txt):
                role = _role_bucket(utype, s_rec.get("section_title", ""))
                total_term_checks += 1
                section_term_stats[role]["checked"] += 1

                bad_used = [f for f in forbidden if f in t_txt]
                ok_used = any(a in t_txt for a in allowed)

                if ok_used and not bad_used:
                    passed_term_checks += 1
                    section_term_stats[role]["passed"] += 1
                else:
                    reason = (
                        f"Forbidden drift variant(s) {bad_used} used instead of locked '{zh_locked}'"
                        if bad_used
                        else f"Locked translation '{zh_locked}' missing in segment where '{en_str}' occurs"
                    )
                    term_violations.append(
                        {
                            "segment_id": sid,
                            "locator": s_rec.get("locator", ""),
                            "section_role": role,
                            "en": en_str,
                            "zh_locked": zh_locked,
                            "forbidden_detected": bad_used,
                            "severity": "high",
                            "detail": reason,
                        }
                    )

                # First-occurrence Full Term (ABBR) check
                if abbr and abbr_def_re and not first_abbr_def_checked and abbr_def_re.search(s_txt):
                    first_abbr_def_checked = True
                    if term.get("require_first_full_zh", True):
                        has_full_zh = any(a in t_txt for a in allowed)
                        has_abbr = bool(re.search(rf"(?<![A-Za-z]){re.escape(abbr)}s?(?![A-Za-z])", t_txt))
                        if not (has_full_zh and has_abbr):
                            abbr_violations.append(
                                {
                                    "segment_id": sid,
                                    "locator": s_rec.get("locator", ""),
                                    "en": en_str,
                                    "abbr": abbr,
                                    "expected_pattern": f"{zh_locked}（{abbr}）",
                                    "severity": "medium",
                                    "detail": f"First definition of '{en_str} ({abbr})' must include both locked Chinese full name '{zh_locked}' and abbreviation '{abbr}'.",
                                }
                            )

    term_consistency_rate = (
        round(passed_term_checks / total_term_checks, 4) if total_term_checks > 0 else 1.0
    )

    # ---- Pillar 3: 关系准 (Invariants & Logical/Modality Relations) ----
    invariant_violations: list[dict[str, Any]] = []
    relation_violations: list[dict[str, Any]] = []
    inv_checked = Counter[str]()
    inv_passed = Counter[str]()

    for sid in common_src_order:
        s_rec = src_map[sid]
        b_rec = bi_map[sid]
        utype = s_rec.get("unit_type", "paragraph")
        if utype == "reference":
            continue
        t_txt = str(b_rec.get("target_text") or "").strip()
        if not t_txt:
            continue
        s_txt = s_rec.get("source_text", "")
        invs = s_rec.get("invariants", {})

        for tok in invs.get("numbers_and_units", []):
            inv_checked["numbers_and_units"] += 1
            ok, msg = check_number_unit_token(tok, t_txt)
            if ok:
                inv_passed["numbers_and_units"] += 1
            else:
                invariant_violations.append(
                    {
                        "segment_id": sid,
                        "locator": s_rec.get("locator", ""),
                        "invariant_type": "numbers_and_units",
                        "token": tok,
                        "severity": "critical",
                        "detail": msg,
                    }
                )

        for tok in invs.get("equations_and_symbols", []):
            inv_checked["equations_and_symbols"] += 1
            ok, msg = check_equation_token(tok, t_txt)
            if ok:
                inv_passed["equations_and_symbols"] += 1
            else:
                invariant_violations.append(
                    {
                        "segment_id": sid,
                        "locator": s_rec.get("locator", ""),
                        "invariant_type": "equations_and_symbols",
                        "token": tok,
                        "severity": "high",
                        "detail": msg,
                    }
                )

        for tok in invs.get("figure_table_refs", []):
            inv_checked["figure_table_refs"] += 1
            ok, msg = check_fig_table_token(tok, t_txt)
            if ok:
                inv_passed["figure_table_refs"] += 1
            else:
                invariant_violations.append(
                    {
                        "segment_id": sid,
                        "locator": s_rec.get("locator", ""),
                        "invariant_type": "figure_table_refs",
                        "token": tok,
                        "severity": "high",
                        "detail": msg,
                    }
                )

        for tok in invs.get("citations", []):
            inv_checked["citations"] += 1
            ok, msg = check_citation_token(tok, t_txt)
            if ok:
                inv_passed["citations"] += 1
            else:
                invariant_violations.append(
                    {
                        "segment_id": sid,
                        "locator": s_rec.get("locator", ""),
                        "invariant_type": "citations",
                        "token": tok,
                        "severity": "high",
                        "detail": msg,
                    }
                )

        if utype in {"title", "abstract", "paragraph", "caption"}:
            rel_issues = check_logical_and_modality_relations(s_txt, t_txt)
            for ri in rel_issues:
                relation_violations.append(
                    {
                        "segment_id": sid,
                        "locator": s_rec.get("locator", ""),
                        **ri,
                    }
                )

    total_inv_checked = sum(inv_checked.values())
    total_inv_passed = sum(inv_passed.values())
    invariant_conservation_rate = (
        round(total_inv_passed / total_inv_checked, 4) if total_inv_checked > 0 else 1.0
    )

    # ---- Pillar 4: 可核验 (Verifiability & Unified Uncertainty Ledger) ----
    uncertain_ledger: list[dict[str, Any]] = []

    # 4a. Source document boundaries (e.g. missing text layer / scanned pages)
    for sb in segments_data.get("source_boundaries", []):
        uncertain_ledger.append(
            {
                "source": "document_parser_boundary",
                "segment_id": sb.get("segment_id", "DOCUMENT"),
                "locator": sb.get("locator", "document"),
                "severity": sb.get("severity", "high"),
                "issue_type": sb.get("issue", "source_boundary"),
                "detail": sb.get("detail", ""),
                "recommended_action": "Inspect original PDF visual layout / run OCR before trusting missing region.",
            }
        )

    # 4b. Agent-annotated ambiguous terms or low-confidence sentences
    segments_with_notes = 0
    for sid in common_src_order:
        b_rec = bi_map[sid]
        if str(b_rec.get("translation_notes") or "").strip():
            segments_with_notes += 1
        for u in b_rec.get("uncertainties", []) or []:
            if isinstance(u, str) and u.strip():
                uncertain_ledger.append(
                    {
                        "source": "translator_annotation",
                        "segment_id": sid,
                        "locator": str(b_rec.get("locator") or src_map[sid].get("locator", "")),
                        "severity": "info",
                        "issue_type": "translator_flagged_uncertainty",
                        "detail": u.strip(),
                        "recommended_action": "Domain specialist review recommended.",
                    }
                )
            elif isinstance(u, dict):
                uncertain_ledger.append(
                    {
                        "source": "translator_annotation",
                        "segment_id": sid,
                        "locator": str(b_rec.get("locator") or src_map[sid].get("locator", "")),
                        "severity": str(u.get("severity", "info")),
                        "issue_type": str(u.get("type", "ambiguous_term_or_clause")),
                        "span": str(u.get("span") or u.get("term") or ""),
                        "detail": str(u.get("reason") or u.get("detail") or json.dumps(u, ensure_ascii=False)),
                        "recommended_action": str(u.get("recommended_action", "Confirm preferred domain translation against context.")),
                    }
                )

    # 4c. Append verifier-detected violations into unified human-verification ledger
    for ms in missing_segments:
        uncertain_ledger.append(
            {
                "source": "verifier",
                "segment_id": ms,
                "locator": src_map[ms].get("locator", ""),
                "severity": "critical",
                "issue_type": "missing_segment",
                "detail": f"Segment {ms} is completely missing from bilingual_segments.json.",
                "recommended_action": "Translate segment and re-run verify_translation.py.",
            }
        )
    for es in empty_translations:
        uncertain_ledger.append(
            {
                "source": "verifier",
                "segment_id": es,
                "locator": src_map[es].get("locator", ""),
                "severity": "critical",
                "issue_type": "empty_translation",
                "detail": f"Segment {es} has empty target_text.",
                "recommended_action": "Fill target_text and re-run verify_translation.py.",
            }
        )
    for us in untranslated_passthrough:
        uncertain_ledger.append(
            {
                "source": "verifier",
                "segment_id": us,
                "locator": src_map[us].get("locator", ""),
                "severity": "high",
                "issue_type": "untranslated_passthrough",
                "detail": f"Segment {us} target_text contains no Chinese characters despite prose unit_type.",
                "recommended_action": "Translate English prose into Chinese while keeping invariants.",
            }
        )
    for tv in term_violations:
        uncertain_ledger.append(
            {
                "source": "verifier",
                "segment_id": tv["segment_id"],
                "locator": tv["locator"],
                "severity": tv["severity"],
                "issue_type": "terminology_drift",
                "detail": tv["detail"],
                "recommended_action": f"Replace drifted translation with locked term '{tv['zh_locked']}'.",
            }
        )
    for av in abbr_violations:
        uncertain_ledger.append(
            {
                "source": "verifier",
                "segment_id": av["segment_id"],
                "locator": av["locator"],
                "severity": av["severity"],
                "issue_type": "abbreviation_first_use",
                "detail": av["detail"],
                "recommended_action": f"Format first occurrence as '{av['expected_pattern']}'.",
            }
        )
    for iv in invariant_violations:
        uncertain_ledger.append(
            {
                "source": "verifier",
                "segment_id": iv["segment_id"],
                "locator": iv["locator"],
                "severity": iv["severity"],
                "issue_type": f"invariant_{iv['invariant_type']}",
                "detail": iv["detail"],
                "recommended_action": f"Restore exact invariant anchor '{iv['token']}' in target_text.",
            }
        )
    for rv in relation_violations:
        uncertain_ledger.append(
            {
                "source": "verifier",
                "segment_id": rv["segment_id"],
                "locator": rv["locator"],
                "severity": rv["severity"],
                "issue_type": rv["category"],
                "detail": rv["detail"],
                "recommended_action": f"Verify logical/modality fidelity for '{rv['trigger_en']}'.",
            }
        )

    # Overall gate judgment
    critical_or_high_errors = (
        len(missing_segments)
        + len(empty_translations)
        + len(duplicate_segments)
        + len(order_mismatches)
        + len(source_text_drifts)
        + len(untranslated_passthrough)
        + len(term_violations)
        + len(invariant_violations)
        + sum(1 for r in relation_violations if r["severity"] in {"critical", "high"})
    )
    medium_warnings = (
        len(abbr_violations)
        + len(locator_missing)
        + sum(1 for r in relation_violations if r["severity"] == "medium")
    )

    if len(src_order) == 0:
        overall_status = "failed"
    elif critical_or_high_errors == 0 and not segments_data.get("source_boundaries"):
        overall_status = "pass"
    elif critical_or_high_errors == 0 and segments_data.get("source_boundaries"):
        overall_status = "pass_with_source_boundaries"
    else:
        overall_status = "needs_revision"

    return {
        "audit_version": "1.0",
        "source_file": segments_data.get("source_file"),
        "overall_status": overall_status,
        "critical_or_high_issue_count": critical_or_high_errors,
        "medium_warning_count": medium_warnings,
        "metrics": {
            "segment_coverage_rate": coverage_rate,
            "term_consistency_rate": term_consistency_rate,
            "invariant_conservation_rate": invariant_conservation_rate,
            "locator_provenance_rate": round(
                (len(common_src_order) - len(locator_missing)) / len(common_src_order), 4
            )
            if common_src_order
            else 0.0,
        },
        "pillar_1_completeness": {
            "expected_segments": len(src_order),
            "translated_non_empty_segments": max(0, covered_count),
            "reference_policy": ref_policy,
            "missing_segments": missing_segments,
            "empty_translations": empty_translations,
            "duplicate_segments": duplicate_segments,
            "extra_segments": extra_segments,
            "order_mismatches": order_mismatches,
            "source_text_drifts": source_text_drifts,
            "untranslated_passthrough": untranslated_passthrough,
        },
        "pillar_2_terminology": {
            "locked_terms_evaluated": len(locked_terms),
            "total_term_occurrences_checked": total_term_checks,
            "consistent_occurrences": passed_term_checks,
            "term_consistency_rate": term_consistency_rate,
            "section_breakdown": dict(section_term_stats),
            "term_violations": term_violations,
            "abbreviation_first_use_violations": abbr_violations,
        },
        "pillar_3_relations_and_invariants": {
            "invariants_checked_by_type": dict(inv_checked),
            "invariants_passed_by_type": dict(inv_passed),
            "invariant_conservation_rate": invariant_conservation_rate,
            "invariant_violations": invariant_violations,
            "logical_and_modality_violations": relation_violations,
        },
        "pillar_4_verifiability": {
            "segments_missing_locator": locator_missing,
            "segments_with_translation_notes": segments_with_notes,
            "uncertain_terms_and_sentences_count": len(uncertain_ledger),
            "uncertain_terms_and_sentences": uncertain_ledger,
        },
    }


def render_audit_markdown(audit: dict[str, Any]) -> str:
    """Format `translation_audit.json` into a clear, human-verifiable Markdown report."""
    m = audit["metrics"]
    p1 = audit["pillar_1_completeness"]
    p2 = audit["pillar_2_terminology"]
    p3 = audit["pillar_3_relations_and_invariants"]
    p4 = audit["pillar_4_verifiability"]

    lines: list[str] = [
        f"# 文献翻译质量核验报告（Translation Verification Audit）",
        "",
        f"- **源文献**：`{audit.get('source_file', 'unknown')}`",
        f"- **核验结论**：`{audit['overall_status']}`（严重/高危问题：`{audit['critical_or_high_issue_count']}`，中度提示：`{audit['medium_warning_count']}`）",
        "",
        "## 1. 四维核心指标总览",
        "",
        "| 核验维度 | 核心指标 | 实测结果 | 详细统计 |",
        "|---|---|---|---|",
        f"| **段落全** | 段落完整覆盖率 | `{m['segment_coverage_rate'] * 100:.2f}%` | `{p1['translated_non_empty_segments']} / {p1['expected_segments']}` 段已对齐；漏段 `{len(p1['missing_segments'])}`、重段 `{len(p1['duplicate_segments'])}`、错序 `{len(p1['order_mismatches'])}` |",
        f"| **术语稳** | 锁定术语一致率 | `{m['term_consistency_rate'] * 100:.2f}%` | 校验 `{p2['locked_terms_evaluated']}` 个锁定术语共 `{p2['total_term_occurrences_checked']}` 处出现；漂移/漏锁 `{len(p2['term_violations'])}` 处 |",
        f"| **关系准** | 锚点与数值守恒率 | `{m['invariant_conservation_rate'] * 100:.2f}%` | 数值/公式/图表/引用失配 `{len(p3['invariant_violations'])}` 处；否定/或然/逻辑关系异常 `{len(p3['logical_and_modality_violations'])}` 处 |",
        f"| **可核验** | 原文定位锚点完整率 | `{m['locator_provenance_rate'] * 100:.2f}%` | 附译法说明段落 `{p4['segments_with_translation_notes']}` 段；待人工确认/复核项 `{p4['uncertain_terms_and_sentences_count']}` 条 |",
        "",
    ]

    if p2["section_breakdown"]:
        lines.extend(
            [
                "## 2. 跨章节术语一致性分布（标题 / 摘要 / 正文 / 图表 / 结论）",
                "",
                "| 章节位置 | 命中校验次数 | 一致通过次数 | 局部一致率 |",
                "|---|---|---|---|",
            ]
        )
        for role, st in sorted(p2["section_breakdown"].items()):
            rate = (st["passed"] / st["checked"] * 100.0) if st["checked"] else 100.0
            lines.append(f"| `{role}` | `{st['checked']}` | `{st['passed']}` | `{rate:.1f}%` |")
        lines.append("")

    lines.append("## 3. 核验发现与待人工复核清单（Uncertain Terms & Verification Ledger）")
    lines.append("")
    ledger = p4["uncertain_terms_and_sentences"]
    if not ledger:
        lines.append("- 未发现漏译、术语漂移、数值篡改或否定/限定关系丢失，亦无待人工复核异常。")
    else:
        lines.append("| 级别 | 段落定位 | 类型 | 具体说明 | 建议处理动作 |")
        lines.append("|---|---|---|---|---|")
        for item in ledger:
            sev = item.get("severity", "info")
            seg_loc = f"{item.get('segment_id', '')} ({item.get('locator', '')})"
            itype = item.get("issue_type", "")
            det = str(item.get("detail", "")).replace("|", "\\|").replace("\n", " ")
            act = str(item.get("recommended_action", "")).replace("|", "\\|").replace("\n", " ")
            lines.append(f"| `{sev}` | `{seg_loc}` | `{itype}` | {det} | {act} |")
    lines.append("")
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Deterministically audit scientific translation completeness, terminology, relations, and provenance."
    )
    parser.add_argument("--segments", required=True, help="Path to segments.json.")
    parser.add_argument("--glossary", required=True, help="Path to locked glossary.json.")
    parser.add_argument("--bilingual", required=True, help="Path to bilingual_segments.json.")
    parser.add_argument("--out-json", required=True, help="Output path for translation_audit.json.")
    parser.add_argument("--out-md", required=True, help="Output path for translation_audit.md.")
    parser.add_argument(
        "--strict-exit",
        action="store_true",
        help="Return exit code 1 if critical_or_high_issue_count > 0.",
    )
    args = parser.parse_args()

    segments_data = json.loads(Path(args.segments).read_text(encoding="utf-8-sig"))
    glossary_data = json.loads(Path(args.glossary).read_text(encoding="utf-8-sig"))
    bilingual_data = json.loads(Path(args.bilingual).read_text(encoding="utf-8-sig"))

    audit = run_verification(segments_data, glossary_data, bilingual_data)

    out_json = Path(args.out_json)
    out_json.parent.mkdir(parents=True, exist_ok=True)
    out_json.write_text(json.dumps(audit, ensure_ascii=False, indent=2), encoding="utf-8")

    out_md = Path(args.out_md)
    out_md.parent.mkdir(parents=True, exist_ok=True)
    out_md.write_text(render_audit_markdown(audit), encoding="utf-8")

    print(
        json.dumps(
            {
                "overall_status": audit["overall_status"],
                "critical_or_high_issue_count": audit["critical_or_high_issue_count"],
                "medium_warning_count": audit["medium_warning_count"],
                "metrics": audit["metrics"],
                "out_json": out_json.as_posix(),
                "out_md": out_md.as_posix(),
            },
            ensure_ascii=False,
            indent=2,
        )
    )

    if args.strict_exit and audit["critical_or_high_issue_count"] > 0:
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
