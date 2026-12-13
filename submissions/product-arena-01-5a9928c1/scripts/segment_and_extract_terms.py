#!/usr/bin/env python3
"""Multi-format scientific literature segmenter, invariant-token extractor, and glossary builder.

Supports:
- `.pdf` (adaptive backend: `fitz`/PyMuPDF preferred; pure-Python `pypdf` double-column
  geometric `cm @ tm` fallback with PUA Symbol recovery, header/footer & watermark filtering,
  and de-hyphenation; zero mandatory third-party pip requirement for non-PDF inputs).
- `.md` / `.markdown`, `.txt`, `.tex` (LaTeX), `.xml` / `.nxml` (JATS XML), `.json`.

Outputs:
1. `segments.json`: Ordered, traceable `SEG-0001..SEG-NNNN` units with `unit_type`,
   `section_title`, `locator`, sentence sub-units, and `invariants` (numbers+units,
   equations/symbols, citations, figure/table references).
2. `glossary_candidates.json`: Extracted domain compound terms and first-occurrence
   abbreviations (`Full Term (ABBR)`), merged with optional `--user-glossary`.
3. Optional `--init-bilingual-skeleton`: Pre-aligned `bilingual_segments.json` skeleton
   for incremental batch translation under Harbor's 64-request budget.
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import math
import re
import statistics
import sys
import xml.etree.ElementTree as ET
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from contract_guard import (  # noqa: E402
    UNIT_PATTERN_SSOT,
    ContractGuardError,
    assert_safe_io_paths,
    dump_strict_json,
    is_meta_or_artifact_file,
    load_strict_json_any,
    load_strict_json_object,
)

# ---------------------------------------------------------------------------
# Scientific text cleaning & PUA Symbol recovery (for legacy scientific PDFs)
# ---------------------------------------------------------------------------

LIGATURE_MAP: dict[str, str] = {
    "\ufb00": "ff",
    "\ufb01": "fi",
    "\ufb02": "fl",
    "\ufb03": "ffi",
    "\ufb04": "ffl",
    "\ufb05": "ft",
    "\ufb06": "st",
    "\u00a0": " ",
    "\u200b": "",
    "\ufeff": "",
    "\u00ad": "",
}

PUA_SYMBOL_MAP: dict[str, str] = {
    "\uf020": " ",
    "\uf022": "∀",
    "\uf024": "∃",
    "\uf025": "%",
    "\uf027": "′",
    "\uf028": "(",
    "\uf029": ")",
    "\uf02a": "×",
    "\uf02b": "+",
    "\uf02c": ",",
    "\uf02d": "−",
    "\uf02e": ".",
    "\uf02f": "/",
    "\uf03a": ":",
    "\uf03b": ";",
    "\uf03c": "<",
    "\uf03d": "=",
    "\uf03e": ">",
    "\uf040": "≅",
    "\uf044": "Δ",
    "\uf046": "Φ",
    "\uf047": "Γ",
    "\uf04c": "Λ",
    "\uf050": "Π",
    "\uf051": "Θ",
    "\uf053": "Σ",
    "\uf055": "Υ",
    "\uf057": "Ω",
    "\uf058": "Ξ",
    "\uf059": "Ψ",
    "\uf05b": "[",
    "\uf05d": "]",
    "\uf05e": "^",
    "\uf05f": "_",
    "\uf061": "α",
    "\uf062": "β",
    "\uf063": "χ",
    "\uf064": "δ",
    "\uf065": "ε",
    "\uf066": "φ",
    "\uf067": "γ",
    "\uf068": "η",
    "\uf069": "ι",
    "\uf06a": "ϕ",
    "\uf06b": "κ",
    "\uf06c": "λ",
    "\uf06d": "μ",
    "\uf06e": "ν",
    "\uf06f": "ο",
    "\uf070": "π",
    "\uf071": "θ",
    "\uf072": "ρ",
    "\uf073": "σ",
    "\uf074": "τ",
    "\uf075": "υ",
    "\uf076": "ϖ",
    "\uf077": "ω",
    "\uf078": "ξ",
    "\uf079": "ψ",
    "\uf07a": "ζ",
    "\uf07b": "{",
    "\uf07c": "|",
    "\uf07d": "}",
    "\uf07e": "~",
    "\uf0a3": "≤",
    "\uf0a5": "∞",
    "\uf0ab": "↔",
    "\uf0ac": "←",
    "\uf0ad": "↑",
    "\uf0ae": "→",
    "\uf0af": "↓",
    "\uf0b0": "°",
    "\uf0b1": "±",
    "\uf0b2": "″",
    "\uf0b3": "≥",
    "\uf0b4": "×",
    "\uf0b5": "∝",
    "\uf0b6": "∂",
    "\uf0b7": "•",
    "\uf0b8": "÷",
    "\uf0b9": "≠",
    "\uf0ba": "≡",
    "\uf0bb": "≈",
    "\uf0bc": "…",
    "\uf0c5": "⊕",
    "\uf0c6": "∅",
    "\uf0ce": "∈",
    "\uf0cf": "∉",
    "\uf0d0": "∠",
    "\uf0d1": "∇",
    "\uf0d6": "√",
    "\uf0d7": "⋅",
    "\uf0de": "⇒",
    "\uf0e5": "∑",
    "\uf0ec": "{",
    "\uf0ed": "|",
    "\uf0ee": "}",
    "\uf0ef": "|",
    "\uf0f2": "∫",
}

_PUA_RE = re.compile(r"[\ue000-\uf8ff]")


def clean_scientific_text(text: str) -> tuple[str, dict[str, Any]]:
    """Normalize ligatures, recover legacy PUA math symbols, and clean spaces."""
    lig_cnt = 0
    chars: list[str] = []
    for ch in text:
        if ch in LIGATURE_MAP:
            lig_cnt += 1
            chars.append(LIGATURE_MAP[ch])
        else:
            chars.append(ch)
    s = "".join(chars)

    pua_replaced = 0
    unmapped_pua: dict[str, int] = {}

    def _pua_sub(m: re.Match[str]) -> str:
        nonlocal pua_replaced
        ch = m.group(0)
        if ch in PUA_SYMBOL_MAP:
            pua_replaced += 1
            return PUA_SYMBOL_MAP[ch]
        code = f"U+{ord(ch):04X}"
        unmapped_pua[code] = unmapped_pua.get(code, 0) + 1
        return ch

    s = _PUA_RE.sub(_pua_sub, s)
    s = re.sub(r"[ \t]+", " ", s).strip()
    return s, {
        "ligatures_normalized": lig_cnt,
        "pua_replaced": pua_replaced,
        "unmapped_pua": unmapped_pua,
    }


def join_wrapped_lines(lines: list[str]) -> tuple[str, int]:
    """Join wrapped PDF/plain-text lines while de-hyphenating soft line-breaks."""
    if not lines:
        return "", 0
    dehyph = 0
    buf = ""
    compound_prefixes = {
        "additive", "non", "self", "multi", "high", "low", "two", "three",
        "double", "single", "wall", "cross", "inter", "electro", "quasi",
        "semi", "micro", "nano", "macro", "co", "re", "pre", "post", "sub",
    }
    for raw in lines:
        line = raw.strip()
        if not line:
            continue
        if not buf:
            buf = line
            continue
        if re.search(r"[a-z]{2}-$", buf) and re.match(r"^[a-z]", line):
            prefix = buf.rstrip("-").split()[-1].lower() if buf.rstrip("-").split() else ""
            if prefix in compound_prefixes:
                buf = buf + line
            else:
                buf = buf[:-1] + line
                dehyph += 1
        else:
            buf = buf + " " + line
    return re.sub(r"\s{2,}", " ", buf).strip(), dehyph


# ---------------------------------------------------------------------------
# Heading, caption, equation, reference & sentence patterns
# ---------------------------------------------------------------------------

SECTION_HEADING_RE = re.compile(
    r"^(?:"
    r"(?:[IVXLCDM]+\.\s+[A-Z])|"
    r"(?:[A-Z]\.\s+[A-Z][A-Za-z])|"
    r"(?:\d+(?:\.\d+){0,3}\.?\s+[A-Z\u4e00-\u9fff])|"
    r"(?:Abstract|ABSTRACT|Introduction|INTRODUCTION|Background|BACKGROUND|"
    r"Related\s+Work|RELATED\s+WORK|Materials?\s+and\s+Methods?|MATERIALS?\s+AND\s+METHODS?|"
    r"Methods?|METHODS?|Methodology|METHODOLOGY|Experimental(?:\s+Setup|\s+Results?)?|"
    r"Results?(?:\s+and\s+Discussion)?|RESULTS?(?:\s+AND\s+DISCUSSION)?|"
    r"Discussion|DISCUSSION|Conclusion(?:s)?|CONCLUSION(?:S)?|"
    r"Acknowledgments?|ACKNOWLEDGMENTS?|Acknowledgements?|ACKNOWLEDGEMENTS?|"
    r"References(?:\s+and\s+Notes)?|REFERENCES(?:\s+AND\s+NOTES)?|"
    r"Bibliography|BIBLIOGRAPHY|Appendix|APPENDIX)\b"
    r")"
)

REF_HEADING_RE = re.compile(
    r"^(?:\d+\.?\s+|[IVXLCDM]+\.\s+)?(?:References(?:\s+and\s+Notes)?|Bibliography|参考文献)\s*$",
    re.IGNORECASE,
)

POST_REF_HEADING_RE = re.compile(
    r"^(?:\d+\.?\s+|[IVXLCDM]+\.\s+)?(?:Appendix|Acknowledgments?|Acknowledgements?|Supplementary|Author\s+Biograph)\b",
    re.IGNORECASE,
)

CAPTION_START_RE = re.compile(
    r"^(?:Fig(?:ure)?\.?\s*S?\d+[A-Za-z]?|TABLE\s+[IVXLCDM0-9]+|Table\s+S?\d+[A-Za-z]?)(?:\s*[:.\-–—]|\s+[A-Z(])"
)

REF_ITEM_RE = re.compile(r"^(?:\[(\d{1,4})\]|(\d{1,4})\.)\s+\S")
EQ_TRAILING_NUM_RE = re.compile(r"(?:\s|^)\((\d{1,3}[a-z]?)\)\s*$")

ABBR_PROTECT_LIST = (
    "Fig.", "Figs.", "Eq.", "Eqs.", "Ref.", "Refs.", "Sec.", "Secs.", "Tab.",
    "et al.", "i.e.", "e.g.", "vs.", "cf.", "ca.", "approx.", "Dr.", "Prof.",
    "No.", "Vol.", "pp.", "Inc.", "Ltd.", "Co.", "Jr.", "Sr.", "St.", "wt.", "at.",
)


def split_scientific_sentences(text: str, segment_id: str) -> list[dict[str, str]]:
    """Split a scientific paragraph into traceable sentences without breaking abbreviations."""
    cleaned = text.strip()
    if not cleaned:
        return []
    protected = cleaned
    placeholders: dict[str, str] = {}

    # Protect inline math $...$
    for idx, m in enumerate(re.finditer(r"\$[^$\n]+\$", protected)):
        tok = f"__MATH_{idx}__"
        placeholders[tok] = m.group(0)
    for tok, val in placeholders.items():
        protected = protected.replace(val, tok, 1)

    # Protect standard scientific abbreviations
    for abbr in ABBR_PROTECT_LIST:
        protected = protected.replace(abbr, abbr[:-1] + "<DOT>")
        protected = protected.replace(abbr.lower(), abbr[:-1].lower() + "<DOT>")

    # Protect single uppercase author initials like "H. Liu"
    protected = re.sub(r"\b([A-Z])\.(?=\s+[A-Z])", r"\1<DOT>", protected)
    # Protect decimal points
    protected = re.sub(r"(?<=\d)\.(?=\d)", "<DEC>", protected)

    raw_parts = re.split(r"(?<=[.!?])\s+(?=[A-Z0-9\[\(\"$“]|__MATH_)", protected)
    sentences: list[dict[str, str]] = []
    for idx, part in enumerate(raw_parts, start=1):
        restored = part.replace("<DOT>", ".").replace("<DEC>", ".")
        for tok, val in placeholders.items():
            restored = restored.replace(tok, val)
        restored = restored.strip()
        if restored:
            sentences.append(
                {
                    "sentence_id": f"{segment_id}.S{idx}",
                    "text": restored,
                }
            )
    if not sentences:
        sentences.append({"sentence_id": f"{segment_id}.S1", "text": cleaned})
    return sentences


# ---------------------------------------------------------------------------
# Invariant Token Extraction (Numbers+Units, Equations, Citations, Fig/Tab)
# ---------------------------------------------------------------------------

UNIT_PATTERN = UNIT_PATTERN_SSOT

NUM_UNIT_RE = re.compile(
    rf"(?<![A-Za-z0-9_])"
    rf"(?:[+\-−]?\d+(?:\.\d+)?(?:\s*(?:±|\+/-|–|—|-|to)\s*[+\-−]?\d+(?:\.\d+)?)?"
    rf"(?:\s*[×x*]\s*10\^?{{?[+\-−]?\d+}}?|[eE][+\-−]?\d+)?)"
    rf"\s*{UNIT_PATTERN}(?:\s*RH)?(?![A-Za-z/0-9²³^·])"
)

SCI_NOTATION_RE = re.compile(
    r"(?<![A-Za-z0-9_])[+\-−]?\d+(?:\.\d+)?(?:\s*[×x]\s*10(?:\^\{?[+\-−]?\d+\}?|[+\-−]?\d+)|[eE][+\-−]?\d+)\b"
)

INLINE_LATEX_RE = re.compile(r"(?:\$\$[\s\S]+?\$\$|\$[^$\n]+\$|\\\([\s\S]+?\\\)|\\\[[\s\S]+?\\\])")
EQ_REF_RE = re.compile(r"\b(?:Eqs?\.?|Equations?)\s*\(\d+[a-z]?\)(?:\s*(?:[-–—]|and|,)\s*\(\d+[a-z]?\))*", re.IGNORECASE)
SYMBOLIC_ASSIGN_RE = re.compile(
    r"\b[A-Za-zα-ωΑ-Ω](?:_\{?[A-Za-z0-9]+\}?|\^[A-Za-z0-9]+)?\s*[=≈≤≥]\s*[+-]?[A-Za-z0-9α-ωΑ-Ω_.^/{}()+\-×*/]+"
)

BRACKET_CIT_RE = re.compile(
    r"\[\s*\d{1,3}(?:\s*(?:[-–—]|,)\s*\d{1,3})*\s*\]"
)
AUTHOR_YEAR_CIT_RE = re.compile(
    r"\([A-Z][A-Za-z\-]+(?:\s+(?:et\s+al\.|and\s+[A-Z][A-Za-z\-]+|&\s+[A-Z][A-Za-z\-]+))?,\s*(?:19|20)\d{2}[a-z]?"
    r"(?:\s*;\s*[A-Z][A-Za-z\-]+(?:\s+et\s+al\.)?,\s*(?:19|20)\d{2}[a-z]?)*\)"
)

FIG_TAB_REF_RE = re.compile(
    r"\b(?:Supplementary\s+)?"
    r"(?:Figs?\.?|Figures?|Tables?|TABLE)\s*"
    r"(?:S?\d+[A-Za-z]?(?:\([a-z]\))?|[IVXLCDM]+)"
    r"(?:\s*(?:[-–—]|,|and)\s*(?:S?\d+[A-Za-z]?(?:\([a-z]\))?|[IVXLCDM]+|\([a-z]\)))*"
)


def _dedup_preserve(items: list[str]) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for raw in items:
        val = re.sub(r"\s+", " ", raw.strip())
        if val and val not in seen:
            seen.add(val)
            out.append(val)
    return out


def extract_invariants(text: str, unit_type: str = "paragraph") -> dict[str, list[str]]:
    """Extract invariant scientific anchors that must remain conserved in translation."""
    if unit_type == "reference":
        return {
            "numbers_and_units": [],
            "equations_and_symbols": [],
            "citations": _dedup_preserve([m.group(0) for m in re.finditer(r"^\[?\d{1,4}\]?", text.strip())]),
            "figure_table_refs": [],
        }

    nums = [m.group(0) for m in NUM_UNIT_RE.finditer(text)]
    nums.extend(m.group(0) for m in SCI_NOTATION_RE.finditer(text))

    eqs = [m.group(0) for m in INLINE_LATEX_RE.finditer(text)]
    eqs.extend(m.group(0) for m in EQ_REF_RE.finditer(text))
    if unit_type == "equation":
        m_num = EQ_TRAILING_NUM_RE.search(text)
        if m_num:
            eqs.append(f"({m_num.group(1)})")
    for m_sym in SYMBOLIC_ASSIGN_RE.finditer(text):
        cand = m_sym.group(0).strip()
        # Avoid overlapping with numbers_and_units if purely numeric RHS already captured, keep variable LHS=RHS
        if "=" in cand or "≈" in cand or "≤" in cand or "≥" in cand:
            eqs.append(cand)

    cits = [m.group(0) for m in BRACKET_CIT_RE.finditer(text)]
    cits.extend(m.group(0) for m in AUTHOR_YEAR_CIT_RE.finditer(text))

    fig_tabs = [m.group(0) for m in FIG_TAB_REF_RE.finditer(text)]

    return {
        "numbers_and_units": _dedup_preserve(nums),
        "equations_and_symbols": _dedup_preserve(eqs),
        "citations": _dedup_preserve(cits),
        "figure_table_refs": _dedup_preserve(fig_tabs),
    }


# ---------------------------------------------------------------------------
# Domain Terminology & First-Occurrence Abbreviation Extractor
# ---------------------------------------------------------------------------

STOPWORDS = {
    "a", "an", "the", "of", "in", "on", "at", "to", "for", "with", "by", "from",
    "into", "onto", "upon", "within", "without", "between", "among", "through",
    "during", "before", "after", "above", "below", "under", "over", "across",
    "and", "or", "but", "nor", "so", "yet", "as", "if", "than", "that", "this",
    "these", "those", "which", "who", "whom", "whose", "where", "when", "why",
    "how", "is", "are", "was", "were", "be", "been", "being", "have", "has",
    "had", "do", "does", "did", "can", "could", "may", "might", "shall", "should",
    "will", "would", "must", "not", "no", "only", "also", "very", "more", "most",
    "less", "least", "such", "same", "other", "another", "each", "every", "both",
    "all", "any", "some", "many", "much", "few", "several", "various", "different",
    "its", "their", "our", "we", "they", "it", "he", "she", "his", "her",
    "using", "used", "use", "based", "shown", "shows", "show", "showed",
    "figure", "fig", "figs", "table", "tables", "section", "equation", "eq",
    "paper", "study", "work", "method", "results", "result", "conclusion",
    "conclusions", "introduction", "abstract", "proposed", "respectively",
    "however", "therefore", "thus", "moreover", "furthermore", "whereas", "while",
    "although", "despite", "because", "since", "due", "compared", "according",
}

# Built-in suggested Chinese translations for frequent scientific/robotics/electroadhesion terms
BUILTIN_TERM_SUGGESTIONS: dict[str, str] = {
    "electroadhesion": "静电吸附",
    "electrostatic adhesion": "静电吸附",
    "electroadhesive pad": "静电吸附垫",
    "electroadhesive": "静电吸附",
    "electrostatic chuck": "静电吸盘",
    "wall-climbing robot": "爬壁机器人",
    "climbing robot": "爬壁机器人",
    "interdigital electrode": "叉指电极",
    "interdigitated electrode": "叉指电极",
    "coplanar electrode": "共面电极",
    "comb electrode": "梳状电极",
    "dielectric layer": "介电层",
    "dielectric breakdown": "介电击穿",
    "dielectric constant": "介电常数",
    "relative permittivity": "相对介电常数",
    "breakdown voltage": "击穿电压",
    "applied voltage": "施加电压",
    "adhesion force": "吸附力",
    "normal adhesion force": "法向吸附力",
    "shear adhesion force": "剪切吸附力",
    "shear adhesion pressure": "剪切吸附压强",
    "adhesion pressure": "吸附压强",
    "electrostatic force": "静电力",
    "peeling angle": "剥离角",
    "peeling force": "剥离力",
    "relative humidity": "相对湿度",
    "surface roughness": "表面粗糙度",
    "polydimethylsiloxane": "聚二甲基硅氧烷",
    "polyethylene terephthalate": "聚对苯二甲酸乙二醇酯",
    "polyimide": "聚酰亚胺",
    "carbon nanotube": "碳纳米管",
    "dielectric elastomer": "介电弹性体",
    "dielectric elastomer actuator": "介电弹性体驱动器",
    "printed circuit board": "印制电路板",
    "flexible printed circuit": "柔性印制电路",
    "leakage current": "漏电流",
    "power consumption": "功耗",
    "payload capacity": "负载能力",
    "finite element analysis": "有限元分析",
    "finite element method": "有限元法",
    "charge relaxation": "电荷弛豫",
    "residual charge": "残余电荷",
    "compliant mechanism": "柔顺机构",
    "electrostatic actuator": "静电驱动器",
}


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


def _canonicalize_phrase(phrase: str) -> str:
    parts = phrase.strip().split()
    if not parts:
        return ""
    norm = [p.lower() for p in parts[:-1]] + [_singularize(parts[-1])]
    return " ".join(norm)


def _match_acronym_expansion(before_paren: str, abbr: str) -> str | None:
    """Extract the trailing multi-word expansion matching `abbr` (e.g. 'electroadhesion' -> 'EA')."""
    words = re.findall(r"[A-Za-z][A-Za-z0-9\-]*", before_paren)
    if not words:
        return None
    max_window = min(len(words), len(abbr) + 3)
    abbr_low = abbr.lower()

    # Check single compound word like "electroadhesion (EA)" or "polydimethylsiloxane (PDMS)"
    last_w = words[-1]
    if len(abbr) >= 2 and len(last_w) >= 6:
        idx = 0
        matched = 0
        for ch in abbr_low:
            pos = last_w.lower().find(ch, idx)
            if pos != -1:
                matched += 1
                idx = pos + 1
        if matched == len(abbr_low) and last_w[0].lower() == abbr_low[0]:
            # Check if preceding word also contributes or if single word suffices
            if len(words) >= 2 and words[-2][0].lower() == abbr_low[0] and last_w[0].lower() == abbr_low[-1]:
                pass
            elif len(abbr) <= 4 and any(
                k in last_w.lower() for k in ("electro", "poly", "micro", "nano", "thermo", "magneto", "piezo")
            ):
                return last_w

    # Multi-word initials matching from right to left
    for win in range(min(len(words), 2), max_window + 1):
        cand_words = words[-win:]
        if cand_words[0].lower() in STOPWORDS or cand_words[-1].lower() in STOPWORDS:
            continue
        content_initials = "".join(w[0].lower() for w in cand_words if w.lower() not in {"of", "and", "for", "in", "the", "to", "a"})
        all_initials = "".join(w[0].lower() for w in cand_words)
        if content_initials == abbr_low or all_initials == abbr_low:
            return " ".join(cand_words)
        # Allow hyphenated words contributing multiple initials, e.g. "wall-climbing robot (WCR)"
        expanded_initials = "".join(
            sub[0].lower()
            for w in cand_words
            if w.lower() not in {"of", "and", "for", "in", "the", "to"}
            for sub in w.split("-")
            if sub
        )
        if expanded_initials == abbr_low:
            return " ".join(cand_words)
    return None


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


def extract_glossary_candidates(
    segments: list[dict[str, Any]],
    user_glossary: dict[str, Any] | None = None,
    max_candidates: int = 45,
) -> dict[str, Any]:
    """Extract high-value domain compound terms and abbreviations across segments."""
    translatable_segs = [
        s for s in segments if s.get("unit_type") not in {"reference", "equation"}
    ]

    # 1. Detect Full Term (ABBR) definitions
    abbr_records: dict[str, dict[str, Any]] = {}
    abbr_paren_re = re.compile(r"([A-Za-z][A-Za-z0-9\-\s]{3,80}?)\s*\(([A-Z][A-Za-z0-9\-]{1,7}s?)\)")

    for seg in translatable_segs:
        txt = seg["source_text"]
        seg_id = seg["segment_id"]
        bucket = _role_bucket(seg["unit_type"], seg.get("section_title", ""))
        for m in abbr_paren_re.finditer(txt):
            before = m.group(1).strip()
            raw_abbr = m.group(2).strip()
            abbr = raw_abbr[:-1] if (raw_abbr.endswith("s") and len(raw_abbr) >= 3 and raw_abbr[:-1].isupper()) else raw_abbr
            if abbr in {"FIG", "FIGS", "EQ", "EQS", "TAB", "SEC", "REF", "II", "III", "IV", "VI", "VII", "VIII"}:
                continue
            expansion = _match_acronym_expansion(before, abbr)
            if not expansion:
                continue
            canon_exp = _canonicalize_phrase(expansion)
            if abbr not in abbr_records:
                zh_hint = BUILTIN_TERM_SUGGESTIONS.get(canon_exp, "")
                abbr_records[abbr] = {
                    "abbr": abbr,
                    "full_en": expansion,
                    "canonical_en": canon_exp,
                    "zh_suggested": zh_hint,
                    "first_seen_segment_id": seg_id,
                    "defined_in_segments": [seg_id],
                    "occurrence_segments": [],
                    "sections_present": set([bucket]),
                }
            else:
                if seg_id not in abbr_records[abbr]["defined_in_segments"]:
                    abbr_records[abbr]["defined_in_segments"].append(seg_id)
                abbr_records[abbr]["sections_present"].add(bucket)

    # Count total occurrences of each abbreviation across segments
    for abbr, rec in abbr_records.items():
        pat = re.compile(rf"\b{re.escape(abbr)}s?\b")
        for seg in translatable_segs:
            if pat.search(seg["source_text"]):
                rec["occurrence_segments"].append(seg["segment_id"])
                rec["sections_present"].add(_role_bucket(seg["unit_type"], seg.get("section_title", "")))
        rec["sections_present"] = sorted(rec["sections_present"])
        rec["total_segment_hits"] = len(rec["occurrence_segments"])

    # 2. Extract multi-word noun-phrase candidates (2-4 words) + built-in single/compound domain terms
    phrase_counts: Counter[str] = Counter()
    phrase_surface: dict[str, Counter[str]] = defaultdict(Counter)
    phrase_segs: dict[str, list[str]] = defaultdict(list)
    phrase_roles: dict[str, set[str]] = defaultdict(set)

    token_re = re.compile(r"[A-Za-z][A-Za-z\-]{1,28}")
    bad_endings = {
        "ed", "ing", "ly", "ive", "ous", "al",
    }
    valid_al_nouns = {
        "material", "potential", "signal", "terminal", "journal", "metal",
        "crystal", "chemical", "interval", "polynomial", "differential",
    }
    valid_ing_nouns = {
        "climbing", "coating", "coupling", "peeling", "manufacturing", "modeling",
        "modelling", "sensing", "damping", "loading", "charging", "switching",
        "bending", "stretching", "patterning", "etching", "bonding",
    }

    for seg in translatable_segs:
        txt = seg["source_text"]
        seg_id = seg["segment_id"]
        role = _role_bucket(seg["unit_type"], seg.get("section_title", ""))

        # Split by punctuation/clauses first so n-grams never cross clause boundaries
        clauses = re.split(r"[,.;:!?()\[\]\"“”]|(?:\s+[-–—]\s+)", txt)
        seen_in_seg: set[str] = set()
        for cl in clauses:
            words = token_re.findall(cl)
            n_w = len(words)
            for i in range(n_w):
                w_i_low = words[i].lower()
                if w_i_low in STOPWORDS or len(w_i_low) < 3:
                    continue
                # Check high-value single technical words if in BUILTIN_TERM_SUGGESTIONS or abbreviation expansion
                canon_1 = _singularize(w_i_low)
                if canon_1 in BUILTIN_TERM_SUGGESTIONS:
                    phrase_counts[canon_1] += 1
                    phrase_surface[canon_1][words[i]] += 1
                    phrase_roles[canon_1].add(role)
                    if canon_1 not in seen_in_seg:
                        phrase_segs[canon_1].append(seg_id)
                        seen_in_seg.add(canon_1)

                for span_len in (2, 3, 4):
                    if i + span_len > n_w:
                        break
                    chunk = words[i : i + span_len]
                    lows = [w.lower() for w in chunk]
                    if lows[0] in STOPWORDS or lows[-1] in STOPWORDS:
                        continue
                    if any(w in STOPWORDS and w not in {"of"} for w in lows[1:-1]):
                        continue
                    if any(len(w) < 3 for w in lows if w != "of"):
                        continue
                    last_sing = _singularize(lows[-1])
                    if last_sing.endswith("ly") or last_sing.endswith("ed"):
                        continue
                    if last_sing.endswith("ing") and last_sing not in valid_ing_nouns:
                        continue
                    if last_sing.endswith("al") and last_sing not in valid_al_nouns and span_len == 2:
                        continue

                    canon = _canonicalize_phrase(" ".join(chunk))
                    phrase_counts[canon] += 1
                    phrase_surface[canon][" ".join(chunk)] += 1
                    phrase_roles[canon].add(role)
                    if canon not in seen_in_seg:
                        phrase_segs[canon].append(seg_id)
                        seen_in_seg.add(canon)

    # 3. Merge user glossary if provided
    locked_map: dict[str, dict[str, Any]] = {}
    if user_glossary:
        raw_terms = user_glossary.get("terms") or user_glossary.get("locked_terms") or []
        if isinstance(user_glossary, list):
            raw_terms = user_glossary
        for item in raw_terms:
            if not isinstance(item, dict) or not item.get("en"):
                continue
            canon = _canonicalize_phrase(str(item["en"]))
            locked_map[canon] = dict(item)

    # Map canonical expansions to abbreviations
    exp_to_abbr: dict[str, str] = {
        rec["canonical_en"]: abbr for abbr, rec in abbr_records.items()
    }

    # Score & select top glossary candidates
    scored_candidates: list[tuple[float, str]] = []
    for canon, cnt in phrase_counts.items():
        roles = phrase_roles[canon]
        in_user = canon in locked_map
        in_builtin = canon in BUILTIN_TERM_SUGGESTIONS
        has_abbr = canon in exp_to_abbr
        if not (in_user or in_builtin or has_abbr):
            if cnt < 2 and not ("title" in roles or "abstract" in roles):
                continue
            if cnt < 2 and len(canon.split()) < 2:
                continue
        score = (
            cnt * 2.0
            + (12.0 if in_user else 0.0)
            + (6.0 if in_builtin else 0.0)
            + (7.0 if has_abbr else 0.0)
            + (3.0 if "title" in roles else 0.0)
            + (2.0 if "abstract" in roles else 0.0)
            + (2.0 if "caption_or_table" in roles else 0.0)
            + (2.0 if "conclusion" in roles else 0.0)
            + (1.2 if len(canon.split()) >= 2 else 0.0)
        )
        scored_candidates.append((score, canon))

    # Also ensure every user-glossary term is included even if 0 exact n-gram hits (check regex match)
    for canon, uitem in locked_map.items():
        if canon not in phrase_counts:
            scored_candidates.append((15.0, canon))

    scored_candidates.sort(key=lambda x: (-x[0], x[1]))

    terms_out: list[dict[str, Any]] = []
    seen_canons: set[str] = set()
    for score, canon in scored_candidates:
        if canon in seen_canons:
            continue
        if len(terms_out) >= max_candidates and canon not in locked_map:
            continue
        seen_canons.add(canon)

        uitem = locked_map.get(canon, {})
        best_surface = (
            uitem.get("en")
            or (phrase_surface[canon].most_common(1)[0][0] if phrase_surface[canon] else canon)
        )
        # Scan exact regex across segments for accurate segment coverage
        pat = _compile_term_regex(best_surface, canon)
        hit_segs: list[str] = []
        hit_roles: set[str] = set()
        total_occ = 0
        for seg in translatable_segs:
            matches = pat.findall(seg["source_text"])
            if matches:
                total_occ += len(matches)
                hit_segs.append(seg["segment_id"])
                hit_roles.add(_role_bucket(seg["unit_type"], seg.get("section_title", "")))

        abbr_val = uitem.get("abbr") or exp_to_abbr.get(canon)
        zh_locked = uitem.get("zh_locked") or uitem.get("zh") or ""
        zh_suggested = zh_locked or BUILTIN_TERM_SUGGESTIONS.get(canon, "")
        is_locked = bool(uitem.get("locked", bool(zh_locked)))

        terms_out.append(
            {
                "term_id": f"TERM-{len(terms_out) + 1:03d}",
                "en": best_surface.lower() if best_surface.islower() or not abbr_val else best_surface,
                "canonical_en": canon,
                "abbr": abbr_val,
                "zh_locked": zh_locked,
                "zh_suggested": zh_suggested,
                "allowed_variants": uitem.get("allowed_variants", []),
                "forbidden_zh": uitem.get("forbidden_zh", []),
                "locked": is_locked,
                "require_first_full_zh": bool(uitem.get("require_first_full_zh", bool(abbr_val))),
                "occurrences": total_occ,
                "segment_ids": hit_segs,
                "sections_present": sorted(hit_roles),
                "cross_section_span": len(hit_roles) >= 2,
                "notes": uitem.get("notes", ""),
            }
        )

    return {
        "glossary_version": "1.0",
        "total_terms": len(terms_out),
        "locked_term_count": sum(1 for t in terms_out if t["locked"]),
        "abbreviation_count": len(abbr_records),
        "terms": terms_out,
        "abbreviations": list(abbr_records.values()),
    }


def _compile_term_regex(surface: str, canonical: str) -> re.Pattern[str]:
    """Compile case-insensitive singular/plural word-boundary regex for an English term."""
    words = canonical.split()
    if not words:
        return re.compile(re.escape(surface), re.IGNORECASE)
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
# Format Parsers: Markdown, Plain Text, LaTeX, JATS XML, JSON, and PDF
# ---------------------------------------------------------------------------

@dataclass
class RawUnit:
    unit_type: str  # title, abstract, heading, paragraph, caption, table, equation, reference
    section_title: str
    locator: str
    text: str


def parse_markdown_or_text(path: Path) -> tuple[list[RawUnit], list[dict[str, Any]], str]:
    """Parse `.md` or `.txt` scientific manuscript into ordered RawUnits."""
    raw_content = path.read_text(encoding="utf-8-sig")
    lines = raw_content.splitlines()
    units: list[RawUnit] = []
    current_section = "Front Matter"
    title_seen = False
    in_references = False

    i = 0
    n = len(lines)
    while i < n:
        stripped = lines[i].strip()
        line_no = i + 1
        if not stripped:
            i += 1
            continue

        # Skip pure horizontal rules or HTML comments
        if re.match(r"^(?:---+|\*\*\*+|___+|<!--.*-->)$", stripped):
            i += 1
            continue

        # Display math block $$ ... $$
        if stripped.startswith("$$"):
            start_l = line_no
            buf = [stripped]
            if not (stripped.endswith("$$") and len(stripped) > 4):
                i += 1
                while i < n:
                    buf.append(lines[i].strip())
                    if lines[i].strip().endswith("$$"):
                        break
                    i += 1
            end_l = i + 1
            eq_txt, _ = clean_scientific_text(" ".join(buf))
            units.append(
                RawUnit(
                    unit_type="equation",
                    section_title=current_section,
                    locator=f"line:{start_l}-{end_l}",
                    text=eq_txt,
                )
            )
            i += 1
            continue

        # Markdown pipe table block
        if stripped.startswith("|") and stripped.endswith("|"):
            start_l = line_no
            tbuf = [stripped]
            i += 1
            while i < n and lines[i].strip().startswith("|"):
                tbuf.append(lines[i].strip())
                i += 1
            end_l = i
            units.append(
                RawUnit(
                    unit_type="table",
                    section_title=current_section,
                    locator=f"line:{start_l}-{end_l}",
                    text="\n".join(tbuf),
                )
            )
            continue

        # ATX Markdown heading (#, ##, ###)
        m_atx = re.match(r"^(#{1,6})\s+(.+)$", stripped)
        if m_atx:
            level = len(m_atx.group(1))
            htxt, _ = clean_scientific_text(m_atx.group(2))
            if level == 1 and not title_seen:
                title_seen = True
                current_section = "Title"
                units.append(RawUnit("title", "Title", f"line:{line_no}", htxt))
            else:
                current_section = htxt
                if REF_HEADING_RE.match(htxt):
                    in_references = True
                elif in_references and POST_REF_HEADING_RE.match(htxt):
                    in_references = False
                units.append(RawUnit("heading", current_section, f"line:{line_no}", htxt))
            i += 1
            continue

        # Plain-text section heading
        if len(stripped) <= 110 and SECTION_HEADING_RE.match(stripped) and not stripped.endswith("."):
            htxt, _ = clean_scientific_text(stripped)
            current_section = htxt
            if REF_HEADING_RE.match(htxt):
                in_references = True
            elif in_references and POST_REF_HEADING_RE.match(htxt):
                in_references = False
            units.append(RawUnit("heading", current_section, f"line:{line_no}", htxt))
            i += 1
            continue

        # Collect contiguous paragraph / reference block
        start_l = line_no
        pbuf = [stripped]
        i += 1
        while i < n:
            nxt = lines[i].strip()
            if not nxt:
                break
            if nxt.startswith(("#", "$$", "|")) or re.match(r"^(?:---+|\*\*\*+)$", nxt):
                break
            if in_references and REF_ITEM_RE.match(nxt):
                break
            if len(nxt) <= 110 and SECTION_HEADING_RE.match(nxt) and not nxt.endswith("."):
                break
            if CAPTION_START_RE.match(nxt):
                break
            pbuf.append(nxt)
            i += 1
        end_l = i
        joined, _ = join_wrapped_lines(pbuf)
        cleaned, _ = clean_scientific_text(joined)
        if not cleaned:
            continue

        loc = f"line:{start_l}" if start_l == end_l else f"line:{start_l}-{end_l}"
        if not title_seen and start_l <= 5 and len(cleaned) <= 220 and not CAPTION_START_RE.match(cleaned):
            title_seen = True
            units.append(RawUnit("title", "Title", loc, cleaned))
        elif in_references or REF_ITEM_RE.match(cleaned):
            units.append(RawUnit("reference", current_section, loc, cleaned))
        elif CAPTION_START_RE.match(cleaned):
            units.append(RawUnit("caption", current_section, loc, cleaned))
        elif EQ_TRAILING_NUM_RE.search(cleaned) and len(cleaned) <= 180 and any(c in cleaned for c in "=$\\±×/"):
            units.append(RawUnit("equation", current_section, loc, cleaned))
        elif "abstract" in current_section.lower() or cleaned.lower().startswith("abstract:") or cleaned.lower().startswith("**abstract"):
            units.append(RawUnit("abstract", "Abstract", loc, cleaned))
        else:
            units.append(RawUnit("paragraph", current_section, loc, cleaned))

    return units, [], "plain_text_parser"


def parse_latex(path: Path) -> tuple[list[RawUnit], list[dict[str, Any]], str]:
    """Parse `.tex` manuscript into ordered RawUnits."""
    raw = path.read_text(encoding="utf-8-sig")
    # Strip pure comment lines while keeping line indices approximate
    cleaned_lines: list[tuple[int, str]] = []
    for idx, line in enumerate(raw.splitlines(), start=1):
        # Remove unescaped % comments
        no_comment = re.sub(r"(?<!\\)%.*$", "", line).strip()
        cleaned_lines.append((idx, no_comment))

    units: list[RawUnit] = []
    current_section = "Front Matter"
    in_abstract = False
    in_references = False
    in_eq = False
    buf: list[str] = []
    buf_start = 1

    def flush_paragraph(end_line: int) -> None:
        nonlocal buf
        if not buf:
            return
        txt = " ".join(buf).strip()
        buf = []
        if not txt:
            return
        loc = f"tex:L{buf_start}-L{end_line}"
        utype = "abstract" if in_abstract else ("reference" if in_references else "paragraph")
        units.append(RawUnit(utype, "Abstract" if in_abstract else current_section, loc, txt))

    sec_re = re.compile(r"\\(?:sub)*section\*?\{([^}]+)\}")
    title_re = re.compile(r"\\title\{([^}]+)\}")
    cap_re = re.compile(r"\\caption\{(.+)\}$")

    for lno, line in cleaned_lines:
        if not line:
            flush_paragraph(lno)
            continue
        if line.startswith(("\\documentclass", "\\usepackage", "\\maketitle", "\\bibliographystyle")):
            continue
        m_title = title_re.search(line)
        if m_title:
            flush_paragraph(lno)
            units.append(RawUnit("title", "Title", f"tex:L{lno}", m_title.group(1).strip()))
            continue
        if "\\begin{abstract}" in line:
            flush_paragraph(lno)
            in_abstract = True
            rest = line.split("\\begin{abstract}", 1)[1].strip()
            if rest:
                buf_start = lno
                buf.append(rest)
            continue
        if "\\end{abstract}" in line:
            before = line.split("\\end{abstract}", 1)[0].strip()
            if before:
                if not buf:
                    buf_start = lno
                buf.append(before)
            flush_paragraph(lno)
            in_abstract = False
            continue
        if any(k in line for k in ("\\begin{equation", "\\begin{align", "\\begin{gather")):
            flush_paragraph(lno)
            in_eq = True
            buf_start = lno
            buf = [line]
            if any(k in line for k in ("\\end{equation", "\\end{align", "\\end{gather")):
                units.append(RawUnit("equation", current_section, f"tex:L{lno}", " ".join(buf)))
                buf = []
                in_eq = False
            continue
        if in_eq:
            buf.append(line)
            if any(k in line for k in ("\\end{equation", "\\end{align", "\\end{gather")):
                units.append(RawUnit("equation", current_section, f"tex:L{buf_start}-L{lno}", " ".join(buf)))
                buf = []
                in_eq = False
            continue
        if "\\begin{thebibliography}" in line:
            flush_paragraph(lno)
            in_references = True
            current_section = "References"
            units.append(RawUnit("heading", "References", f"tex:L{lno}", "References"))
            continue
        if "\\end{thebibliography}" in line:
            flush_paragraph(lno)
            in_references = False
            continue
        if line.startswith("\\bibitem"):
            flush_paragraph(lno)
            buf_start = lno
            buf = [line]
            continue
        m_sec = sec_re.search(line)
        if m_sec:
            flush_paragraph(lno)
            current_section = m_sec.group(1).strip()
            in_references = bool(REF_HEADING_RE.match(current_section))
            units.append(RawUnit("heading", current_section, f"tex:L{lno}", current_section))
            continue
        m_cap = cap_re.search(line)
        if m_cap:
            flush_paragraph(lno)
            units.append(RawUnit("caption", current_section, f"tex:L{lno}", m_cap.group(1).strip()))
            continue
        if line.startswith(("\\begin{figure", "\\end{figure", "\\begin{table", "\\end{table", "\\centering", "\\includegraphics", "\\label{")):
            continue
        if not buf:
            buf_start = lno
        buf.append(line)

    flush_paragraph(len(cleaned_lines))
    return units, [], "latex_parser"


def _local_tag(elem: ET.Element) -> str:
    return elem.tag.split("}", 1)[-1] if "}" in elem.tag else elem.tag


def _elem_text(elem: ET.Element) -> str:
    txt = " ".join("".join(elem.itertext()).split())
    cleaned, _ = clean_scientific_text(txt)
    return cleaned


def parse_jats_xml(path: Path) -> tuple[list[RawUnit], list[dict[str, Any]], str]:
    """Parse JATS `.xml` / `.nxml` scientific article preserving paragraph/element IDs."""
    tree = ET.parse(path)
    root = tree.getroot()
    units: list[RawUnit] = []

    # 1. Article title
    for el in root.iter():
        if _local_tag(el) == "article-title":
            t = _elem_text(el)
            if t:
                units.append(RawUnit("title", "Title", f"jats:article-title#{el.attrib.get('id', 'title-1')}", t))
                break

    # 2. Abstract paragraphs
    abs_idx = 0
    for el in root.iter():
        if _local_tag(el) == "abstract":
            p_children = [c for c in el.iter() if _local_tag(c) == "p"]
            if p_children:
                for p in p_children:
                    abs_idx += 1
                    pid = p.attrib.get("id", f"abs-p{abs_idx}")
                    txt = _elem_text(p)
                    if txt:
                        units.append(RawUnit("abstract", "Abstract", f"jats:p#{pid}", txt))
            else:
                txt = _elem_text(el)
                if txt:
                    units.append(RawUnit("abstract", "Abstract", "jats:abstract#1", txt))

    # 3. Body sections
    p_counter = 0

    def walk_sec(sec_el: ET.Element, parent_title: str) -> None:
        nonlocal p_counter
        sec_id = sec_el.attrib.get("id", "")
        sec_title = parent_title
        for child in list(sec_el):
            ctag = _local_tag(child)
            if ctag == "title":
                t = _elem_text(child)
                if t:
                    sec_title = t
                    loc = f"jats:sec#{sec_id}/title" if sec_id else f"jats:title#{t[:24]}"
                    units.append(RawUnit("heading", sec_title, loc, t))
            elif ctag == "p":
                p_counter += 1
                pid = child.attrib.get("id", f"p{p_counter}")
                t = _elem_text(child)
                if t:
                    units.append(RawUnit("paragraph", sec_title, f"jats:p#{pid}", t))
            elif ctag in {"fig", "table-wrap"}:
                fid = child.attrib.get("id", f"{ctag}-{p_counter}")
                t = _elem_text(child)
                if t:
                    ut = "caption" if ctag == "fig" else "table"
                    units.append(RawUnit(ut, sec_title, f"jats:{ctag}#{fid}", t))
            elif ctag == "disp-formula":
                eq_id = child.attrib.get("id", f"eq-{p_counter}")
                t = _elem_text(child)
                if t:
                    units.append(RawUnit("equation", sec_title, f"jats:disp-formula#{eq_id}", t))
            elif ctag == "sec":
                walk_sec(child, sec_title)

    for el in root.iter():
        if _local_tag(el) == "body":
            for child in list(el):
                ctag = _local_tag(child)
                if ctag == "sec":
                    walk_sec(child, "Body")
                elif ctag == "p":
                    p_counter += 1
                    pid = child.attrib.get("id", f"p{p_counter}")
                    t = _elem_text(child)
                    if t:
                        units.append(RawUnit("paragraph", "Body", f"jats:p#{pid}", t))

    # 4. Back references
    ref_idx = 0
    for el in root.iter():
        if _local_tag(el) == "ref-list":
            units.append(RawUnit("heading", "References", "jats:ref-list", "References"))
            for ref in el.iter():
                if _local_tag(ref) == "ref":
                    ref_idx += 1
                    rid = ref.attrib.get("id", f"ref-{ref_idx}")
                    t = _elem_text(ref)
                    if t:
                        units.append(RawUnit("reference", "References", f"jats:ref#{rid}", t))
            break

    return units, [], "jats_xml_parser"


def parse_json_input(path: Path) -> tuple[list[RawUnit], list[dict[str, Any]], str]:
    """Parse structured `.json` paper representation into RawUnits."""
    data = json.loads(path.read_text(encoding="utf-8-sig"))
    units: list[RawUnit] = []
    boundaries: list[dict[str, Any]] = []

    if isinstance(data, dict):
        boundaries = list(data.get("boundaries_and_uncertainty", []))
        meta = data.get("metadata", {})
        if isinstance(meta, dict) and meta.get("title"):
            units.append(RawUnit("title", "Title", "json:metadata.title", str(meta["title"])))
        if isinstance(data.get("title"), str) and data["title"].strip():
            units.append(RawUnit("title", "Title", "json:title", data["title"].strip()))
        if isinstance(data.get("abstract"), str) and data["abstract"].strip():
            units.append(RawUnit("abstract", "Abstract", "json:abstract", data["abstract"].strip()))

        raw_list = data.get("segments") or data.get("paragraphs") or data.get("items") or []
        for idx, item in enumerate(raw_list, start=1):
            if isinstance(item, str):
                units.append(RawUnit("paragraph", "Body", f"json:item[{idx}]", item.strip()))
            elif isinstance(item, dict):
                txt = str(item.get("source_text") or item.get("text") or item.get("content") or "").strip()
                if not txt:
                    continue
                ut = str(item.get("unit_type") or item.get("role") or "paragraph")
                sec = str(item.get("section_title") or item.get("section") or "Body")
                loc = str(item.get("locator") or f"p.{item.get('pdf_page', '?')}#{item.get('id', idx)}")
                units.append(RawUnit(ut, sec, loc, txt))
    elif isinstance(data, list):
        for idx, item in enumerate(data, start=1):
            if isinstance(item, str) and item.strip():
                units.append(RawUnit("paragraph", "Body", f"json:[{idx}]", item.strip()))
            elif isinstance(item, dict):
                txt = str(item.get("source_text") or item.get("text") or "").strip()
                if txt:
                    units.append(
                        RawUnit(
                            str(item.get("unit_type", "paragraph")),
                            str(item.get("section_title", "Body")),
                            str(item.get("locator", f"json:[{idx}]")),
                            txt,
                        )
                    )
    return units, boundaries, "json_parser"


# ---------------------------------------------------------------------------
# Adaptive Double-Column PDF Extraction (`fitz` preferred -> `pypdf` fallback)
# ---------------------------------------------------------------------------

@dataclass
class _PdfSpan:
    x0: float
    y0: float
    x1: float
    y1: float
    font_size: float
    is_bold: bool
    is_rotated: bool
    text: str


@dataclass
class _PdfLine:
    x0: float
    y0: float
    x1: float
    y1: float
    font_size: float
    is_bold: bool
    is_rotated: bool
    text: str


def _mult_mat(m1: list[float], m2: list[float]) -> list[float]:
    a1, b1, c1, d1, e1, f1 = m1
    a2, b2, c2, d2, e2, f2 = m2
    return [
        a1 * a2 + b1 * c2,
        a1 * b2 + b1 * d2,
        c1 * a2 + d1 * c2,
        c1 * b2 + d1 * d2,
        e1 * a2 + f1 * c2 + e2,
        e1 * b2 + f1 * d2 + f2,
    ]


def _est_width(text: str, fs: float) -> float:
    w = 0.0
    for ch in text:
        if "\u4e00" <= ch <= "\u9fff":
            w += fs * 0.92
        elif ch in "il.,:;!'|()[] ":
            w += fs * 0.25
        elif ch in "mwMW@#":
            w += fs * 0.65
        else:
            w += fs * 0.40
    return max(w, fs * 0.25)


def _extract_pdf_page_fitz(page: Any) -> tuple[list[_PdfSpan], int]:
    spans: list[_PdfSpan] = []
    img_count = 0
    data = page.get_text("dict")
    for block in data.get("blocks", []):
        if block.get("type") == 1:
            img_count += 1
            continue
        if block.get("type") != 0:
            continue
        for line in block.get("lines", []):
            ldir = line.get("dir", (1.0, 0.0))
            is_rot = abs(float(ldir[1])) > 0.25
            for sp in line.get("spans", []):
                txt = sp.get("text", "")
                if not txt or not txt.strip():
                    continue
                bbox = sp.get("bbox", [0, 0, 0, 0])
                flags = int(sp.get("flags", 0))
                fn = str(sp.get("font", "")).lower()
                spans.append(
                    _PdfSpan(
                        x0=float(bbox[0]),
                        y0=float(bbox[1]),
                        x1=float(bbox[2]),
                        y1=float(bbox[3]),
                        font_size=round(float(sp.get("size", 10.0)), 2),
                        is_bold=bool(flags & 16) or ("bold" in fn),
                        is_rotated=is_rot,
                        text=txt,
                    )
                )
    return spans, img_count


def _extract_pdf_page_pypdf(page: Any, pw: float, ph: float) -> tuple[list[_PdfSpan], int]:
    spans: list[_PdfSpan] = []
    last_pos: dict[str, Any] = {"x1": 0.0, "y_pdf": ph, "fs": 10.0, "rot": False}
    acc_len = 0

    def visitor(text: str, cm: list[float], tm: list[float], font_dict: Any, font_size: float) -> None:
        nonlocal acc_len
        if not text:
            return
        stripped = text.strip("\r\n")
        if not stripped:
            return
        fn = ""
        if font_dict:
            try:
                fn = str(font_dict.get("/BaseFont", ""))
            except Exception:
                fn = ""

        is_origin = (
            abs(tm[4]) < 1e-6
            and abs(tm[5]) < 1e-6
            and abs(cm[4]) < 1e-6
            and abs(cm[5]) < 1e-6
            and abs(tm[0] - 1.0) < 1e-6
            and abs(tm[1]) < 1e-6
        )
        if is_origin:
            if ("\n" in stripped and len(stripped) > 80) or (
                acc_len > 150 and len(stripped) >= acc_len * 0.6
            ):
                return
            x0 = float(last_pos["x1"])
            y_pdf = float(last_pos["y_pdf"])
            eff_fs = float(last_pos["fs"])
            is_rot = bool(last_pos["rot"])
        else:
            mat = _mult_mat(tm, cm)
            eff_fs = round(abs(font_size * math.hypot(mat[2], mat[3])), 2)
            if eff_fs < 1.5:
                eff_fs = float(last_pos["fs"])
            x0 = float(mat[4])
            y_pdf = float(mat[5])
            is_rot = abs(mat[1]) > 0.25 or abs(mat[2]) > 0.25

        chunk = stripped.replace("\n", " ")
        if not chunk.strip():
            return
        ew = _est_width(chunk, eff_fs)
        y_top = ph - y_pdf
        y0 = y_top - eff_fs * 0.85
        y1 = max(y0 + 1.0, y_top + eff_fs * 0.2)
        x1 = min(pw, x0 + ew)
        lfn = fn.lower()
        is_bold = any(k in lfn for k in ("bold", "black", "heavy", "medi", ".b"))

        spans.append(_PdfSpan(x0, y0, x1, y1, eff_fs, is_bold, is_rot, chunk))
        acc_len += len(chunk)
        last_pos["x1"] = x1
        last_pos["y_pdf"] = y_pdf
        last_pos["fs"] = eff_fs
        last_pos["rot"] = is_rot

    page.extract_text(visitor_text=visitor)
    img_cnt = 0
    try:
        contents = page.get_contents()
        if contents is not None:
            img_cnt = len(re.findall(rb"/[A-Za-z0-9_.\-]+\s+Do", contents.get_data()))
    except Exception:
        img_cnt = 0
    return spans, img_cnt


def _estimate_gutter(spans: list[_PdfSpan], pw: float) -> float | None:
    left = [s.x0 for s in spans if not s.is_rotated and s.x0 < pw * 0.26 and len(s.text.strip()) >= 4]
    right = [s.x0 for s in spans if not s.is_rotated and pw * 0.45 <= s.x0 <= pw * 0.64 and len(s.text.strip()) >= 4]
    if len(left) >= 6 and len(right) >= 6:
        right_edge = min(statistics.median(right), sorted(right)[max(0, len(right) // 6)])
        return right_edge - 8.0
    return None


def _spans_to_lines(spans: list[_PdfSpan], pw: float) -> tuple[list[_PdfLine], float | None]:
    if not spans:
        return [], None
    fs_vals = [s.font_size for s in spans if 5.0 <= s.font_size <= 16.0 and not s.is_rotated]
    med_fs = statistics.median(fs_vals) if fs_vals else 10.0
    y_tol = max(3.0, med_fs * 0.38)
    x_gap_split = max(14.0, med_fs * 1.45)
    gutter_x = _estimate_gutter(spans, pw)

    ordered = sorted(spans, key=lambda s: (round((s.y0 + s.y1) * 0.5 / y_tol), s.x0))
    y_bands: list[list[_PdfSpan]] = []
    for sp in ordered:
        if sp.is_rotated:
            continue
        ym = 0.5 * (sp.y0 + sp.y1)
        placed = False
        for band in reversed(y_bands[-5:]):
            band_ym = statistics.mean(0.5 * (b.y0 + b.y1) for b in band)
            if abs(ym - band_ym) <= y_tol:
                band.append(sp)
                placed = True
                break
        if not placed:
            y_bands.append([sp])

    lines: list[_PdfLine] = []
    for band in y_bands:
        band.sort(key=lambda s: s.x0)
        groups: list[list[_PdfSpan]] = [[band[0]]]
        for sp in band[1:]:
            prev = groups[-1][-1]
            grp_x0 = groups[-1][0].x0
            crosses = (
                gutter_x is not None
                and grp_x0 < gutter_x - 18.0
                and sp.x0 >= gutter_x - 2.0
                and sp.font_size < med_fs * 1.35
                and groups[-1][0].font_size < med_fs * 1.35
            )
            prev_is_sub = sp.font_size <= groups[-1][0].font_size * 0.85
            if crosses or (sp.x0 - prev.x1 > x_gap_split) or (sp.x0 < grp_x0 - 5.0 and not prev_is_sub):
                groups.append([sp])
            else:
                groups[-1].append(sp)

        for grp in groups:
            normal_fs = max(s.font_size for s in grp)
            ym_list = [0.5 * (s.y0 + s.y1) for s in grp if s.font_size >= normal_fs * 0.82]
            base_ym = statistics.mean(ym_list) if ym_list else 0.5 * (grp[0].y0 + grp[0].y1)
            parts: list[str] = []
            for idx, sp in enumerate(grp):
                chunk = sp.text
                if not chunk:
                    continue
                if idx > 0:
                    prev = grp[idx - 1]
                    gap = sp.x0 - prev.x1
                    dy = 0.5 * (sp.y0 + sp.y1) - base_ym
                    is_small = sp.font_size <= normal_fs * 0.78 and len(chunk.strip()) <= 8
                    if is_small and dy > normal_fs * 0.14 and abs(gap) < normal_fs * 0.8:
                        parts.append(f"_{{{chunk.strip()}}}")
                        continue
                    if is_small and dy < -normal_fs * 0.14 and abs(gap) < normal_fs * 0.8:
                        parts.append(f"^{{{chunk.strip()}}}")
                        continue
                    if gap > max(1.2, sp.font_size * 0.15) and not (parts and parts[-1].endswith(" ")) and not chunk.startswith((" ", ",", ".", ";", ":", ")", "]")):
                        parts.append(" ")
                parts.append(chunk)
            raw_txt = "".join(parts).strip()
            cleaned, _ = clean_scientific_text(raw_txt)
            if not cleaned:
                continue
            lines.append(
                _PdfLine(
                    x0=round(min(s.x0 for s in grp), 1),
                    y0=round(min(s.y0 for s in grp), 1),
                    x1=round(max(s.x1 for s in grp), 1),
                    y1=round(max(s.y1 for s in grp), 1),
                    font_size=round(statistics.median(s.font_size for s in grp), 2),
                    is_bold=any(s.is_bold for s in grp) and sum(len(s.text) for s in grp if s.is_bold) >= 0.5 * len(raw_txt),
                    is_rotated=False,
                    text=cleaned,
                )
            )
    lines.sort(key=lambda l: (round(l.y0, 1), l.x0))
    return lines, gutter_x


def _order_page_lines(lines: list[_PdfLine], gutter_x: float | None, pw: float) -> list[tuple[str, _PdfLine]]:
    """Reconstruct reading order on single- or double-column page using XY-cut bands."""
    if not lines:
        return []
    if gutter_x is None:
        return [("col.1", ln) for ln in sorted(lines, key=lambda l: (l.y0, l.x0))]

    # Partition into full-width spanning lines vs column lines across vertical bands
    ordered: list[tuple[str, _PdfLine]] = []
    col_buf_left: list[_PdfLine] = []
    col_buf_right: list[_PdfLine] = []

    def flush_cols() -> None:
        col_buf_left.sort(key=lambda l: (l.y0, l.x0))
        col_buf_right.sort(key=lambda l: (l.y0, l.x0))
        for ln in col_buf_left:
            ordered.append(("col.1", ln))
        for ln in col_buf_right:
            ordered.append(("col.2", ln))
        col_buf_left.clear()
        col_buf_right.clear()

    for ln in sorted(lines, key=lambda l: (l.y0, l.x0)):
        spans_both = ln.x0 < gutter_x - 25.0 and ln.x1 > gutter_x + 35.0 and (ln.x1 - ln.x0) > pw * 0.52
        if spans_both:
            flush_cols()
            ordered.append(("span", ln))
        elif ln.x0 < gutter_x - 4.0:
            col_buf_left.append(ln)
        else:
            col_buf_right.append(ln)
    flush_cols()
    return ordered


def parse_pdf_document(path: Path) -> tuple[list[RawUnit], list[dict[str, Any]], str]:
    """Parse real scientific `.pdf` into ordered RawUnits using `fitz` or `pypdf`."""
    has_fitz = importlib.util.find_spec("fitz") is not None
    has_pypdf = importlib.util.find_spec("pypdf") is not None

    if not has_fitz and not has_pypdf:
        return (
            [],
            [
                {
                    "issue": "missing_pdf_backend",
                    "severity": "high",
                    "detail": "Neither `fitz` (PyMuPDF) nor `pypdf` is installed in the current Python runtime.",
                }
            ],
            "none",
        )

    boundaries: list[dict[str, Any]] = []
    pages_lines: list[list[_PdfLine]] = []
    pages_gutters: list[float | None] = []
    pages_dims: list[tuple[float, float]] = []
    backend_used = "fitz" if has_fitz else "pypdf"

    if has_fitz:
        try:
            import fitz  # type: ignore

            doc = fitz.open(str(path))
            if doc.needs_pass and not doc.authenticate(""):
                return (
                    [],
                    [
                        {
                            "issue": "encrypted_pdf",
                            "severity": "high",
                            "detail": f"PDF '{path.name}' is password-encrypted and cannot be unlocked with empty password.",
                        }
                    ],
                    "fitz",
                )
            for pno in range(len(doc)):
                page = doc[pno]
                pw, ph = float(page.rect.width), float(page.rect.height)
                spans, img_cnt = _extract_pdf_page_fitz(page)
                lines, gx = _spans_to_lines(spans, pw)
                if sum(len(l.text) for l in lines) < 40 and img_cnt > 0:
                    boundaries.append(
                        {
                            "issue": "scanned_or_no_text_layer_page",
                            "severity": "high",
                            "locator": f"p.{pno + 1}",
                            "detail": f"Page {pno + 1} has <40 text characters but {img_cnt} image object(s); text layer missing.",
                        }
                    )
                pages_lines.append(lines)
                pages_gutters.append(gx)
                pages_dims.append((pw, ph))
        except Exception as exc:
            return (
                [],
                [
                    {
                        "issue": "pdf_read_failure",
                        "severity": "high",
                        "detail": f"PyMuPDF (fitz) failed to read PDF '{path.name}': {exc}",
                    }
                ],
                "fitz",
            )
    else:
        import pypdf  # type: ignore

        try:
            reader = pypdf.PdfReader(str(path))
            if reader.is_encrypted:
                try:
                    res = reader.decrypt("")
                    if res == 0:
                        raise RuntimeError("Empty password rejected")
                except Exception as exc:
                    return (
                        [],
                        [
                            {
                                "issue": "encrypted_pdf",
                                "severity": "high",
                                "detail": f"PDF '{path.name}' is encrypted and could not be decrypted: {exc}",
                            }
                        ],
                        "pypdf",
                    )
            for pno, page in enumerate(reader.pages):
                mb = page.mediabox
                pw, ph = float(mb.width), float(mb.height)
                spans, img_cnt = _extract_pdf_page_pypdf(page, pw, ph)
                lines, gx = _spans_to_lines(spans, pw)
                if sum(len(l.text) for l in lines) < 40 and img_cnt > 0:
                    boundaries.append(
                        {
                            "issue": "scanned_or_no_text_layer_page",
                            "severity": "high",
                            "locator": f"p.{pno + 1}",
                            "detail": f"Page {pno + 1} has <40 text characters alongside drawn image operators.",
                        }
                    )
                pages_lines.append(lines)
                pages_gutters.append(gx)
                pages_dims.append((pw, ph))
        except Exception as exc:
            return (
                [],
                [
                    {
                        "issue": "pdf_read_failure",
                        "severity": "high",
                        "detail": f"Failed to read PDF '{path.name}': {type(exc).__name__}: {exc}",
                    }
                ],
                "pypdf",
            )

    # Filter repeating running headers & footers across pages
    n_pages = len(pages_lines)
    hf_counts: Counter[str] = Counter()
    for pno, plines in enumerate(pages_lines):
        _, ph = pages_dims[pno]
        for ln in plines:
            if ln.y0 < ph * 0.09 or ln.y1 > ph * 0.91:
                norm = re.sub(r"\d+", "#", ln.text.strip().lower())
                if len(norm) >= 4:
                    hf_counts[norm] += 1

    # Estimate global body median font size
    all_fs = [ln.font_size for pl in pages_lines for ln in pl if 6.0 <= ln.font_size <= 14.0]
    body_fs = statistics.median(all_fs) if all_fs else 9.5

    # Group ordered lines into paragraphs, headings, captions, equations, references
    units: list[RawUnit] = []
    current_section = "Front Matter"
    title_captured = False
    in_references = False
    in_abstract = False

    for pno, plines in enumerate(pages_lines):
        pw, ph = pages_dims[pno]
        filtered: list[_PdfLine] = []
        for ln in plines:
            t_low = ln.text.strip().lower()
            if any(w in t_low for w in ("downloaded from http", "authorized licensed use limited to")):
                continue
            if ln.y0 < ph * 0.09 or ln.y1 > ph * 0.91:
                norm = re.sub(r"\d+", "#", t_low)
                if (n_pages >= 3 and hf_counts[norm] >= 2) or re.match(r"^(?:page\s+)?\d{1,4}$", t_low):
                    continue
            filtered.append(ln)

        ordered = _order_page_lines(filtered, pages_gutters[pno], pw)

        # Capture paper title on page 1 from largest font span/lines near top
        idx = 0
        if pno == 0 and not title_captured and ordered:
            max_p1_fs = max(ln.font_size for _, ln in ordered[:18])
            if max_p1_fs >= body_fs * 1.25:
                t_lines: list[str] = []
                while idx < min(len(ordered), 12):
                    _, ln = ordered[idx]
                    if ln.font_size >= max_p1_fs * 0.86:
                        t_lines.append(ln.text)
                        idx += 1
                    elif t_lines:
                        break
                    else:
                        idx += 1
                if t_lines:
                    title_txt, _ = join_wrapped_lines(t_lines)
                    units.append(RawUnit("title", "Title", "p.1 span", title_txt))
                    title_captured = True

        buf_lines: list[_PdfLine] = []
        buf_col = "col.1"

        def flush_buf() -> None:
            nonlocal buf_lines, in_abstract
            if not buf_lines:
                return
            joined, _ = join_wrapped_lines([b.text for b in buf_lines])
            loc = f"p.{pno + 1} {buf_col}"
            buf_lines = []
            if not joined:
                return
            if in_references or REF_ITEM_RE.match(joined):
                units.append(RawUnit("reference", current_section, loc, joined))
            elif CAPTION_START_RE.match(joined):
                units.append(RawUnit("caption", current_section, loc, joined))
            elif EQ_TRAILING_NUM_RE.search(joined) and len(joined) <= 170 and any(c in joined for c in "=−+±×/αβγεθσπ∑∫"):
                units.append(RawUnit("equation", current_section, loc, joined))
            elif in_abstract or joined.lower().startswith("abstract"):
                units.append(RawUnit("abstract", "Abstract", loc, joined))
            else:
                units.append(RawUnit("paragraph", current_section, loc, joined))

        while idx < len(ordered):
            col_tag, ln = ordered[idx]
            txt = ln.text.strip()
            idx += 1
            if not txt:
                continue

            is_heading = (
                len(txt) <= 95
                and not txt.endswith((".", ",", ";"))
                and SECTION_HEADING_RE.match(txt) is not None
                and (ln.is_bold or ln.font_size >= body_fs * 1.03 or re.match(r"^(?:[IVXLCDM]+|\d+(?:\.\d+)*)\.?\s+[A-Z]", txt))
            )
            if is_heading:
                flush_buf()
                current_section = txt
                in_abstract = "abstract" in txt.lower()
                if REF_HEADING_RE.match(txt):
                    in_references = True
                elif in_references and POST_REF_HEADING_RE.match(txt):
                    in_references = False
                units.append(RawUnit("heading", current_section, f"p.{pno + 1} {col_tag}", txt))
                continue

            # Inline "Abstract—..." or "Abstract: ..."
            if re.match(r"^Abstract\s*[—–\-:]\s*\S", txt, re.IGNORECASE):
                flush_buf()
                current_section = "Abstract"
                in_abstract = True
                buf_col = col_tag
                buf_lines = [ln]
                continue

            if in_abstract and re.match(r"^(?:Index\s+Terms|Keywords?)\s*[—–\-:]", txt, re.IGNORECASE):
                flush_buf()
                in_abstract = False
                current_section = "Keywords"
                buf_col = col_tag
                buf_lines = [ln]
                continue

            if CAPTION_START_RE.match(txt):
                flush_buf()
                cap_buf = [ln]
                while idx < len(ordered):
                    nxt_col, nxt_ln = ordered[idx]
                    if nxt_col != col_tag:
                        break
                    dy = nxt_ln.y0 - cap_buf[-1].y1
                    if dy > body_fs * 0.9 or SECTION_HEADING_RE.match(nxt_ln.text) or CAPTION_START_RE.match(nxt_ln.text):
                        break
                    if abs(nxt_ln.font_size - ln.font_size) > 1.2:
                        break
                    cap_buf.append(nxt_ln)
                    idx += 1
                cap_txt, _ = join_wrapped_lines([c.text for c in cap_buf])
                units.append(RawUnit("caption", current_section, f"p.{pno + 1} {col_tag}", cap_txt))
                continue

            if in_references and REF_ITEM_RE.match(txt):
                flush_buf()
                buf_col = col_tag
                buf_lines = [ln]
                continue

            # Standalone numbered equation line
            if EQ_TRAILING_NUM_RE.search(txt) and len(txt) <= 130 and any(c in txt for c in "=−+±×/αβγεθσπ∑∫"):
                if not buf_lines or (ln.y0 - buf_lines[-1].y1) > body_fs * 0.55:
                    flush_buf()
                    units.append(RawUnit("equation", current_section, f"p.{pno + 1} {col_tag}", txt))
                    continue

            # Paragraph break heuristic: column switch, large vertical gap, or indentation after sentence end
            if buf_lines:
                prev = buf_lines[-1]
                dy = ln.y0 - prev.y1
                indented = (ln.x0 - buf_lines[0].x0) >= body_fs * 0.75 and prev.text.rstrip().endswith((".", "!", "?", "]"))
                if col_tag != buf_col or dy > max(body_fs * 0.85, 7.5) or dy < -body_fs * 2.0 or indented:
                    flush_buf()

            if not buf_lines:
                buf_col = col_tag
            buf_lines.append(ln)

        flush_buf()

    return units, boundaries, backend_used


# ---------------------------------------------------------------------------
# Main Segmentation & Assembly Pipeline
# ---------------------------------------------------------------------------

def build_segments_payload(
    input_path: Path,
    raw_units: list[RawUnit],
    boundaries: list[dict[str, Any]],
    backend: str,
    section_filter: str | None = None,
    max_segments: int | None = None,
) -> dict[str, Any]:
    """Convert RawUnits into canonical `SEG-0001..SEG-NNNN` records with invariants."""
    filtered_units = raw_units
    if section_filter:
        pat = re.compile(section_filter, re.IGNORECASE)
        filtered_units = [
            u for u in raw_units if pat.search(u.section_title) or pat.search(u.unit_type)
        ]
    if max_segments is not None and max_segments > 0:
        filtered_units = filtered_units[:max_segments]

    segments: list[dict[str, Any]] = []
    unit_counts: Counter[str] = Counter()
    total_invariants = Counter[str]()

    for idx, u in enumerate(filtered_units, start=1):
        seg_id = f"SEG-{idx:04d}"
        utype = u.unit_type
        unit_counts[utype] += 1
        invs = extract_invariants(u.text, utype)
        for k, vals in invs.items():
            total_invariants[k] += len(vals)

        if utype == "reference":
            policy = "reference_keep_or_bilingual"
        elif utype == "equation":
            policy = "keep_formula_translate_prose"
        else:
            policy = "translate"

        sents = split_scientific_sentences(u.text, seg_id) if utype not in {"equation", "table"} else [
            {"sentence_id": f"{seg_id}.S1", "text": u.text}
        ]

        segments.append(
            {
                "segment_id": seg_id,
                "order_index": idx,
                "unit_type": utype,
                "source_file": input_path.name,
                "section_title": u.section_title,
                "locator": u.locator,
                "translate_policy": policy,
                "source_text": u.text,
                "sentence_count": len(sents),
                "sentences": sents,
                "invariants": invs,
            }
        )

    return {
        "schema_version": "1.0",
        "generated_by": "scientific-paper-translator",
        "source_file": input_path.name,
        "source_path": input_path.resolve(strict=False).as_posix(),
        "source_format": input_path.suffix.lower().lstrip("."),
        "parser_backend": backend,
        "scope_filter": {
            "section_filter": section_filter,
            "max_segments": max_segments,
            "raw_total_units_before_filter": len(raw_units),
        },
        "total_segments": len(segments),
        "unit_type_counts": dict(unit_counts),
        "invariant_totals": dict(total_invariants),
        "source_boundaries": boundaries,
        "segments": segments,
    }


def build_bilingual_skeleton(
    segments_payload: dict[str, Any],
    glossary_payload: dict[str, Any],
) -> dict[str, Any]:
    """Create a pre-populated `bilingual_segments.json` skeleton for reliable batch filling."""
    seg_term_hits: dict[str, list[dict[str, str]]] = defaultdict(list)
    for t in glossary_payload.get("terms", []):
        zh = t.get("zh_locked") or t.get("zh_suggested") or ""
        for sid in t.get("segment_ids", []):
            seg_term_hits[sid].append(
                {
                    "en": t["en"],
                    "zh_target": zh,
                    "abbr": t.get("abbr") or "",
                    "locked": bool(t.get("locked")),
                }
            )

    out_items: list[dict[str, Any]] = []
    for seg in segments_payload.get("segments", []):
        sid = seg["segment_id"]
        utype = seg["unit_type"]
        prefill_target = ""
        prefill_note = ""
        if utype == "reference":
            prefill_target = seg["source_text"]
            prefill_note = "参考文献条目按学术规范保留原文格式以供精确检索核对。"
        out_items.append(
            {
                "segment_id": sid,
                "order_index": seg["order_index"],
                "unit_type": utype,
                "source_file": seg["source_file"],
                "section_title": seg["section_title"],
                "locator": seg["locator"],
                "translate_policy": seg["translate_policy"],
                "source_text": seg["source_text"],
                "target_text": prefill_target,
                "matched_glossary_terms": seg_term_hits.get(sid, []),
                "invariants": seg["invariants"],
                "translation_notes": prefill_note,
                "uncertainties": [],
            }
        )

    return {
        "schema_version": "1.0",
        "source_file": segments_payload.get("source_file"),
        "reference_policy": "keep_original",
        "total_segments": len(out_items),
        "segments": out_items,
    }


def dispatch_parse(input_path: Path) -> tuple[list[RawUnit], list[dict[str, Any]], str]:
    ext = input_path.suffix.lower()
    try:
        if ext == ".pdf":
            return parse_pdf_document(input_path)
        if ext in {".xml", ".nxml"}:
            return parse_jats_xml(input_path)
        if ext == ".tex":
            return parse_latex(input_path)
        if ext == ".json":
            return parse_json_input(input_path)
        return parse_markdown_or_text(input_path)
    except Exception as exc:
        return (
            [],
            [
                {
                    "issue": "source_parse_failure",
                    "severity": "high",
                    "detail": f"Failed to parse '{input_path.name}' ({ext or 'plain text'}): {exc}",
                }
            ],
            f"{ext.lstrip('.') or 'text'}_error",
        )


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Segment scientific literature and extract invariant anchors & domain glossary."
    )
    parser.add_argument("--input", required=True, help="Path to source paper (.pdf/.md/.txt/.tex/.xml/.json).")
    parser.add_argument("--out-segments", required=True, help="Output path for segments.json.")
    parser.add_argument("--out-glossary", required=True, help="Output path for glossary_candidates.json.")
    parser.add_argument("--user-glossary", default=None, help="Optional path to user/locked glossary JSON to merge.")
    parser.add_argument(
        "--init-bilingual-skeleton",
        default=None,
        help="Optional output path to initialize bilingual_segments.json skeleton.",
    )
    parser.add_argument(
        "--section-filter",
        default=None,
        help="Optional regex to restrict active segments to specific sections while keeping provenance.",
    )
    parser.add_argument(
        "--max-segments",
        type=int,
        default=None,
        help="Optional cap on active segments when translating a designated excerpt.",
    )
    parser.add_argument(
        "--max-terms",
        type=int,
        default=45,
        help="Maximum number of candidate domain terms to output (default: 45).",
    )
    args = parser.parse_args()

    try:
        in_path = Path(args.input)
        out_seg_path = Path(args.out_segments)
        out_gloss_path = Path(args.out_glossary)
        skel_path = Path(args.init_bilingual_skeleton) if args.init_bilingual_skeleton else None
        ug_path = Path(args.user_glossary) if args.user_glossary else None

        assert_safe_io_paths([in_path, ug_path], [out_seg_path, out_gloss_path, skel_path])

        if not in_path.exists():
            raise ContractGuardError(f"Input file not found: {in_path.as_posix()}")
        if not in_path.is_file():
            raise ContractGuardError(f"Input path is not a regular file: {in_path.as_posix()}")

        meta_reason = is_meta_or_artifact_file(in_path)
        if meta_reason:
            raise ContractGuardError(meta_reason)

        if in_path.suffix.lower() == ".json":
            probe = load_strict_json_any(in_path, label="input JSON")
            if isinstance(probe, dict):
                segs_probe = probe.get("segments")
                looks_like_generated_segments = (
                    isinstance(segs_probe, list)
                    and len(segs_probe) > 0
                    and isinstance(segs_probe[0], dict)
                    and "segment_id" in segs_probe[0]
                    and "invariants" in segs_probe[0]
                    and "target_text" in segs_probe[0]
                )
                if (
                    probe.get("generated_by") == "scientific-paper-translator"
                    or looks_like_generated_segments
                    or ("overall_status" in probe and "pillar_1_completeness" in probe)
                    or ("reading_result" in probe and "run_status" in probe)
                    or ("reference_policy" in probe and isinstance(segs_probe, list))
                ):
                    raise ContractGuardError(
                        f"Refusing to parse generated translation artifact as source paper: '{in_path.name}'."
                    )

        user_gloss = (
            load_strict_json_object(ug_path, label="user_glossary.json")
            if ug_path is not None
            else None
        )

        raw_units, boundaries, backend = dispatch_parse(in_path)
        segments_payload = build_segments_payload(
            in_path,
            raw_units,
            boundaries,
            backend,
            section_filter=args.section_filter,
            max_segments=args.max_segments,
        )

        glossary_payload = extract_glossary_candidates(
            segments_payload["segments"],
            user_glossary=user_gloss,
            max_candidates=args.max_terms,
        )

        dump_strict_json(out_seg_path, segments_payload)
        dump_strict_json(out_gloss_path, glossary_payload)

        if skel_path is not None:
            skel = build_bilingual_skeleton(segments_payload, glossary_payload)
            dump_strict_json(skel_path, skel)

        summary = {
            "status": "ok" if segments_payload["total_segments"] > 0 else "empty_or_blocked",
            "source_file": in_path.name,
            "parser_backend": backend,
            "total_segments": segments_payload["total_segments"],
            "unit_type_counts": segments_payload["unit_type_counts"],
            "invariant_totals": segments_payload["invariant_totals"],
            "glossary_terms_extracted": glossary_payload["total_terms"],
            "locked_terms": glossary_payload["locked_term_count"],
            "abbreviations_detected": glossary_payload["abbreviation_count"],
            "source_boundaries": len(boundaries),
        }
        print(json.dumps(summary, ensure_ascii=False, indent=2))
        return 0 if segments_payload["total_segments"] > 0 else 2
    except ContractGuardError as exc:
        print(json.dumps({"error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
