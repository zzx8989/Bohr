#!/usr/bin/env python3
"""Four-pillar alignment & anti-hallucination verifier for Introduction and Related Work drafts.

Audits a Markdown (.md) or LaTeX (.tex) draft against `material_catalog.json` and optional
`argument_blueprint.json` across the four competition rubric dimensions:
  1. 立得住 (Grounded Background): Rejects hollow cliché openings without technical constraints/citations.
  2. 分得清 (Taxonomy Grouping vs. Laundry List): Detects 3+ consecutive single-paper summary sentences
     lacking cross-work comparative markers, and checks explicit comparison dimensions & limitations.
  3. 说得实 (Derived Research Gaps): Verifies research gaps trace to LIT-xxx limitations/conflicts and
     flags ungrounded absolute "no prior work" claims unless explicitly tagged as author judgment/gap.
  4. 对得上 (1:1 Contribution & Citation Verification): Audits every contribution against verified OWN-xxx
     facts (blocking pending/unperformed experiments, invented Fig/Table refs, or inflated metrics) and
     verifies 100% of in-text citations & reference items against `literature_corpus` (zero hallucination).
"""

from __future__ import annotations

import sys

sys.dont_write_bytecode = True

import argparse
import json
import re
from pathlib import Path
from typing import Any

CLICHE_PATTERNS = [
    re.compile(r"近年来[^。！？\n]{0,35}(?:受到(?:了)?广泛(?:的)?关注|成为(?:了)?研究热点|取得了长足(?:的)?进步|蓬勃发展)"),
    re.compile(r"随着[^。！？\n]{0,30}的(?:飞速|迅猛|快速)发展"),
    re.compile(
        r"\bhas\s+attracted\s+(?:widespread|increasing|significant|growing|considerable)\s+attention\s+in\s+recent\s+years\b",
        re.IGNORECASE,
    ),
    re.compile(r"\bwith\s+the\s+rapid\s+(?:development|advancement|growth)\s+of\b", re.IGNORECASE),
    re.compile(r"\bplays?\s+a\s+(?:vital|crucial|pivotal|indispensable)\s+role\s+in\s+modern\s+society\b", re.IGNORECASE),
]

COMPARATIVE_MARKERS_RE = re.compile(
    r"(\bwhereas\b|\bin\s+contrast\b|\bby\s+contrast\b|\bhowever\b|\bunlike\b|\bcompared\s+with\b|"
    r"\bcompared\s+to\b|\bwhile\b|\bon\s+the\s+other\s+hand\b|\bnevertheless\b|\bboth\b|\bshared\b|"
    r"\btrade-off\b|\bcollectively\b|\ball\s+these\b|\baforementioned\b|"
    r"相比之下|与之相比|不同于|然而|但是|但上述|上述(?:方法|工作|研究|路线)均|共同(?:局限|瓶颈|不足)|"
    r"取舍|一方面|另一方面|虽然|尽管|虽能|却难以|均受限于)",
    re.IGNORECASE,
)

SINGLE_WORK_SUMMARY_START_RE = re.compile(
    r"^(?:"
    r"\[\d+\]\s*(?:proposed|developed|introduced|presented|designed|studied|investigated|used|showed|demonstrated|提出|设计|研究|开发|采用|制备|通过)|"
    r"文献\s*\[\d+\]\s*(?:提出|设计|研究|开发|采用|制备|报道|分析)|"
    r"(?:In\s+\[\d+\]\s*,\s*(?:the\s+authors|[A-Z][A-Za-z\-]+(?:\s+et\s+al\.?)?))|"
    r"(?:[A-Z][A-Za-z\-]+(?:\s+et\s+al\.?|\s+and\s+[A-Z][A-Za-z\-]+)\s*(?:\[\d+\]|\(\d{4}[a-z]?\)|\\cite[tp]?\{[^,\}]+\})\s*(?:proposed|developed|introduced|presented|designed|studied|investigated|fabricated|constructed|reported|used))|"
    r"(?:[A-Z][A-Za-z\-]+\s*等人\s*(?:\[\d+\]|（\d{4}）|\(\d{4}\))?\s*(?:提出|设计|研究|开发|采用|制备|构建|报道))|"
    r"(?:[\u4e00-\u9fff]{2,4}等人?\s*(?:\[\d+\]|（\d{4}）|\(\d{4}\))\s*(?:提出|设计|研究|开发|采用|制备|构建|报道))|"
    r"(?:\\cite[tp]?\{[^,\}]+\}\s*(?:proposed|developed|introduced|presented|designed|studied|investigated))"
    r")",
    re.IGNORECASE,
)

ABSOLUTE_GAP_RE = re.compile(
    r"(目前尚无任何(?:研究|工作|文献)|国内外尚无(?:任何)?(?:研究|报道)|尚属完全空白|"
    r"\bno\s+prior\s+(?:work|study|research|literature)\s+has\s+(?:ever\s+)?(?:studied|addressed|investigated|explored|considered)\b|"
    r"\bremains\s+completely\s+unexplored\b|\bhas\s+never\s+been\s+(?:studied|investigated|explored)\b)",
    re.IGNORECASE,
)

QUALIFIED_OR_TAGGED_GAP_RE = re.compile(
    r"(\[作者判断\]|\[Author\s+(?:Judgment|Assessment)\]|\[待补充文献证据\]|\[Evidence\s+Needed\]|"
    r"在本文所检索的|据我们所知|to\s+the\s+best\s+of\s+our\s+knowledge|among\s+the\s+cited|within\s+the\s+scope\s+of)",
    re.IGNORECASE,
)

EXAGGERATED_CONTRIB_RE = re.compile(
    r"(适用于(?:所有|任意|一切)(?:场景|壁面|工况|数据集)|100%\s*(?:消除|解决|攻克)|彻底解决了所有|"
    r"\buniversally\s+solves\s+all\b|\bapplicable\s+to\s+arbitrary\s+\w+\s+without\s+any\b|"
    r"\bcompletely\s+eliminates\s+all\b)",
    re.IGNORECASE,
)

METRIC_VALUE_RE = re.compile(
    r"(?:±\s*)?(\d+(?:\.\d+)?)\s*(%|kV|MV/m|V|mV|A|mA|μA|uA|Ω|N|mN|kPa|MPa|GPa|Pa|mm|μm|um|nm|cm|ms|ns|ps|s|min|h|Hz|kHz|MHz|GHz|dB|fps|mW|W|°C|K|eV|keV|MeV|mol|mmol|μL|mL|mg|g|kg|GB|MB|TB|x|×)(?![A-Za-z])"
)
FIG_TABLE_RE = re.compile(
    r"\b(Fig(?:ure)?\.?\s*\d+[A-Za-z]?|Table\s*[IVX\d]+|图\s*\d+[A-Za-z]?|表\s*\d+)\b",
    re.IGNORECASE,
)
OWN_TAG_RE = re.compile(r"\b(OWN-\d{3,4})\b")
LIT_TAG_RE = re.compile(r"\b(LIT-\d{3,4})\b")
LATEX_CITE_RE = re.compile(r"\\cite[tp]?\*?\{([^}]+)\}")
NUMERIC_BRACKET_RE = re.compile(r"\[(\d+(?:\s*[\-,–]\s*\d+|\s*,\s*\d+)*)\](?!\()")
AUTHOR_YEAR_PAREN_GROUP_RE = re.compile(r"[\(（]([^()（）]{4,240})[\)）]")
AUTHOR_YEAR_ITEM_RE = re.compile(
    r"^\s*([A-Z][A-Za-z\u00C0-\u024F\-]+|[\u4e00-\u9fff]{2,4})"
    r"(?:\s+(?:et\s+al\.?|and\s+[A-Z][A-Za-z\u00C0-\u024F\-]+|&\s*[A-Z][A-Za-z\u00C0-\u024F\-]+|&\s*[\u4e00-\u9fff]{2,4}|等人?|与\s*[\u4e00-\u9fff]{2,4}))?"
    r"\s*[,，]\s*(19[89]\d|20[0-2]\d)[a-z]?\s*$"
)
AUTHOR_YEAR_INLINE_RE = re.compile(
    r"(?:\b([A-Z][A-Za-z\u00C0-\u024F\-]+)\s+(?:et\s+al\.?|(?:and|&)\s+[A-Z][A-Za-z\u00C0-\u024F\-]+)|([\u4e00-\u9fff]{2,4})\s*等人?)"
    r"\s*[\(（]\s*(19[89]\d|20[0-2]\d)[a-z]?\s*[\)）]"
)
DOI_RE = re.compile(r"\b(10\.\d{4,9}/[-._;()/:A-Za-z0-9]+)\b")


def extract_author_year_citations(text: str) -> list[tuple[str, str, str]]:
    """Extract (first_author_surname, year, display_token) from parenthetical and inline author-year citations."""
    hits: list[tuple[str, str, str]] = []
    for grp in AUTHOR_YEAR_PAREN_GROUP_RE.findall(text):
        parts = [p.strip() for p in re.split(r"[;；]", grp) if p.strip()]
        matched_parts: list[tuple[str, str, str]] = []
        for part in parts:
            m = AUTHOR_YEAR_ITEM_RE.match(part)
            if m:
                matched_parts.append((m.group(1), m.group(2), part))
        if matched_parts and len(matched_parts) == len(parts):
            hits.extend(matched_parts)
    for m in AUTHOR_YEAR_INLINE_RE.finditer(text):
        surname = m.group(1) or m.group(2)
        yr = m.group(3)
        if surname and yr:
            hits.append((surname, yr, m.group(0)))
    return hits


def clean_ws(text: str) -> str:
    text = text.replace("\xa0", " ").replace("\u2013", "-").replace("\u2014", "-")
    return re.sub(r"\s+", " ", text).strip()


ABBR_PROTECT = (
    "et al.", "Fig.", "Figs.", "Eq.", "Eqs.", "vol.", "Vol.", "no.", "No.",
    "pp.", "vs.", "e.g.", "i.e.", "Dr.", "Prof.", "Ref.", "Refs.",
)


def _protect_abbreviations(text: str) -> str:
    protected = text
    for abbr in ABBR_PROTECT:
        protected = protected.replace(abbr, abbr.replace(".", "<DOT>"))
    return protected


def split_sentences(paragraph: str) -> list[str]:
    protected = _protect_abbreviations(paragraph)
    parts = re.split(r"(?<=[。！？!?])\s*|(?<=\.)\s+(?=[A-Z\[\"\\“\u4e00-\u9fff])", protected)
    return [clean_ws(p.replace("<DOT>", ".")) for p in parts if clean_ws(p)]


def split_clauses(text: str) -> list[str]:
    """Split prose into clauses on ;/sentence endings without breaking abbreviations or decimals like 15.8."""
    protected = _protect_abbreviations(text)
    parts = re.split(r"[;；。！？!?\n]+|\.(?=\s|$)", protected)
    return [p.replace("<DOT>", ".").strip() for p in parts if p.strip()]


OWN_CLAIM_CUE_RE = re.compile(
    r"(\b(?:our|we|this\s+(?:paper|work|study)|the\s+proposed)\b|"
    r"本文|本方法|本工作|本研究|所提(?:方法|结构|策略|模型))",
    re.IGNORECASE,
)
BASELINE_ATTR_RE = re.compile(
    r"(\b(?:vs\.?|versus|compared\s+(?:with|to)|outperform(?:s|ing)?|surpass(?:es|ing)?|"
    r"overcom(?:e|es|ing)|exceed(?:s|ing)?|over|than|from|against|baseline|prior|existing|previous)\b|"
    r"相比|较|优于|高于|低于|超越|克服|不同于|基线|已有|文献)",
    re.IGNORECASE,
)
POST_METRIC_BASELINE_RE = re.compile(
    r"^\s*(?:in|from|of|reported\s+(?:in|by)|observed\s+in|on|baseline)?\s*(?:\[\d+\]|\[LIT-\d+\]|\\cite|\([A-Z]|基线|文献)|"
    r"^[^.;\n]{0,45}\b(?:reported|observed|shown|established)\s+(?:in|by)\s+(?:\[\d+\]|\[LIT-\d+\]|\\cite|\([A-Z])",
    re.IGNORECASE,
)


def normalize_unit(unit: str) -> str:
    u = unit.strip()
    if u == "um":
        return "μm"
    return u


def normalize_fig_table(token: str) -> str:
    t = clean_ws(token).lower()
    t = re.sub(r"^figure\.?\s*", "fig.", t)
    t = re.sub(r"^fig\.?\s*", "fig.", t)
    t = re.sub(r"^table\s*", "table", t)
    t = re.sub(r"^图\s*", "fig.", t)
    t = re.sub(r"^表\s*", "table", t)
    return t


# ---------------------------------------------------------------------------
# Draft Section Parser (Markdown & LaTeX)
# ---------------------------------------------------------------------------

def parse_draft_structure(draft_text: str) -> dict[str, Any]:
    lines = draft_text.splitlines()
    sections: list[dict[str, Any]] = []
    cur = {"heading": "(Preamble)", "role": "background", "start_line": 1, "lines": []}

    def classify_heading(title: str) -> str:
        low = title.lower()
        if any(k in low for k in ["reference", "bibliography", "参考文献"]):
            return "references"
        if any(k in low for k in ["contribution", "主要贡献", "本文贡献", "创新点"]):
            return "contributions"
        if any(k in low for k in ["gap", "motivation", "problem formulation", "研究空白", "问题提出", "现有不足"]):
            return "research_gap"
        if any(k in low for k in ["related work", "prior work", "literature review", "相关工作", "文献综述", "国内外研究现状", "技术路线比较"]):
            return "related_work"
        if any(k in low for k in ["appendix", "mapping", "traceability", "scope boundar", "excluded planned", "适用边界", "未开展计划", "来源映射", "证据对照", "修改记录"]):
            return "appendix_mapping"
        return "background"

    for lineno, ln in enumerate(lines, start=1):
        stripped = ln.strip()
        m_md = re.match(r"^(#{1,4})\s+(.+)$", stripped)
        m_tex = re.match(r"^\\(section|subsection|subsubsection)\*?\{([^}]+)\}", stripped)
        m_bib_env = re.match(r"^\\begin\{thebibliography\}", stripped)
        if m_md or m_tex or m_bib_env:
            if cur["lines"] or cur["heading"] != "(Preamble)":
                sections.append(cur)
            if m_md:
                level = len(m_md.group(1))
                title = clean_ws(m_md.group(2))
            elif m_tex:
                level = {"section": 1, "subsection": 2, "subsubsection": 3}[m_tex.group(1)]
                title = clean_ws(m_tex.group(2))
            else:
                level = 1
                title = "References"
            # Preserve parent role for subsections under Related Work unless explicitly overridden
            role = classify_heading(title)
            if level >= 3 and role == "background" and sections:
                prev_major = next((s["role"] for s in reversed(sections) if s.get("level", 1) < level), "background")
                if prev_major in {"related_work", "research_gap", "contributions", "appendix_mapping"}:
                    role = prev_major
            cur = {"heading": title, "level": level, "role": role, "start_line": lineno, "lines": []}
        else:
            cur["lines"].append((lineno, ln))
    if cur["lines"] or cur["heading"] != "(Preamble)":
        sections.append(cur)
    return {"sections": sections, "total_lines": len(lines)}


def extract_paragraphs(section_list: list[dict[str, Any]]) -> list[dict[str, Any]]:
    paragraphs: list[dict[str, Any]] = []
    for sec in section_list:
        buf: list[str] = []
        start_ln = sec["start_line"]
        in_code = False
        for lineno, raw in sec["lines"]:
            s = raw.strip()
            if s.startswith("```"):
                in_code = not in_code
                continue
            if in_code or s.startswith("<!--"):
                continue
            if not s:
                if buf:
                    paragraphs.append(
                        {
                            "role": sec["role"],
                            "heading": sec["heading"],
                            "start_line": start_ln,
                            "text": "\n".join(buf),
                        }
                    )
                    buf = []
                continue
            if not buf:
                start_ln = lineno
            buf.append(s)
        if buf:
            paragraphs.append(
                {
                    "role": sec["role"],
                    "heading": sec["heading"],
                    "start_line": start_ln,
                    "text": "\n".join(buf),
                }
            )
    return paragraphs


# ---------------------------------------------------------------------------
# Reference List & Literature Matching Helpers
# ---------------------------------------------------------------------------

def extract_first_author_surname(authors: str) -> str:
    if not authors:
        return ""
    first = re.split(r"\s+and\s+|;|&", authors)[0].strip()
    if "," in first:
        surname = first.split(",")[0].strip()
    else:
        tokens = [t for t in first.split() if re.match(r"^[A-Za-z\u4e00-\u9fff\-]+$", t)]
        surname = tokens[-1] if tokens else ""
    return surname.lower()


def title_significant_tokens(title: str) -> set[str]:
    stop = {"the", "and", "for", "with", "using", "based", "from", "into", "over", "under", "via", "review", "study", "analysis"}
    words = set(re.findall(r"[a-z]{4,}|[\u4e00-\u9fff]{2,}", title.lower()))
    return words - stop


def match_reference_string_to_corpus(ref_text: str, lit_corpus: list[dict[str, Any]]) -> dict[str, Any] | None:
    ref_low = ref_text.lower()
    ref_doi_m = DOI_RE.search(ref_text)
    ref_doi = ref_doi_m.group(1).rstrip(".,;)").lower() if ref_doi_m else ""

    # 1. Explicit LIT-xxx tag or exact DOI or exact cite_key
    lit_tag_m = LIT_TAG_RE.search(ref_text)
    if lit_tag_m:
        tid = lit_tag_m.group(1)
        for item in lit_corpus:
            if item.get("lit_id") == tid and item.get("readable", True):
                return item

    if ref_doi:
        for item in lit_corpus:
            if item.get("readable", True) and item.get("doi", "").lower() == ref_doi:
                return item

    for item in lit_corpus:
        if not item.get("readable", True):
            continue
        ck = item.get("cite_key", "").lower()
        if ck and len(ck) >= 5 and ck in ref_low:
            return item

    # 2. Title token overlap + author surname / year match
    best_item = None
    best_score = 0.0
    for item in lit_corpus:
        if not item.get("readable", True):
            continue
        t_tokens = title_significant_tokens(item.get("title", ""))
        if not t_tokens:
            continue
        ref_tokens = title_significant_tokens(ref_text)
        overlap = len(t_tokens & ref_tokens) / max(1, len(t_tokens))
        surname = extract_first_author_surname(item.get("authors", ""))
        yr = str(item.get("year", ""))
        author_hit = bool(surname and surname in ref_low)
        year_hit = bool(yr and yr in ref_low)
        score = overlap + (0.25 if author_hit else 0.0) + (0.2 if year_hit else 0.0)
        if overlap >= 0.45 and score > best_score:
            best_score = score
            best_item = item
    return best_item


def parse_draft_reference_list(sections: list[dict[str, Any]], lit_corpus: list[dict[str, Any]]) -> dict[str, Any]:
    ref_sections = [s for s in sections if s["role"] == "references"]
    numeric_map: dict[str, dict[str, Any]] = {}
    bibitem_map: dict[str, dict[str, Any]] = {}
    unmatched_refs: list[dict[str, Any]] = []

    for sec in ref_sections:
        cur_num: str | None = None
        cur_key: str | None = None
        cur_buf: list[str] = []
        cur_line = sec["start_line"]

        def flush_ref() -> None:
            if not cur_buf:
                return
            full_ref = clean_ws(" ".join(cur_buf))
            matched = match_reference_string_to_corpus(full_ref, lit_corpus)
            rec = {
                "raw": full_ref,
                "line": cur_line,
                "matched_lit_id": matched["lit_id"] if matched else None,
                "matched_cite_key": matched["cite_key"] if matched else None,
            }
            if cur_num is not None:
                numeric_map[cur_num] = rec
            if cur_key is not None:
                bibitem_map[cur_key.lower()] = rec
            if matched is None:
                unmatched_refs.append(rec)

        for lineno, raw in sec["lines"]:
            s = raw.strip()
            if not s or s.startswith("\\end{thebibliography}"):
                continue
            m_num = re.match(r"^(?:[-*]\s*)?\[(\d+)\]\s+(.+)$", s)
            m_ol = re.match(r"^(\d+)\.\s+(.+)$", s)
            m_bib = re.match(r"^\\bibitem(?:\[[^\]]*\])?\{([^}]+)\}\s*(.*)$", s)
            m_bullet = re.match(r"^[-*]\s+(.+)$", s)
            if m_num:
                flush_ref()
                cur_num, cur_key, cur_buf, cur_line = m_num.group(1), None, [m_num.group(2)], lineno
            elif m_bib:
                flush_ref()
                cur_num, cur_key, cur_buf, cur_line = None, m_bib.group(1).strip(), [m_bib.group(2)], lineno
            elif m_ol and not cur_num:
                flush_ref()
                cur_num, cur_key, cur_buf, cur_line = m_ol.group(1), None, [m_ol.group(2)], lineno
            elif m_bullet:
                flush_ref()
                cur_num, cur_key, cur_buf, cur_line = None, None, [m_bullet.group(1)], lineno
            else:
                if cur_buf:
                    cur_buf.append(s)
        flush_ref()

    return {
        "has_reference_section": bool(ref_sections),
        "numeric_map": numeric_map,
        "bibitem_map": bibitem_map,
        "unmatched_reference_entries": unmatched_refs,
    }


# ---------------------------------------------------------------------------
# Contribution Extraction & Own-Work Alignment
# ---------------------------------------------------------------------------

def extract_contribution_items(sections: list[dict[str, Any]], paragraphs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    contrib_sections = [s for s in sections if s["role"] == "contributions"]

    if contrib_sections:
        for sec in contrib_sections:
            cur_item: list[str] = []
            cur_line = sec["start_line"]
            for lineno, raw in sec["lines"]:
                s = raw.strip()
                if not s:
                    continue
                m_bullet = re.match(r"^(?:[-*+]\s+|\d+[\.)]\s+|\\item\b\s*)(.+)$", s)
                if m_bullet:
                    if cur_item:
                        items.append({"line": cur_line, "text": clean_ws(" ".join(cur_item))})
                    cur_item = [m_bullet.group(1)]
                    cur_line = lineno
                elif cur_item and not s.startswith(("\\end{", "#")):
                    cur_item.append(s)
            if cur_item:
                items.append({"line": cur_line, "text": clean_ws(" ".join(cur_item))})
        if items:
            return items

    # Fallback: detect inline contribution bullets after cue phrase inside Introduction
    cue_re = re.compile(
        r"(主要贡献(?:总结|概括)?如下|本文(?:的主要)?工作与贡献|contributions?\s+of\s+this\s+(?:paper|work|study)\s+are|main\s+contributions?\s+are\s+summarized)",
        re.IGNORECASE,
    )
    capturing = False
    for para in paragraphs:
        if para["role"] in {"references", "appendix_mapping"}:
            continue
        if cue_re.search(para["text"]):
            capturing = True
            for ln in para["text"].splitlines():
                m_b = re.match(r"^(?:[-*+]\s+|\d+[\.)]\s+|\\item\b\s*)(.+)$", ln.strip())
                if m_b:
                    items.append({"line": para["start_line"], "text": clean_ws(m_b.group(1))})
            continue
        if capturing:
            bullet_lines = [
                re.match(r"^(?:[-*+]\s+|\d+[\.)]\s+|\\item\b\s*)(.+)$", ln.strip())
                for ln in para["text"].splitlines()
            ]
            if any(bullet_lines):
                for m_b in bullet_lines:
                    if m_b:
                        items.append({"line": para["start_line"], "text": clean_ws(m_b.group(1))})
            else:
                break
    return items


def build_own_verification_index(own_facts: list[dict[str, Any]]) -> dict[str, Any]:
    by_id = {f["id"]: f for f in own_facts}
    verified_facts = [f for f in own_facts if f.get("status") == "verified_fact"]
    pending_facts = [f for f in own_facts if f.get("status") == "planned_or_pending"]

    verified_text_blob = " \n ".join(f.get("statement", "") for f in verified_facts)
    verified_metrics: set[tuple[float, str]] = set()
    for f in verified_facts:
        for m in METRIC_VALUE_RE.finditer(f.get("statement", "")):
            verified_metrics.add((round(float(m.group(1)), 4), normalize_unit(m.group(2))))

    verified_figs: set[str] = set()
    for f in verified_facts:
        for ref in f.get("figure_or_table_refs", []):
            verified_figs.add(normalize_fig_table(ref))
        for m in FIG_TABLE_RE.finditer(f.get("statement", "")):
            verified_figs.add(normalize_fig_table(m.group(1)))

    # Distinctive keywords that appear ONLY in planned_or_pending facts and NOT in verified_facts
    verified_tokens = set(re.findall(r"[a-z]{4,}|[\u4e00-\u9fff]{2,4}", verified_text_blob.lower()))
    pending_signatures: list[dict[str, Any]] = []
    stop_pending = {
        "todo", "tbd", "pending", "planned", "next", "steps", "future", "work",
        "待办", "下一步", "尚未", "完成", "开展", "测试", "实验", "模型", "建立", "进行",
    }
    for pf in pending_facts:
        p_tokens = [
            tok
            for tok in re.findall(r"[a-z]{4,}|[\u4e00-\u9fff]{2,5}", pf.get("statement", "").lower())
            if tok not in verified_tokens and tok not in stop_pending
        ]
        if p_tokens:
            pending_signatures.append(
                {
                    "id": pf["id"],
                    "locator": pf.get("locator", ""),
                    "statement": pf.get("statement", ""),
                    "exclusive_tokens": list(dict.fromkeys(p_tokens)),
                }
            )

    return {
        "by_id": by_id,
        "verified_facts": verified_facts,
        "pending_facts": pending_facts,
        "verified_metrics": verified_metrics,
        "verified_figs": verified_figs,
        "pending_signatures": pending_signatures,
    }


def _audit_bound_own_evidence(
    linked_own_ids: list[str],
    own_index: dict[str, Any],
    locator: str,
    label: str,
    issues: list[dict[str, Any]],
) -> tuple[set[str], set[tuple[float, str]]]:
    """Validate OWN-xxx bindings and collect strictly bound Fig/Table and metric whitelists (zero global fallback)."""
    if own_index["verified_facts"] and not linked_own_ids:
        issues.append(
            {
                "pillar": "对得上",
                "code": "contribution_missing_own_fact_binding",
                "severity": "error",
                "locator": locator,
                "message": f"{label} has no explicit [OWN-xxx] tag or blueprint grounded_own_ids binding.",
                "suggestion": "Bind every contribution bullet to verified OWN-xxx IDs in the draft or argument_blueprint.json.",
            }
        )
    allowed_figs: set[str] = set()
    allowed_metrics: set[tuple[float, str]] = set()
    for oid in linked_own_ids:
        fact = own_index["by_id"].get(oid)
        if fact is None:
            issues.append(
                {
                    "pillar": "对得上",
                    "code": "contribution_references_nonexistent_own_id",
                    "severity": "error",
                    "locator": locator,
                    "message": f"{label} cites '{oid}', which does not exist in material_catalog.json.",
                    "suggestion": "Use valid OWN-xxx IDs extracted by catalog_research_materials.py.",
                }
            )
        elif fact.get("status") == "planned_or_pending":
            issues.append(
                {
                    "pillar": "对得上",
                    "code": "pending_work_claimed_as_contribution",
                    "severity": "error",
                    "locator": locator,
                    "message": f"{label} binds to '{oid}', which is marked 'planned_or_pending' ({fact.get('statement', '')[:80]}).",
                    "suggestion": "Remove unperformed/pending tasks from Contributions; move them to Future Work or Limitations.",
                }
            )
        else:
            for ref in fact.get("figure_or_table_refs", []):
                allowed_figs.add(normalize_fig_table(ref))
            for m_f in FIG_TABLE_RE.finditer(fact.get("statement", "")):
                allowed_figs.add(normalize_fig_table(m_f.group(1)))
            for m_v in METRIC_VALUE_RE.finditer(fact.get("statement", "")):
                allowed_metrics.add((round(float(m_v.group(1)), 4), normalize_unit(m_v.group(2))))
    return allowed_figs, allowed_metrics


# ---------------------------------------------------------------------------
# Four-Pillar Verification Engine
# ---------------------------------------------------------------------------

def run_verification(
    draft_text: str,
    catalog: dict[str, Any],
    blueprint: dict[str, Any] | None,
) -> dict[str, Any]:
    issues: list[dict[str, Any]] = []
    own_facts = catalog.get("own_work_facts", [])
    lit_corpus = catalog.get("literature_corpus", [])
    readable_lits = [x for x in lit_corpus if x.get("readable", True)]
    lit_by_id = {x["lit_id"]: x for x in lit_corpus}
    lit_by_key = {x["cite_key"].lower(): x for x in readable_lits if x.get("cite_key")}

    parsed = parse_draft_structure(draft_text)
    sections = parsed["sections"]
    paragraphs = extract_paragraphs(sections)
    body_paragraphs = [p for p in paragraphs if p["role"] not in {"references", "appendix_mapping"}]
    body_text = "\n\n".join(p["text"] for p in body_paragraphs)

    # -----------------------------------------------------------------------
    # Pillar 1: 立得住 (Background Grounding & Anti-Cliché Check)
    # -----------------------------------------------------------------------
    bg_paragraphs = [p for p in body_paragraphs if p["role"] == "background"]
    if not bg_paragraphs and body_paragraphs:
        bg_paragraphs = body_paragraphs[:2]

    cliche_hits: list[dict[str, Any]] = []
    if not bg_paragraphs:
        issues.append(
            {
                "pillar": "立得住",
                "code": "missing_background_section",
                "severity": "error",
                "locator": "L1",
                "message": "Draft lacks an identifiable research background / introduction opening.",
                "suggestion": "Open with the concrete engineering or scientific bottleneck, domain constraints, and why prior paradigms struggle.",
            }
        )
    else:
        opening_sents = split_sentences(bg_paragraphs[0]["text"])
        for idx, sent in enumerate(opening_sents[:2]):
            for pat in CLICHE_PATTERNS:
                m = pat.search(sent)
                if m:
                    window = " ".join(opening_sents[idx : min(len(opening_sents), idx + 2)])
                    has_anchor = bool(
                        METRIC_VALUE_RE.search(window)
                        or NUMERIC_BRACKET_RE.search(window)
                        or LATEX_CITE_RE.search(window)
                        or LIT_TAG_RE.search(window)
                        or extract_author_year_citations(window)
                    )
                    sev = "warning" if has_anchor else "error"
                    code = "cliche_opening_phrase" if has_anchor else "hollow_cliche_opening"
                    cliche_hits.append({"line": bg_paragraphs[0]["start_line"], "phrase": m.group(0), "severity": sev})
                    issues.append(
                        {
                            "pillar": "立得住",
                            "code": code,
                            "severity": sev,
                            "locator": f"L{bg_paragraphs[0]['start_line']}",
                            "message": f"Detected boilerplate opening phrase '{m.group(0)}' ({'without' if sev == 'error' else 'with'} immediate technical constraint/citation).",
                            "suggestion": "Replace generic popularity claims with the specific task setting, physical/computational trade-off, and concrete failure mode.",
                        }
                    )
                    break

    bg_blob = " ".join(p["text"] for p in bg_paragraphs)
    bg_grounded = bool(
        METRIC_VALUE_RE.search(bg_blob)
        or NUMERIC_BRACKET_RE.search(bg_blob)
        or LATEX_CITE_RE.search(bg_blob)
        or LIT_TAG_RE.search(bg_blob)
        or extract_author_year_citations(bg_blob)
        or "[待补充文献证据]" in bg_blob
    )
    if bg_paragraphs and not bg_grounded:
        issues.append(
            {
                "pillar": "立得住",
                "code": "ungrounded_background_context",
                "severity": "error",
                "locator": f"L{bg_paragraphs[0]['start_line']}",
                "message": "Research background contains neither literature citations nor quantitative/technical constraints.",
                "suggestion": "Anchor background motivation in cited domain bottlenecks or explicit problem constraints.",
            }
        )

    # -----------------------------------------------------------------------
    # Pillar 2: 分得清 (Taxonomy Grouping vs. Laundry-List Detection)
    # -----------------------------------------------------------------------
    rw_paragraphs = [p for p in body_paragraphs if p["role"] == "related_work"]
    scan_for_laundry = rw_paragraphs if rw_paragraphs else [p for p in body_paragraphs if p["role"] != "contributions"]

    laundry_list_paragraphs: list[dict[str, Any]] = []
    for para in scan_for_laundry:
        # Skip markdown tables or bullet lists in contributions
        if para["text"].lstrip().startswith("|") or "\\begin{tabular}" in para["text"]:
            continue
        sents = split_sentences(para["text"])
        streak = 0
        streak_examples: list[str] = []
        for s in sents:
            is_single_summary = bool(SINGLE_WORK_SUMMARY_START_RE.search(s)) and not bool(COMPARATIVE_MARKERS_RE.search(s))
            if is_single_summary:
                streak += 1
                streak_examples.append(s[:90])
                if streak >= 3:
                    laundry_list_paragraphs.append(
                        {"line": para["start_line"], "streak": streak, "examples": list(streak_examples)}
                    )
                    issues.append(
                        {
                            "pillar": "分得清",
                            "code": "laundry_list_enumeration",
                            "severity": "error",
                            "locator": f"L{para['start_line']}",
                            "message": (
                                f"Detected {streak} consecutive single-paper summary sentences without horizontal comparison "
                                f"(e.g., '{streak_examples[0]}...')."
                            ),
                            "suggestion": "Group works by problem setting or technical route, compare trade-offs on shared dimensions, and synthesize shared limitations using contrastive connectors.",
                        }
                    )
                    break
            else:
                streak = 0
                streak_examples = []

    has_comparison_table = bool(
        re.search(r"^\|.+\|\s*\n\|[\s:\-\|]+\|", body_text, re.MULTILINE)
        or re.search(r"\\begin\{(?:tabular\*?|tabularx|longtable|xltabular|tabulary)\}", body_text)
    )
    rw_subheadings = [s["heading"] for s in sections if s["role"] == "related_work" and s.get("level", 1) >= 2]
    has_comparative_discourse = len(COMPARATIVE_MARKERS_RE.findall(body_text)) >= 2

    blueprint_groups = (blueprint or {}).get("taxonomy_groups", [])
    if blueprint is not None:
        min_groups = 2 if len(readable_lits) >= 3 else (1 if len(readable_lits) >= 1 else 0)
        if len(blueprint_groups) < min_groups:
            issues.append(
                {
                    "pillar": "分得清",
                    "code": "insufficient_taxonomy_groups_in_blueprint",
                    "severity": "error",
                    "locator": "blueprint.taxonomy_groups",
                    "message": f"Blueprint defines {len(blueprint_groups)} taxonomy group(s), expected at least {min_groups} for {len(readable_lits)} readable reference(s).",
                    "suggestion": "Organize candidate papers into >=2 technical routes or problem settings with explicit comparison dimensions.",
                }
            )
        for grp in blueprint_groups:
            gid = grp.get("group_id", "GRP-?")
            lids = grp.get("lit_ids", [])
            for lid in lids:
                if lid not in lit_by_id or not lit_by_id[lid].get("readable", True):
                    issues.append(
                        {
                            "pillar": "分得清",
                            "code": "invalid_lit_id_in_taxonomy_group",
                            "severity": "error",
                            "locator": f"blueprint.{gid}",
                            "message": f"Taxonomy group '{gid}' references unknown or unreadable literature ID '{lid}'.",
                            "suggestion": "Only include readable LIT-xxx entries from material_catalog.json.",
                        }
                    )
            if not grp.get("shared_limitations"):
                issues.append(
                    {
                        "pillar": "分得清",
                        "code": "missing_group_limitations_in_blueprint",
                        "severity": "warning",
                        "locator": f"blueprint.{gid}",
                        "message": f"Taxonomy group '{gid}' does not state applicable boundaries or shared limitations.",
                        "suggestion": "Record concrete applicable conditions and unresolved limitations for each technical route.",
                    }
                )

    if readable_lits and not (has_comparison_table or len(rw_subheadings) >= 2 or len(blueprint_groups) >= 2) and len(readable_lits) >= 3:
        issues.append(
            {
                "pillar": "分得清",
                "code": "missing_explicit_route_grouping",
                "severity": "warning",
                "locator": "Related Work",
                "message": "Draft lacks explicit route subheadings, comparative table, or multi-group taxonomy blueprint.",
                "suggestion": "Add route-grouped subheadings or a multi-dimensional comparison matrix (route, applicable conditions, limitations).",
            }
        )
    if readable_lits and not has_comparative_discourse:
        issues.append(
            {
                "pillar": "分得清",
                "code": "weak_cross_work_comparison",
                "severity": "error",
                "locator": "Related Work",
                "message": "Body text has fewer than 2 comparative/contrastive discourse markers across prior works.",
                "suggestion": "Compare prior routes along shared axes (e.g., 'Whereas Route A achieves..., it suffers from...; in contrast, Route B...').",
            }
        )

    # -----------------------------------------------------------------------
    # Pillar 3: 说得实 (Research Gap Derivation Chain)
    # -----------------------------------------------------------------------
    for para in body_paragraphs:
        for sent in split_sentences(para["text"]):
            if ABSOLUTE_GAP_RE.search(sent) and not QUALIFIED_OR_TAGGED_GAP_RE.search(sent):
                issues.append(
                    {
                        "pillar": "说得实",
                        "code": "ungrounded_absolute_gap_assertion",
                        "severity": "error",
                        "locator": f"L{para['start_line']}",
                        "message": f"Ungrounded universal gap claim detected without scope qualifier or [作者判断]/[待补充文献证据] tag: '{sent[:110]}'.",
                        "suggestion": "Derive the gap specifically from cited literature limitations, qualify with 'among the cited routes', or tag as [作者判断].",
                    }
                )

    gap_cue_re = re.compile(
        r"(research\s+gap|remains?\s+(?:an?\s+)?open|unresolved|existing\s+(?:methods|approaches|studies)\s+(?:still\s+)?(?:lack|fail|struggle)|"
        r"to\s+bridge\s+this\s+gap|研究空白|亟待解决|尚未同时兼顾|现有(?:研究|方法|工作)(?:仍|普遍)?(?:缺乏|难以|存在)|针对上述(?:不足|瓶颈|缺口))",
        re.IGNORECASE,
    )
    has_gap_section = any(p["role"] == "research_gap" and len(p["text"].strip()) >= 25 for p in body_paragraphs)
    has_gap_argument_in_draft = bool(gap_cue_re.search(body_text)) or has_gap_section
    if not has_gap_argument_in_draft:
        issues.append(
            {
                "pillar": "说得实",
                "code": "missing_explicit_gap_derivation_in_draft",
                "severity": "error",
                "locator": "Introduction / Related Work",
                "message": "Draft does not explicitly articulate a research gap connecting prior limitations to this study's target.",
                "suggestion": "Add an explicit gap derivation paragraph synthesizing cited limitations and stating how this paper bridges them.",
            }
        )

    blueprint_gaps = (blueprint or {}).get("research_gaps", [])
    own_index = build_own_verification_index(own_facts)
    if blueprint is not None:
        if not blueprint_gaps:
            issues.append(
                {
                    "pillar": "说得实",
                    "code": "missing_research_gaps_in_blueprint",
                    "severity": "error",
                    "locator": "blueprint.research_gaps",
                    "message": "argument_blueprint.json contains 0 research_gaps entries.",
                    "suggestion": "Define each research gap with derived_from_lit_ids and addressed_by_own_ids.",
                }
            )
        for gap_item in blueprint_gaps:
            gid = gap_item.get("gap_id", "GAP-?")
            from_lits = gap_item.get("derived_from_lit_ids", [])
            by_owns = gap_item.get("addressed_by_own_ids", [])
            is_author_judgment = bool(gap_item.get("is_author_judgment", False))
            if readable_lits and not from_lits and not is_author_judgment:
                issues.append(
                    {
                        "pillar": "说得实",
                        "code": "gap_not_linked_to_literature",
                        "severity": "error",
                        "locator": f"blueprint.{gid}",
                        "message": f"Research gap '{gid}' is not derived from any LIT-xxx and is not flagged as author judgment.",
                        "suggestion": "Link derived_from_lit_ids to the cited papers whose limitations motivate this gap, or set is_author_judgment=true with explicit draft label.",
                    }
                )
            for lid in from_lits:
                if lid not in lit_by_id or not lit_by_id[lid].get("readable", True):
                    issues.append(
                        {
                            "pillar": "说得实",
                            "code": "gap_references_invalid_lit_id",
                            "severity": "error",
                            "locator": f"blueprint.{gid}",
                            "message": f"Research gap '{gid}' references non-existent or unreadable '{lid}'.",
                            "suggestion": "Reference valid readable LIT-xxx IDs from material_catalog.json.",
                        }
                    )
            if not by_owns:
                issues.append(
                    {
                        "pillar": "说得实",
                        "code": "gap_not_mapped_to_own_work",
                        "severity": "warning",
                        "locator": f"blueprint.{gid}",
                        "message": f"Research gap '{gid}' does not specify addressed_by_own_ids showing how this paper fills it.",
                        "suggestion": "Map each gap to verified OWN-xxx method/experiment facts.",
                    }
                )

    # -----------------------------------------------------------------------
    # Pillar 4A: 对得上 — Contribution 1:1 Alignment with Verified Own-Work Facts
    # -----------------------------------------------------------------------
    ref_info = parse_draft_reference_list(sections, lit_corpus)
    contrib_items = extract_contribution_items(sections, paragraphs)
    # Support both canonical `contributions` / `grounded_own_ids` and legacy `contributions_map` / `own_fact_ids`
    blueprint_contribs = (blueprint or {}).get("contributions") or (blueprint or {}).get("contributions_map") or []

    # Build per-literature verified metric index so baseline numbers are verified ONLY against actually cited LIT-xxx
    lit_metrics_by_id: dict[str, set[tuple[float, str]]] = {}
    for litem in readable_lits:
        lid = litem["lit_id"]
        mset: set[tuple[float, str]] = set()
        for m_str in litem.get("conditions_and_metrics") or []:
            for mm in METRIC_VALUE_RE.finditer(str(m_str)):
                mset.add((round(float(mm.group(1)), 4), normalize_unit(mm.group(2))))
        for mm in METRIC_VALUE_RE.finditer(str(litem.get("problem_and_method") or "")):
            mset.add((round(float(mm.group(1)), 4), normalize_unit(mm.group(2))))
        lit_metrics_by_id[lid] = mset

    if not contrib_items:
        issues.append(
            {
                "pillar": "对得上",
                "code": "missing_contributions_block",
                "severity": "error",
                "locator": "Introduction (end)",
                "message": "Could not locate explicit paper contribution bullets in the draft.",
                "suggestion": "Summarize 2–4 verifiable contributions as bullet points aligned 1:1 with own methods, figures/tables, and tested metrics.",
            }
        )

    for idx, c_item in enumerate(contrib_items, start=1):
        c_text = c_item["text"]
        c_line = c_item["line"]
        inline_own_ids = OWN_TAG_RE.findall(c_text)
        bp_own_ids: list[str] = []
        if idx <= len(blueprint_contribs) and isinstance(blueprint_contribs[idx - 1], dict):
            bp_rec = blueprint_contribs[idx - 1]
            bp_own_ids = list(bp_rec.get("grounded_own_ids") or bp_rec.get("own_fact_ids") or [])
        linked_own_ids = list(dict.fromkeys(inline_own_ids + bp_own_ids))

        allowed_figs, allowed_metrics = _audit_bound_own_evidence(
            linked_own_ids=linked_own_ids,
            own_index=own_index,
            locator=f"L{c_line} (Contribution #{idx})",
            label=f"Contribution #{idx}",
            issues=issues,
        )

        # Check exaggerated generalization
        if EXAGGERATED_CONTRIB_RE.search(c_text):
            issues.append(
                {
                    "pillar": "对得上",
                    "code": "exaggerated_contribution_scope",
                    "severity": "error",
                    "locator": f"L{c_line} (Contribution #{idx})",
                    "message": f"Contribution #{idx} uses absolute/universal overclaiming language: '{c_text[:100]}'.",
                    "suggestion": "Restrict claims strictly to tested datasets, specimens, voltage ranges, and surface conditions.",
                }
            )

        # Check Fig/Table references (BOTH in prose c_text AND structured blueprint figure_or_table_refs)
        checked_fig_tokens: list[tuple[str, str]] = [(m_ft.group(1), "prose") for m_ft in FIG_TABLE_RE.finditer(c_text)]
        if idx <= len(blueprint_contribs) and isinstance(blueprint_contribs[idx - 1], dict):
            for sref in blueprint_contribs[idx - 1].get("figure_or_table_refs") or []:
                sref_str = str(sref).strip()
                if sref_str:
                    checked_fig_tokens.append((sref_str, "blueprint.figure_or_table_refs"))
        for raw_ft, src_kind in checked_fig_tokens:
            norm_ft = normalize_fig_table(raw_ft)
            if norm_ft not in allowed_figs:
                issues.append(
                    {
                        "pillar": "对得上",
                        "code": "unverified_figure_or_table_in_contribution",
                        "severity": "error",
                        "locator": f"L{c_line} (Contribution #{idx} · {src_kind})",
                        "message": f"Contribution #{idx} references '{raw_ft}' ({src_kind}), which is absent from its bound verified own-work figures/tables ({sorted(allowed_figs)}).",
                        "suggestion": "Only cite figures and tables present in the verified OWN-xxx facts bound to this contribution.",
                    }
                )

        # Check quantitative metric values strictly against bound OWN-xxx facts or specifically cited baseline clauses
        c_cited_lits: set[str] = set()
        for lid in LIT_TAG_RE.findall(c_text):
            if lid in lit_metrics_by_id:
                c_cited_lits.add(lid)
        for raw_keys in LATEX_CITE_RE.findall(c_text):
            for k in [x.strip().lower() for x in raw_keys.split(",") if x.strip()]:
                if k in lit_by_key:
                    c_cited_lits.add(lit_by_key[k]["lit_id"])
        for raw_grp in NUMERIC_BRACKET_RE.findall(c_text):
            for part in raw_grp.split(","):
                part = part.strip()
                if part.isdigit() and part in ref_info["numeric_map"]:
                    mlid = ref_info["numeric_map"][part].get("matched_lit_id")
                    if mlid:
                        c_cited_lits.add(mlid)
        for sname_raw, yr, _ in extract_author_year_citations(c_text):
            sn = sname_raw.lower()
            for item in readable_lits:
                if extract_first_author_surname(item.get("authors", "")) == sn and str(item.get("year", "")) == yr:
                    c_cited_lits.add(item["lit_id"])
                    break
        bound_lit_metrics: set[tuple[float, str]] = set()
        for lid in c_cited_lits:
            bound_lit_metrics.update(lit_metrics_by_id.get(lid, set()))

        # Exempt ONLY metrics immediately adjacent to `[待作者确认` in the same sub-phrase, and require genuine baseline attribution
        for clause in split_clauses(c_text):
            for m_val in METRIC_VALUE_RE.finditer(clause):
                num = round(float(m_val.group(1)), 4)
                unit = normalize_unit(m_val.group(2))
                pair = (num, unit)
                if pair not in allowed_metrics:
                    local_confirm_win = clause[max(0, m_val.start() - 25) : min(len(clause), m_val.end() + 25)]
                    if "[待作者确认" in local_confirm_win and not re.search(r"[,，]|\band\b", local_confirm_win):
                        continue
                    prefix = clause[: m_val.start()]
                    suffix = clause[m_val.end() :]
                    last_own = max((m.start() for m in OWN_CLAIM_CUE_RE.finditer(prefix)), default=-1)
                    last_base = max((m.start() for m in BASELINE_ATTR_RE.finditer(prefix)), default=-1)
                    post_base = bool(POST_METRIC_BASELINE_RE.match(suffix))
                    attributed_as_baseline = post_base or (last_base >= 0 and last_base > last_own)
                    if pair in bound_lit_metrics and attributed_as_baseline:
                        continue
                    issues.append(
                        {
                            "pillar": "对得上",
                            "code": "unverified_or_inflated_metric_in_contribution",
                            "severity": "error",
                            "locator": f"L{c_line} (Contribution #{idx})",
                            "message": f"Contribution #{idx} claims quantitative value '{m_val.group(0)}', which does not match its bound OWN-xxx facts (or a clearly attributed cited baseline).",
                            "suggestion": "Align contribution numbers strictly with the bound OWN-xxx facts, or attribute baseline numbers explicitly with comparative phrasing and citation.",
                        }
                    )

        # Check content-level leakage of pending-only tasks into Contributions
        c_low = c_text.lower()
        is_explicitly_future = any(k in c_low for k in ["future work", "待开展", "下一步", "planned"])
        if not is_explicitly_future:
            for psig in own_index["pending_signatures"]:
                hits = [tok for tok in psig["exclusive_tokens"] if len(tok) >= 3 and tok in c_low]
                if len(hits) >= 2:
                    issues.append(
                        {
                            "pillar": "对得上",
                            "code": "pending_experiment_overclaimed_in_contribution",
                            "severity": "error",
                            "locator": f"L{c_line} (Contribution #{idx})",
                            "message": (
                                f"Contribution #{idx} appears to claim completion of pending task {psig['id']} "
                                f"(matched pending-only terms: {hits}; source: '{psig['statement'][:85]}...')."
                            ),
                            "suggestion": "Do not claim planned/unexecuted experiments in Contributions; restrict contributions to completed work.",
                        }
                    )
                    break

    # Also audit any extra blueprint contributions beyond extracted draft bullets (prevents unverified blueprint entries in standalone mode)
    for b_idx in range(len(contrib_items), len(blueprint_contribs)):
        bp_rec = blueprint_contribs[b_idx]
        if not isinstance(bp_rec, dict):
            continue
        cid = bp_rec.get("contrib_id", f"C{b_idx + 1}")
        bp_oids = list(bp_rec.get("grounded_own_ids") or bp_rec.get("own_fact_ids") or [])
        bp_allowed_figs, _ = _audit_bound_own_evidence(
            linked_own_ids=bp_oids,
            own_index=own_index,
            locator=f"blueprint.{cid}",
            label=f"Blueprint contribution '{cid}'",
            issues=issues,
        )
        for sref in bp_rec.get("figure_or_table_refs") or []:
            sref_str = str(sref).strip()
            if sref_str and normalize_fig_table(sref_str) not in bp_allowed_figs:
                issues.append(
                    {
                        "pillar": "对得上",
                        "code": "unverified_figure_or_table_in_contribution",
                        "severity": "error",
                        "locator": f"blueprint.{cid}",
                        "message": f"Blueprint contribution '{cid}' references '{sref_str}', absent from its bound verified OWN-xxx figures/tables.",
                        "suggestion": "Only cite figures/tables present in the bound verified OWN-xxx facts.",
                    }
                )

    # -----------------------------------------------------------------------
    # Pillar 4B: 对得上 — Zero-Hallucination Citation & Metadata Audit
    # -----------------------------------------------------------------------
    for unm in ref_info["unmatched_reference_entries"]:
        issues.append(
            {
                "pillar": "对得上",
                "code": "hallucinated_or_unverified_reference_entry",
                "severity": "error",
                "locator": f"L{unm['line']} (References)",
                "message": f"Reference list entry could not be matched to any readable item in literature_corpus: '{unm['raw'][:110]}'.",
                "suggestion": "Remove fabricated/external references or add their actual verified source files to the input corpus.",
            }
        )

    cited_lit_ids: set[str] = set()
    cited_numeric_indices: set[str] = set()
    hallucinated_citations: list[dict[str, Any]] = []

    for para in body_paragraphs:
        p_text = para["text"]
        p_line = para["start_line"]

        # 1. Explicit [LIT-xxx] tags
        for lid in LIT_TAG_RE.findall(p_text):
            if lid not in lit_by_id or not lit_by_id[lid].get("readable", True):
                hallucinated_citations.append({"token": lid, "line": p_line})
                issues.append(
                    {
                        "pillar": "对得上",
                        "code": "invalid_or_unreadable_lit_tag",
                        "severity": "error",
                        "locator": f"L{p_line}",
                        "message": f"In-text tag '{lid}' does not exist or is unreadable in material_catalog.json.",
                        "suggestion": "Only cite readable LIT-xxx entries.",
                    }
                )
            else:
                cited_lit_ids.add(lid)

        # 2. LaTeX \cite{...}
        for raw_keys in LATEX_CITE_RE.findall(p_text):
            for k in [x.strip() for x in raw_keys.split(",") if x.strip()]:
                k_low = k.lower()
                if k_low in lit_by_key:
                    cited_lit_ids.add(lit_by_key[k_low]["lit_id"])
                elif k_low in ref_info["bibitem_map"] and ref_info["bibitem_map"][k_low]["matched_lit_id"]:
                    cited_lit_ids.add(ref_info["bibitem_map"][k_low]["matched_lit_id"])
                else:
                    hallucinated_citations.append({"token": f"\\cite{{{k}}}", "line": p_line})
                    issues.append(
                        {
                            "pillar": "对得上",
                            "code": "hallucinated_latex_cite_key",
                            "severity": "error",
                            "locator": f"L{p_line}",
                            "message": f"LaTeX citation key '{k}' does not match any cite_key in literature_corpus.",
                            "suggestion": "Replace with a verified cite_key from material_catalog.json or mark [待补充文献证据].",
                        }
                    )

        # 3. Numeric brackets [1], [1-3], [2, 5]
        for raw_grp in NUMERIC_BRACKET_RE.findall(p_text):
            expanded: list[int] = []
            for part in raw_grp.split(","):
                part = part.strip()
                m_rng = re.match(r"^(\d+)\s*[\-–]\s*(\d+)$", part)
                if m_rng:
                    a, b = int(m_rng.group(1)), int(m_rng.group(2))
                    if a <= b and (b - a) <= 50:
                        expanded.extend(range(a, b + 1))
                elif part.isdigit():
                    expanded.append(int(part))
            for num in expanded:
                s_num = str(num)
                cited_numeric_indices.add(s_num)
                if ref_info["has_reference_section"] and ref_info["numeric_map"]:
                    rec = ref_info["numeric_map"].get(s_num)
                    if rec is None:
                        hallucinated_citations.append({"token": f"[{s_num}]", "line": p_line})
                        issues.append(
                            {
                                "pillar": "对得上",
                                "code": "dangling_or_hallucinated_numeric_citation",
                                "severity": "error",
                                "locator": f"L{p_line}",
                                "message": f"In-text citation '[{s_num}]' has no corresponding entry in the References section.",
                                "suggestion": "Remove unverified citation numbers or add the verified source from literature_corpus to References.",
                            }
                        )
                    elif rec["matched_lit_id"]:
                        cited_lit_ids.add(rec["matched_lit_id"])
                    else:
                        hallucinated_citations.append({"token": f"[{s_num}]", "line": p_line})
                else:
                    if num < 1 or num > len(readable_lits):
                        hallucinated_citations.append({"token": f"[{s_num}]", "line": p_line})
                        issues.append(
                            {
                                "pillar": "对得上",
                                "code": "out_of_bounds_numeric_citation",
                                "severity": "error",
                                "locator": f"L{p_line}",
                                "message": f"In-text citation '[{s_num}]' exceeds total readable corpus count ({len(readable_lits)}) and no Reference list is provided.",
                                "suggestion": "Include a complete References list mapping [n] to real literature_corpus entries.",
                            }
                        )

        # 4. Author-Year citations: (Guo et al., 2020), (Guo & Wang, 2020; Li, 2021), Guo et al. (2020), (张伟 等, 2024)
        for surname_raw, yr, raw_tok in extract_author_year_citations(p_text):
            sname = surname_raw.lower()
            matched_ay = [
                item
                for item in readable_lits
                if extract_first_author_surname(item.get("authors", "")) == sname
                and (str(item.get("year", "")) == yr or abs(int(item["year"]) - int(yr)) <= 1 if str(item.get("year", "")).isdigit() else False)
            ]
            if matched_ay:
                cited_lit_ids.add(matched_ay[0]["lit_id"])
            else:
                hallucinated_citations.append({"token": raw_tok, "line": p_line})
                issues.append(
                    {
                        "pillar": "对得上",
                        "code": "unverified_author_year_citation",
                        "severity": "error",
                        "locator": f"L{p_line}",
                        "message": f"Author-year citation '{raw_tok}' does not match any author+year in literature_corpus.",
                        "suggestion": "Verify author spelling and publication year against material_catalog.json.",
                    }
                )

    if cited_numeric_indices and not ref_info["has_reference_section"]:
        issues.append(
            {
                "pillar": "对得上",
                "code": "numeric_citations_without_reference_section",
                "severity": "warning",
                "locator": "References",
                "message": "Draft uses numeric citations [n] in body text but omits a References section.",
                "suggestion": "Append a formatted References list so every [n] maps unambiguously to author, year, title, and venue.",
            }
        )

    # Check unused numeric reference entries only when numeric citations are in use
    bp_style = ((blueprint or {}).get("citation_style") or "").lower()
    if cited_numeric_indices or bp_style == "numeric" or (not cited_lit_ids and ref_info["numeric_map"]):
        for s_num, rec in ref_info["numeric_map"].items():
            if s_num not in cited_numeric_indices:
                issues.append(
                    {
                        "pillar": "对得上",
                        "code": "uncited_reference_entry",
                        "severity": "warning",
                        "locator": f"L{rec['line']} ([{s_num}])",
                        "message": f"Reference [{s_num}] is listed in References but never cited in the body text.",
                        "suggestion": "Cite [{s_num}] on a concrete claim in Related Work or remove uncited entries.",
                    }
                )

    # Coverage statistics
    readable_count = len(readable_lits)
    coverage_ratio = round(len(cited_lit_ids) / readable_count, 4) if readable_count > 0 else 0.0
    cutoff_yr = catalog.get("corpus_stats", {}).get("recent_literature_cutoff_year", 2020)
    recent_lits = [x["lit_id"] for x in readable_lits if str(x.get("year", "")).isdigit() and int(x["year"]) >= cutoff_yr]
    cited_recent = [lid for lid in recent_lits if lid in cited_lit_ids]
    recent_cov_ratio = round(len(cited_recent) / len(recent_lits), 4) if recent_lits else (0.0 if readable_count == 0 else 1.0)

    if readable_count > 0 and len(cited_lit_ids) == 0:
        issues.append(
            {
                "pillar": "对得上",
                "code": "zero_corpus_citations_in_draft",
                "severity": "error",
                "locator": "Draft",
                "message": f"Literature corpus contains {readable_count} readable paper(s), but 0 were cited in the draft.",
                "suggestion": "Ground background and related-work comparisons in the provided literature_corpus.",
            }
        )
    elif readable_count >= 3 and coverage_ratio < 0.5:
        issues.append(
            {
                "pillar": "对得上",
                "code": "low_literature_corpus_coverage",
                "severity": "warning",
                "locator": "Draft",
                "message": f"Only {len(cited_lit_ids)}/{readable_count} ({coverage_ratio:.0%}) of provided readable papers are cited.",
                "suggestion": "Verify whether omitted papers represent key prior baselines or recent progress that should be compared.",
            }
        )

    # Blueprint-to-draft alignment check: ensure every LIT-xxx in taxonomy_groups is actually cited in body
    if blueprint is not None and readable_lits:
        bp_lit_ids = {
            lid
            for grp in blueprint_groups
            for lid in (grp.get("lit_ids") or [])
            if lid in lit_by_id and lit_by_id[lid].get("readable", True)
        }
        uncited_bp = sorted(bp_lit_ids - cited_lit_ids)
        if uncited_bp:
            issues.append(
                {
                    "pillar": "对得上",
                    "code": "blueprint_lit_not_cited_in_draft",
                    "severity": "warning",
                    "locator": "blueprint.taxonomy_groups",
                    "message": f"Literature ID(s) {uncited_bp} appear in argument_blueprint taxonomy_groups but were never cited in the draft body.",
                    "suggestion": "Cite every grouped literature record on a specific comparative claim in Related Work.",
                }
            )

    errors = [i for i in issues if i["severity"] == "error"]
    warnings = [i for i in issues if i["severity"] == "warning"]

    pillar_pass = {}
    for p_name in ("立得住", "分得清", "说得实", "对得上"):
        pillar_pass[p_name] = not any(i["pillar"] == p_name and i["severity"] == "error" for i in issues)

    overall_status = "pass" if not errors else "needs_revision"

    return {
        "status": overall_status,
        "error_count": len(errors),
        "warning_count": len(warnings),
        "pillar_status": pillar_pass,
        "metrics": {
            "background_cliche_hits": len(cliche_hits),
            "laundry_list_paragraphs": len(laundry_list_paragraphs),
            "has_comparison_table": has_comparison_table,
            "related_work_subheadings_count": len(rw_subheadings),
            "taxonomy_groups_in_blueprint": len(blueprint_groups),
            "research_gaps_in_blueprint": len(blueprint_gaps),
            "contributions_detected": len(contrib_items),
            "hallucinated_or_unverified_citations": len(hallucinated_citations) + len(ref_info["unmatched_reference_entries"]),
            "cited_literature_count": len(cited_lit_ids),
            "readable_corpus_count": readable_count,
            "literature_coverage_ratio": coverage_ratio,
            "recent_literature_coverage_ratio": recent_cov_ratio,
            "cited_lit_ids": sorted(cited_lit_ids),
        },
        "issues": issues,
    }


def render_audit_markdown(report: dict[str, Any], draft_path: str) -> str:
    lines = [
        "# 引言与相关工作四维对齐核验报告（Intro & Related Work Audit Report）",
        "",
        f"- **核验稿件**：`{draft_path}`",
        f"- **总体状态**：`**{report['status'].upper()}**`（Errors: `{report['error_count']}`，Warnings: `{report['warning_count']}`）",
        "",
        "## 1. 四维核心指标总览（立得住 · 分得清 · 说得实 · 对得上）",
        "",
        "| 维度 | 状态 | 关键核验结果 |",
        "|---|---|---|",
    ]
    m = report["metrics"]
    p = report["pillar_status"]
    lines.append(
        f"| **立得住**（研究背景） | {'PASS' if p['立得住'] else 'FAIL'} | 空洞套话命中：`{m['background_cliche_hits']}` 处 |"
    )
    lines.append(
        f"| **分得清**（相关工作分组） | {'PASS' if p['分得清'] else 'FAIL'} | 流水账段落：`{m['laundry_list_paragraphs']}` 处；对比矩阵表：`{m['has_comparison_table']}`；蓝图分组数：`{m['taxonomy_groups_in_blueprint']}` |"
    )
    lines.append(
        f"| **说得实**（研究空白推导） | {'PASS' if p['说得实'] else 'FAIL'} | 蓝图空白推导链：`{m['research_gaps_in_blueprint']}` 条 |"
    )
    lines.append(
        f"| **对得上**（贡献与引用核验） | {'PASS' if p['对得上'] else 'FAIL'} | 识别贡献条目：`{m['contributions_detected']}` 条；幻觉/未证实引用：`{m['hallucinated_or_unverified_citations']}` 处；文献覆盖率：`{m['cited_literature_count']}/{m['readable_corpus_count']}` (`{m['literature_coverage_ratio']:.0%}`) |"
    )
    lines.append("")
    lines.append("## 2. 逐项问题与修正建议")
    lines.append("")
    if not report["issues"]:
        lines.append("- 未检出结构、事实对齐或引用真实性错误，四维核验全部通过。")
    else:
        for idx, iss in enumerate(report["issues"], start=1):
            lines.append(
                f"{idx}. **[{iss['severity'].upper()}][{iss['pillar']} · `{iss['code']}`]** @ `{iss['locator']}`  \n"
                f"   - **问题**：{iss['message']}  \n"
                f"   - **修正建议**：{iss['suggestion']}"
            )
    lines.append("")
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Verify Introduction & Related Work draft against material_catalog.json and argument_blueprint.json."
    )
    parser.add_argument("--catalog", required=True, help="Path to material_catalog.json.")
    parser.add_argument("--draft", required=True, help="Path to draft (.md or .tex).")
    parser.add_argument("--blueprint", default=None, help="Optional path to argument_blueprint.json.")
    parser.add_argument("--out-json", required=True, help="Output JSON path for intro_audit.json.")
    parser.add_argument("--out-md", required=True, help="Output Markdown path for intro_audit.md.")
    parser.add_argument("--strict", action="store_true", help="Exit with code 2 when any error is detected.")
    args = parser.parse_args()

    catalog = json.loads(Path(args.catalog).read_text(encoding="utf-8-sig"))
    draft_path = Path(args.draft)
    draft_text = draft_path.read_text(encoding="utf-8-sig")
    blueprint = None
    if args.blueprint and Path(args.blueprint).exists():
        blueprint = json.loads(Path(args.blueprint).read_text(encoding="utf-8-sig"))

    report = run_verification(draft_text=draft_text, catalog=catalog, blueprint=blueprint)

    out_json = Path(args.out_json)
    out_json.parent.mkdir(parents=True, exist_ok=True)
    out_json.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    out_md = Path(args.out_md)
    out_md.parent.mkdir(parents=True, exist_ok=True)
    out_md.write_text(render_audit_markdown(report, draft_path.as_posix()), encoding="utf-8")

    print(
        json.dumps(
            {
                "status": report["status"],
                "error_count": report["error_count"],
                "warning_count": report["warning_count"],
                "pillar_status": report["pillar_status"],
                "out_json": out_json.as_posix(),
                "out_md": out_md.as_posix(),
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    if args.strict and report["error_count"] > 0:
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
