#!/usr/bin/env python3
"""Pre-scan an academic manuscript (.txt / .md / .tex) before language polishing.

Extracts:
1. Lossless block & sentence decomposition (`P01-S01`, ...) preserving LaTeX/Markdown wrappers.
2. Target academic register (`journal_paper`, `grant_proposal`, `thesis`, `rebuttal`, `abstract`).
3. Protected factual anchors per sentence (numbers+units, inline formulas, citations, cross-refs).
4. Epistemic modality / hedging baseline (Level 1 tentative, Level 2 conditional/correlational, Level 3 strong causal).
5. Terminology & acronym diagnostics (used-before-definition, redundant re-definition, hyphen/case drift,
   colloquial/promotional expressions, Chinglish patterns, and register violations).

Uses Python 3.9+ standard library only.
"""

from __future__ import annotations

import sys

sys.dont_write_bytecode = True

import argparse
from collections import Counter, defaultdict
import json
import os
from pathlib import Path
import re
from typing import Any

ALLOWED_MANUSCRIPT_EXTS = {".md", ".tex", ".txt", ".rst", ".markdown", ""}

META_FILENAMES = {
    "task.md",
    "case.json",
    "challenge.json",
    "config.json",
    "skill.md",
    "submission.md",
    "result.json",
    "polish_audit.json",
    "polish_ledger.json",
    "manuscript_profile.json",
}

META_CONTENT_MARKERS = (
    "# runtime contract",
    "## harbor技术提交约定",
    "/app/submission/skill.md",
    "create /app/submission/skill.md",
    "resource entry point: environment/resources.yaml",
)


def _looks_like_meta_or_spec(raw_text: str) -> str | None:
    """Detect renamed challenge specs, Harbor contracts, or SKILL.md files by structural multi-signal checks."""
    # Strip fenced code blocks and inline backticks so papers quoting Harbor/contract strings are not misclassified
    stripped_prose = re.sub(r"```[\s\S]*?```", " ", raw_text)
    stripped_prose = re.sub(r"`[^`\n]+`", " ", stripped_prose)
    lower = stripped_prose.lower()

    harbor_signals = 0
    for marker in META_CONTENT_MARKERS:
        if marker in lower:
            harbor_signals += 1
    if "评分维度概要" in stripped_prose and "交付要求" in stripped_prose:
        harbor_signals += 1
    if harbor_signals >= 2:
        return "contains multiple Harbor/challenge contract structure signals"

    # Strict YAML frontmatter block check: parse only the `description` value itself (no cross-field bleed)
    # and ALSO require explicit Skill-manual structural evidence in the document body.
    fm_m = re.match(r"^\s*---\r?\n([\s\S]{10,1600}?)\r?\n---(?:\r?\n|$)", raw_text)
    if fm_m:
        fm_lines = fm_m.group(1).splitlines()
        has_kebab_name = False
        desc_parts: list[str] = []
        in_desc = False
        for ln in fm_lines:
            if re.match(r"^name:\s*[a-z0-9][a-z0-9\-_]{2,}\s*$", ln):
                has_kebab_name = True
                in_desc = False
                continue
            d_m = re.match(r"^description:\s*(.*)$", ln)
            if d_m:
                in_desc = True
                val = d_m.group(1).strip()
                if val not in {">-", ">", "|", "|-"}:
                    desc_parts.append(val)
                continue
            if in_desc:
                if ln.startswith((" ", "\t")):
                    desc_parts.append(ln.strip())
                else:
                    in_desc = False
        if has_kebab_name and desc_parts:
            desc_only = " ".join(desc_parts).lower()
            after_fm = raw_text[fm_m.end() : fm_m.end() + 2000].lower()
            body_skill_signals = (
                ("/app/output/result.json" in after_fm)
                + ("<skill_dir>" in after_fm)
                + ("edit_pack.json" in after_fm)
                + bool(re.search(r"##\s*1\.[^\n]*(?:触发|适用范围)", after_fm))
                + ("harbor" in after_fm and "触发" in after_fm)
            )
            if body_skill_signals >= 1 and any(k in desc_only for k in ("skill", "harbor", "result.json", "edit_pack", "触发")):
                return "contains SKILL.md YAML frontmatter and Skill execution sections"
    return None

SUPPORTED_REGISTERS = (
    "journal_paper",
    "grant_proposal",
    "thesis",
    "rebuttal",
    "abstract",
)

UNIVERSAL_ACRONYMS = {
    "2D",
    "3D",
    "AC",
    "DC",
    "AI",
    "ML",
    "DL",
    "NLP",
    "LLM",
    "GPU",
    "CPU",
    "RAM",
    "OS",
    "IO",
    "API",
    "CLI",
    "URL",
    "DOI",
    "PDF",
    "CSV",
    "JSON",
    "YAML",
    "XML",
    "HTML",
    "UTF",
    "IEEE",
    "ACM",
    "SCI",
    "EI",
    "SSCI",
    "PhD",
    "USA",
    "UK",
    "EU",
    "DNA",
    "RNA",
    "PCR",
    "SEM",
    "TEM",
    "XRD",
    "FTIR",
    "UV",
    "IR",
    "DC",
    "RF",
    "SI",
    "RH",
    "BOM",
    "CAD",
    "PPT",
}

ROMAN_NUMERALS = {
    "I",
    "II",
    "III",
    "IV",
    "V",
    "VI",
    "VII",
    "VIII",
    "IX",
    "X",
    "XI",
    "XII",
}

UNIT_CANONICAL_MAP = {
    "%rh": "%RH",
    "% rh": "%RH",
    "%": "%",
    "°c": "°C",
    "k": "K",
    "mv/m": "MV/m",
    "kv/mm": "kV/mm",
    "kv/m": "kV/m",
    "v/m": "V/m",
    "kv": "kV",
    "mv": "mV",
    "v": "V",
    "volt": "V",
    "volts": "V",
    "ka": "kA",
    "ma": "mA",
    "μa": "μA",
    "ua": "μA",
    "a": "A",
    "ghz": "GHz",
    "mhz": "MHz",
    "khz": "kHz",
    "hz": "Hz",
    "gpa": "GPa",
    "mpa": "MPa",
    "kpa": "kPa",
    "pa": "Pa",
    "kn": "kN",
    "mn": "mN",
    "μn": "μN",
    "un": "μN",
    "n": "N",
    "mm": "mm",
    "cm": "cm",
    "μm": "μm",
    "um": "μm",
    "micron": "μm",
    "microns": "μm",
    "nm": "nm",
    "km": "km",
    "m": "m",
    "mg": "mg",
    "kg": "kg",
    "g": "g",
    "ms": "ms",
    "μs": "μs",
    "us": "μs",
    "ns": "ns",
    "s": "s",
    "sec": "s",
    "min": "min",
    "h": "h",
    "hr": "h",
    "hrs": "h",
    "kb": "KB",
    "mb": "MB",
    "gb": "GB",
    "tb": "TB",
    "db": "dB",
    "mol/l": "mol/L",
    "wt%": "wt%",
    "vol%": "vol%",
    "n/cm2": "N/cm2",
    "n/m2": "N/m2",
    "pf": "pF",
    "nf": "nF",
    "μf": "μF",
    "uf": "μF",
    "mω": "MΩ",
    "kω": "kΩ",
    "ω": "Ω",
}

UNIT_REGEX_ALTERNATIVES = (
    r"%\s*RH|%RH|wt%|vol%|%|°C|"
    r"MV/m|kV/mm|kV/m|V/m|N/cm2|N/m2|mol/L|"
    r"volts?|microns?|"
    r"GHz|MHz|kHz|Hz|GPa|MPa|kPa|Pa|"
    r"kV|mV|kA|mA|μA|uA|kN|mN|μN|uN|"
    r"mm|cm|μm|um|nm|km|mg|kg|ms|μs|us|ns|min|hrs?|hr|sec|"
    r"KB|MB|GB|TB|dB|pF|nF|μF|uF|MΩ|kΩ|"
    r"V|A|N|K|m|g|s|h|Ω"
)

# --- Epistemic Modality / Hedging Patterns ---
HEDGING_PATTERNS: dict[str, list[tuple[str, re.Pattern[str]]]] = {
    "level1_tentative": [
        ("may", re.compile(r"\bmay\b", re.IGNORECASE)),
        ("might", re.compile(r"\bmight\b", re.IGNORECASE)),
        ("could", re.compile(r"\bcould\b", re.IGNORECASE)),
        ("potentially", re.compile(r"\bpotentially\b", re.IGNORECASE)),
        ("possibly", re.compile(r"\bpossibly\b", re.IGNORECASE)),
        ("plausibly", re.compile(r"\bplausibly\b", re.IGNORECASE)),
        ("preliminary", re.compile(r"\bpreliminar(?:y|ily)\b", re.IGNORECASE)),
        ("tentative", re.compile(r"\btentative(?:ly)?\b", re.IGNORECASE)),
        ("suggest", re.compile(r"\bsuggest(?:s|ed|ing)?\b", re.IGNORECASE)),
        ("appear_to", re.compile(r"\bappear(?:s|ed)?\s+to\b", re.IGNORECASE)),
        ("seem_to", re.compile(r"\bseem(?:s|ed)?\s+to\b", re.IGNORECASE)),
        ("tend_to", re.compile(r"\btend(?:s|ed)?\s+to\b", re.IGNORECASE)),
        ("likely", re.compile(r"\b(?:un)?likely\b", re.IGNORECASE)),
        ("speculate", re.compile(r"\b(?:speculate|hypothesize)(?:s|d)?\b", re.IGNORECASE)),
        ("可能", re.compile(r"可能")),
        ("或许/也许", re.compile(r"或许|也许|或可")),
        ("有望", re.compile(r"有望")),
        ("初步表明", re.compile(r"初步(?:表明|显示|验证|结果)")),
        ("倾向于/似乎", re.compile(r"倾向于|似乎|推测")),
        ("在一定程度上", re.compile(r"在一定程度上")),
        ("尚待进一步", re.compile(r"尚待进一步|有待进一步")),
    ],
    "level2_conditional_correlational": [
        ("correlate_with", re.compile(r"\bcorrelat(?:e|es|ed|ing|ion)\b", re.IGNORECASE)),
        ("associated_with", re.compile(r"\bassociat(?:e|es|ed|ing|ion)\s+with\b", re.IGNORECASE)),
        (
            "under_conditions",
            re.compile(
                r"\b(?:under\s+[^,.;]{1,45}?\s+conditions?|under\s+(?:dry|humid|ambient|vacuum|controlled)\s+[^,.;]{1,30}|within\s+the\s+tested\s+range|provided\s+that)\b",
                re.IGNORECASE,
            ),
        ),
        ("approximately", re.compile(r"\b(?:approximately|roughly|on\s+average)\b", re.IGNORECASE)),
        ("typically_generally", re.compile(r"\b(?:typically|generally|in\s+most\s+cases)\b", re.IGNORECASE)),
        ("consistent_with", re.compile(r"\bconsistent\s+with\b", re.IGNORECASE)),
        ("contribute_to", re.compile(r"\bcontribut(?:e|es|ed|ing)\s+to\b", re.IGNORECASE)),
        ("to_a_certain_extent", re.compile(r"\bto\s+a\s+certain\s+extent\b", re.IGNORECASE)),
        ("与…相关", re.compile(r"与[^，。；]{1,18}相关")),
        ("在…条件下", re.compile(r"在[^，。；]{1,22}(?:条件下|工况下|范围内)")),
        ("约/大约", re.compile(r"大约|约为|约\s*[\d\$\\]")),
        ("通常/一般", re.compile(r"通常|一般而言|总体上")),
        ("有助于", re.compile(r"有助于")),
    ],
    "level3_strong_causal": [
        ("prove", re.compile(r"\b(?:prove|proves|proved|proven)\b", re.IGNORECASE)),
        ("guarantee", re.compile(r"\bguarantee(?:s|d)?\b", re.IGNORECASE)),
        ("eliminate_completely", re.compile(r"\b(?:completely\s+eliminat\w+|eliminat(?:e|es|ed)\s+all|eliminat(?:e|es|ed))\b", re.IGNORECASE)),
        ("undoubtedly", re.compile(r"\b(?:undoubtedly|indisputably|irrefutably|unquestionably|obviously)\b", re.IGNORECASE)),
        ("always_never", re.compile(r"\b(?:always|never)\b", re.IGNORECASE)),
        ("solve_completely", re.compile(r"\bcompletely\s+solv(?:e|es|ed)\b", re.IGNORECASE)),
        ("strictly_cause", re.compile(r"\b(?:directly\s+caus(?:e|es|ed)|strictly\s+determin(?:e|es|ed))\b", re.IGNORECASE)),
        ("证明", re.compile(r"充分证明|证明了|严格证明")),
        ("确保/保证", re.compile(r"确保了?|必然保证")),
        ("彻底消除/解决", re.compile(r"彻底(?:消除|解决|根除)|完全(?:消除|解决)")),
        ("毫无疑问/必然", re.compile(r"毫无疑问|毋庸置疑|显而易见|必然导致|绝对")),
    ],
}

COLLOQUIAL_PROMOTIONAL_PATTERNS: list[tuple[str, str, re.Pattern[str]]] = [
    ("promotional_hyperbole", "huge/giant", re.compile(r"\b(?:huge|giant|tremendous|miraculous)\b", re.IGNORECASE)),
    ("promotional_hyperbole", "revolutionary/groundbreaking", re.compile(r"\b(?:revolutionary|groundbreaking|earth-shattering|game-changing)\b", re.IGNORECASE)),
    ("absolutist_filler", "obviously/of course", re.compile(r"\b(?:obviously|of\s+course|everybody\s+knows|it\s+goes\s+without\s+saying|crystal\s+clear)\b", re.IGNORECASE)),
    ("colloquial_quantifier", "a lot of / lots of / tons of", re.compile(r"\b(?:a\s+lot\s+of|lots\s+of|tons\s+of|plenty\s+of)\b", re.IGNORECASE)),
    ("colloquial_phrase", "bear in mind / get a larger", re.compile(r"\b(?:bear\s+in\s+mind|get\s+a\s+(?:larger|better|bigger|good))\b", re.IGNORECASE)),
    ("colloquial_intensifier", "quite high / super / very huge", re.compile(r"\b(?:super\s+\w+|very\s+huge|quite\s+high)\b", re.IGNORECASE)),
    ("zh_promotional", "众所周知/显而易见/不言而喻", re.compile(r"众所周知|显而易见|不言而喻")),
    ("zh_hyperbole", "极大地颠覆/史无前例/填补空白/遥遥领先", re.compile(r"极大地颠覆|史无前例|填补(?:了)?(?:世界|国内|行业)?空白|遥遥领先|完美无缺|颠覆性突破")),
    ("zh_colloquial_slang", "防坑/踩坑/脑补/秒杀/吊打", re.compile(r"防坑|踩坑|脑补|秒杀|吊打|贴合不紧")),
    ("promotional_zh_overclaim", "极大/极其/完美/彻底解决", re.compile(r"极大地?(?:提升|改善|促进|降低)|极其优异|完美解决|彻底解决")),
    ("vague_colloquial_en", "more and more / nowadays / really / very good", re.compile(r"\b(?:more\s+and\s+more|nowadays|very\s+good|really\s+(?:good|high|important|useful)|pretty\s+(?:good|high))\b", re.IGNORECASE)),
    ("cliche_filler_en", "as we all know / it is well known that / play an important role", re.compile(r"\b(?:as\s+we\s+all\s+know|it\s+is\s+well\s+known\s+that|plays?\s+an?\s+(?:very\s+)?important\s+role\s+in)\b", re.IGNORECASE)),
]

CHINGLISH_PATTERNS: list[tuple[str, str, re.Pattern[str]]] = [
    ("light_verb_noun_error", "make/do a research -> conduct research", re.compile(r"\b(?:make|made|do|did)\s+(?:a\s+|some\s+)?research(?:es)?\b|\bresearches\b", re.IGNORECASE)),
    ("noun_adj_collocation", "experiment results -> experimental results", re.compile(r"\bexperiment\s+results\b", re.IGNORECASE)),
    ("literal_cliche", "broad application prospects on -> promising potential for", re.compile(r"\bbroad\s+application\s+prospects(?:\s+on)?\b", re.IGNORECASE)),
    ("literal_opening", "with the rapid development of", re.compile(r"\bwith\s+the\s+(?:rapid|fast|continuous)\s+development\s+of\b", re.IGNORECASE)),
    ("grammar_omission", "as it shown in -> as shown in", re.compile(r"\bas\s+it\s+shown\s+in\b", re.IGNORECASE)),
    ("adverb_style", "is firstly/secondly + verb -> is first + verb", re.compile(r"\b(?:is|are|was|were)\s+(?:firstly|secondly|thirdly)\b", re.IGNORECASE)),
    ("preposition_duplication", "a wide of range of -> a wide range of", re.compile(r"\ba\s+wide\s+of\s+range\s+of\b", re.IGNORECASE)),
    ("chinglish_math_phrase", "in relation of quadric parabola -> quadratically", re.compile(r"\bin\s+relation\s+of\s+quadr(?:ic|atic)\s+parabola\b", re.IGNORECASE)),
    ("collocation_error", "increase infinitely -> be increased indefinitely", re.compile(r"\bincrease\s+infinitely\b", re.IGNORECASE)),
    ("chinglish_verb_prep", "making other parameters at -> holding other parameters at", re.compile(r"\bmaking\s+other\s+parameters\s+at\b", re.IGNORECASE)),
    ("awkward_passive_gerund", "feasibility of ... being applied on", re.compile(r"\bfeasibility\s+of\s+[^,.;]{3,50}\s+being\s+applied\s+on\b", re.IGNORECASE)),
    ("chinglish_preposition", "compared to/with ... has better -> outperforms / shows higher", re.compile(r"\bcompared\s+(?:to|with)\s+[^,.;]{3,40},\s*(?:our|this|the)\s+(?:method|model|pad|system)\s+has\s+better\b", re.IGNORECASE)),
    ("chinglish_subject_verb", "technology/method/data have / it do not / force require", re.compile(r"\b(?:technology|method|approach|system|model|pad|force|pressure)\s+have\b|\bit\s+do\s+not\b", re.IGNORECASE)),
    ("chinglish_redundant_verb", "can be able to / achieve to / discuss about / emphasize on", re.compile(r"\b(?:can\s+be\s+able\s+to|discuss\s+about|emphasize\s+on|comprise\s+of|consist\s+with)\b", re.IGNORECASE)),
    ("nbsp_pollution", "non-breaking space (\\u00a0) pollution", re.compile(r"\u00a0")),
]

# --- Protected Anchor Regexes ---
INLINE_FORMULA_RE = re.compile(
    r"(?<!\\)\$[^$\n]+?(?<!\\)\$|\\\(.+?\\\)|\\ensuremath\{[^{}]*(?:\{[^{}]*\}[^{}]*)*\}"
)
LATEX_CITE_RE = re.compile(r"\\cite[a-zA-Z]*\*?(?:\[[^\]]*\])*\{([^}]+)\}")
BRACKET_CITE_RE = re.compile(
    r"(?<!\\cite)(?<!\\caption)(?<!\\item)\[([1-9]\d*(?:\s*[\-–—]\s*[1-9]\d*)?(?:\s*,\s*[1-9]\d*(?:\s*[\-–—]\s*[1-9]\d*)?)*)\]"
)
PAREN_AUTHOR_YEAR_RE = re.compile(
    r"\(([A-Z][A-Za-z'`\-]+(?:\s+et\s+al\.)?(?:(?:\s*,\s*|\s+and\s+|\s*&\s*)[A-Z][A-Za-z'`\-]+)?,\s*(?:19|20)\d{2}[a-z]?(?:\s*;\s*[A-Z][^)]*?(?:19|20)\d{2}[a-z]?)*)\)"
)
NARRATIVE_AUTHOR_YEAR_RE = re.compile(
    r"\b([A-Z][A-Za-z'`\-]+)(?:\s+(?:et\s+al\.|(?:and|&)\s+[A-Z][A-Za-z'`\-]+))?\s*\(((?:19|20)\d{2}[a-z]?)(?:,\s*[^)]+)?\)"
)

LATEX_REF_RE = re.compile(r"\\(?:eq|auto|C|c|page)?ref\{([^}]+)\}")
EN_CROSS_REF_RE = re.compile(
    r"\b(Figs?\.|Figures?|Tables?|Tab\.|Eqs?\.|Equations?|Sections?|Secs?\.|Appendix)\s*\(?(\d+(?:\.\d+)*[a-z]?|[IVXLCDM]+\b)\)?",
    re.IGNORECASE,
)
ZH_CROSS_REF_RE = re.compile(
    r"(图|表|公式|式)\s*\(?(\d+(?:[\.\-]\d+)?[a-z]?|[IVXLCDM]+\b)\)?|第\s*([一二三四五六七八九十\d]+(?:\.\d+)*)\s*(节|章)"
)

TOLERANCE_NUM_RE = re.compile(
    rf"(?P<op>[<>≤≥≈~])?\s*(?P<v1>(?<![A-Za-z0-9_^\\])[+\-]?\d+(?:\.\d+)?)\s*(?:±|\\pm)\s*(?P<v2>\d+(?:\.\d+)?)\s*(?P<unit>{UNIT_REGEX_ALTERNATIVES})?(?![A-Za-z/])"
)
SCI_NUM_RE = re.compile(
    rf"(?P<op>±|[<>≤≥≈~])?\s*(?P<v1>(?<![A-Za-z0-9_^\\])[+\-]?\d+(?:\.\d+)?)\s*(?:[×x\*]\s*10\^\{{?(?P<exp>[+\-]?\d+)\}}?|[eE](?P<exp2>[+\-]?\d+))\s*(?:(?P<unit>{UNIT_REGEX_ALTERNATIVES})(?![A-Za-z/])|(?![A-Za-z0-9_%]))"
)
STD_NUM_RE = re.compile(
    rf"(?P<op>±|[<>≤≥≈~])?\s*(?P<v1>(?<![A-Za-z0-9_^\\])[+\-]?\d+(?:\.\d+)?)\s*(?:(?P<unit>{UNIT_REGEX_ALTERNATIVES})(?![A-Za-z/])|(?![A-Za-z0-9_%]))"
)


def canonicalize_unit(raw_unit: str | None) -> str:
    if not raw_unit:
        return ""
    cleaned = re.sub(r"\s+", " ", raw_unit.strip())
    lowered = cleaned.lower()
    return UNIT_CANONICAL_MAP.get(lowered, cleaned)


def normalize_formula(expr: str) -> str:
    s = expr.strip()
    s = s.replace(r"\ ", " ").replace("~", " ")
    s = re.sub(r"\s+", "", s)
    return s


def _blank_span(buf: list[str], start: int, end: int) -> None:
    for idx in range(start, end):
        buf[idx] = " "


def _unwrap_latex_for_numeric_scan(text: str) -> str:
    """Unwrap harmless LaTeX text/unit/siunitx macros while keeping numeric tokens visible."""
    s = text
    s = s.replace("\u00a0", " ")
    # Handle siunitx \SI{val}{unit} and \qty{val}{unit}
    def _si_repl(m: re.Match[str]) -> str:
        val = m.group(1).strip()
        raw_u = m.group(2)
        unit_tok = (
            raw_u.replace(r"\kilo\volt", "kV")
            .replace(r"\kilo\pascal", "kPa")
            .replace(r"\mega\pascal", "MPa")
            .replace(r"\micro\meter", "μm")
            .replace(r"\milli\meter", "mm")
            .replace(r"\percent", "%")
            .replace(r"\hertz", "Hz")
            .replace(r"\second", "s")
            .replace(r"\celsius", "°C")
            .replace("\\", " ")
        )
        return f" {val} {unit_tok.strip()} "

    s = re.sub(r"\\(?:SI|qty)\{([^{}]+)\}\{([^{}]+)\}", _si_repl, s)
    s = re.sub(r"\\(?:text|mathrm|textrm|mathit)\{([^{}]*)\}", r" \1 ", s)
    s = s.replace(r"\mu", "μ").replace(r"\pm", "±").replace(r"\times", "×")
    s = s.replace(r"\leq", "≤").replace(r"\le", "≤").replace(r"\geq", "≥").replace(r"\ge", "≥")
    s = s.replace(r"\approx", "≈").replace(r"\sim", "~")
    s = s.replace(r"\%", "%")
    # Remove $ delimiters and \left / \right so `$3.0\text{ kV}$` scans identically to `3.0 kV`
    s = re.sub(r"(?<!\\)\$", " ", s)
    s = s.replace(r"\(", " ").replace(r"\)", " ")
    s = s.replace(r"\ ", " ").replace("~", " ")
    return s


def _expand_bracket_numbers(spec: str) -> list[int]:
    nums: set[int] = set()
    for part in spec.split(","):
        part = part.strip()
        if not part:
            continue
        m = re.match(r"^(\d+)\s*[\-–—]\s*(\d+)$", part)
        if m:
            a, b = int(m.group(1)), int(m.group(2))
            if 0 < a <= b and (b - a) <= 50:
                nums.update(range(a, b + 1))
            else:
                nums.add(a)
                nums.add(b)
        elif part.isdigit():
            nums.add(int(part))
    return sorted(nums)


def _normalize_cross_ref_kind(raw_kind: str) -> str:
    k = raw_kind.lower().rstrip(".")
    if k.startswith("fig") or k == "图":
        return "fig"
    if k.startswith("tab") or k == "表":
        return "table"
    if k.startswith("eq") or k in {"公式", "式"}:
        return "eq"
    if k.startswith("sec") or k in {"节", "章"}:
        return "sec"
    return "appendix"


def extract_protected_anchors(sentence: str) -> dict[str, list[dict[str, Any]]]:
    """Extract deterministic protected anchors from a single sentence."""
    clean_sent = sentence.replace("\u00a0", " ")

    # 1. Inline formulas
    formulas: list[dict[str, Any]] = []
    for m in INLINE_FORMULA_RE.finditer(clean_sent):
        raw_f = m.group(0)
        formulas.append({"raw": raw_f, "norm": normalize_formula(raw_f)})

    # Working buffer to blank out citations & cross-refs before scanning physical numbers
    chars = list(clean_sent)

    # 2. Citations
    citations: list[dict[str, Any]] = []
    for m in LATEX_CITE_RE.finditer(clean_sent):
        keys = sorted(k.strip() for k in m.group(1).split(",") if k.strip())
        citations.append(
            {
                "kind": "latex_cite",
                "raw": m.group(0),
                "norm": "cite:" + ",".join(keys),
            }
        )
        _blank_span(chars, m.start(), m.end())

    for m in BRACKET_CITE_RE.finditer("".join(chars)):
        nums = _expand_bracket_numbers(m.group(1))
        if nums:
            citations.append(
                {
                    "kind": "numeric_cite",
                    "raw": m.group(0),
                    "norm": "refnums:" + ",".join(str(x) for x in nums),
                }
            )
            _blank_span(chars, m.start(), m.end())

    for m in PAREN_AUTHOR_YEAR_RE.finditer("".join(chars)):
        inner = m.group(1)
        pairs = re.findall(r"([A-Z][A-Za-z'`\-]+)[^;]*?((?:19|20)\d{2}[a-z]?)", inner)
        for surname, year in pairs:
            citations.append(
                {
                    "kind": "author_year",
                    "raw": m.group(0),
                    "norm": f"ay:{surname.lower()}:{year}",
                }
            )
        _blank_span(chars, m.start(), m.end())

    for m in NARRATIVE_AUTHOR_YEAR_RE.finditer("".join(chars)):
        surname, year = m.group(1), m.group(2)
        citations.append(
            {
                "kind": "author_year",
                "raw": m.group(0),
                "norm": f"ay:{surname.lower()}:{year}",
            }
        )
        _blank_span(chars, m.start(), m.end())

    # 3. Cross-references (Fig / Table / Eq / Section / \ref)
    cross_refs: list[dict[str, Any]] = []
    for m in LATEX_REF_RE.finditer("".join(chars)):
        label = m.group(1).strip()
        cross_refs.append(
            {
                "kind": "latex_ref",
                "raw": m.group(0),
                "norm": f"lref:{label}",
            }
        )
        _blank_span(chars, m.start(), m.end())

    for m in EN_CROSS_REF_RE.finditer("".join(chars)):
        kind = _normalize_cross_ref_kind(m.group(1))
        ident = m.group(2)
        cross_refs.append(
            {
                "kind": kind,
                "raw": m.group(0),
                "norm": f"{kind}:{ident}",
            }
        )
        _blank_span(chars, m.start(), m.end())

    for m in ZH_CROSS_REF_RE.finditer("".join(chars)):
        if m.group(1):
            kind = _normalize_cross_ref_kind(m.group(1))
            ident = m.group(2)
        else:
            kind = "sec"
            ident = m.group(3)
        cross_refs.append(
            {
                "kind": kind,
                "raw": m.group(0),
                "norm": f"{kind}:{ident}",
            }
        )
        _blank_span(chars, m.start(), m.end())

    # Blank out \label{...} before scanning numbers
    masked_for_num = re.sub(r"\\label\{[^}]*\}", " ", "".join(chars))
    unwrapped = _unwrap_latex_for_numeric_scan(masked_for_num)
    num_chars = list(unwrapped)

    # 4. Numbers + Units
    numbers_and_units: list[dict[str, Any]] = []

    for m in TOLERANCE_NUM_RE.finditer("".join(num_chars)):
        op = (m.group("op") or "").strip()
        v1 = m.group("v1").lstrip("+")
        v2 = m.group("v2")
        unit = canonicalize_unit(m.group("unit"))
        norm = f"{op}{v1}±{v2}" + (f" {unit}" if unit else "")
        numbers_and_units.append(
            {
                "raw": m.group(0).strip(),
                "value": f"{v1}±{v2}",
                "operator": op,
                "unit": unit,
                "norm": norm,
            }
        )
        _blank_span(num_chars, m.start(), m.end())

    for m in SCI_NUM_RE.finditer("".join(num_chars)):
        op = (m.group("op") or "").strip()
        v1 = m.group("v1").lstrip("+")
        exp = (m.group("exp") or m.group("exp2") or "0").lstrip("+")
        unit = canonicalize_unit(m.group("unit"))
        norm = f"{op}{v1}e{exp}" + (f" {unit}" if unit else "")
        numbers_and_units.append(
            {
                "raw": m.group(0).strip(),
                "value": f"{v1}e{exp}",
                "operator": op,
                "unit": unit,
                "norm": norm,
            }
        )
        _blank_span(num_chars, m.start(), m.end())

    for m in STD_NUM_RE.finditer("".join(num_chars)):
        op = (m.group("op") or "").strip()
        v1 = m.group("v1").lstrip("+")
        unit = canonicalize_unit(m.group("unit"))
        norm = f"{op}{v1}" + (f" {unit}" if unit else "")
        numbers_and_units.append(
            {
                "raw": m.group(0).strip(),
                "value": v1,
                "operator": op,
                "unit": unit,
                "norm": norm,
            }
        )
        _blank_span(num_chars, m.start(), m.end())

    return {
        "numbers_and_units": numbers_and_units,
        "formulas": formulas,
        "citations": citations,
        "cross_refs": cross_refs,
    }


def detect_epistemic_hedges(sentence: str) -> dict[str, list[str]]:
    """Classify epistemic modality markers into Level 1 / Level 2 / Level 3."""
    clean = sentence.replace("\u00a0", " ")
    result: dict[str, list[str]] = {}
    for level, rules in HEDGING_PATTERNS.items():
        hits: list[str] = []
        for label, pattern in rules:
            for m in pattern.finditer(clean):
                hits.append(f"{label}:{m.group(0).strip()}")
        result[level] = hits
    return result


def scan_style_diagnostics(sentence: str, target_register: str) -> list[dict[str, str]]:
    """Detect colloquial/promotional phrasing, Chinglish patterns, and register violations."""
    issues: list[dict[str, str]] = []
    for category, hint, pattern in COLLOQUIAL_PROMOTIONAL_PATTERNS:
        for m in pattern.finditer(sentence):
            issues.append(
                {
                    "category": category,
                    "matched": m.group(0),
                    "hint": hint,
                }
            )

    for category, hint, pattern in CHINGLISH_PATTERNS:
        m = pattern.search(sentence)
        if m:
            issues.append(
                {
                    "category": category,
                    "matched": "\\u00a0" if category == "nbsp_pollution" else m.group(0),
                    "hint": hint,
                }
            )

    # Register-specific checks
    if target_register == "abstract":
        if LATEX_CITE_RE.search(sentence) or BRACKET_CITE_RE.search(sentence):
            issues.append(
                {
                    "category": "abstract_register_violation",
                    "matched": "external citation in abstract",
                    "hint": "Abstracts should be self-contained without unresolved citation brackets unless explicitly required.",
                }
            )
        if EN_CROSS_REF_RE.search(sentence) or LATEX_REF_RE.search(sentence):
            issues.append(
                {
                    "category": "abstract_register_violation",
                    "matched": "figure/table/section pointer in abstract",
                    "hint": "Avoid pointing to internal figures/tables/sections inside a standalone abstract.",
                }
            )
    elif target_register == "rebuttal":
        dismissive = re.search(
            r"\b(?:you\s+misunderstood|you\s+failed\s+to\s+read|as\s+we\s+obviously\s+stated)\b|审稿人(?:没看懂|理解错误|漏看)",
            sentence,
            re.IGNORECASE,
        )
        if dismissive:
            issues.append(
                {
                    "category": "rebuttal_tone_violation",
                    "matched": dismissive.group(0),
                    "hint": "Use respectful, evidence-anchored peer rebuttal tone instead of confrontational phrasing.",
                }
            )
    elif target_register == "thesis":
        singular_pronoun = re.search(r"\b(?:I|my)\b|(?<![A-Za-z])我(?!们)", sentence)
        if singular_pronoun:
            issues.append(
                {
                    "category": "thesis_pronoun_warning",
                    "matched": singular_pronoun.group(0),
                    "hint": "Prefer 'this thesis / this study / 本文 / 本研究' over first-person singular in technical chapters.",
                }
            )

    return issues


# --- Lossless Block & Sentence Splitter ---
ABBREV_DOT_RE = re.compile(
    r"\b(?:Fig|Figs|Tab|Eq|Eqs|Sec|Secs|Ref|Refs|Vol|No|pp|et\s+al|e\.g|i\.e|vs|cf|ca|approx|Dr|Prof|St|Inc|Ltd)\.",
    re.IGNORECASE,
)


def split_prose_into_sentences(text: str) -> list[dict[str, str]]:
    """Split a prose paragraph/item into lossless `(original, trailing_sep)` records."""
    if not text:
        return []

    # Create a same-length mask so inline formulas, citations, decimals, and abbreviations never trigger splits
    mask = list(text)
    for pattern in (
        INLINE_FORMULA_RE,
        LATEX_CITE_RE,
        LATEX_REF_RE,
        ABBREV_DOT_RE,
        re.compile(r"\d+\.\d+"),
        re.compile(r"\\[a-zA-Z]+\*?\{[^{}\n]*\}"),
    ):
        for m in pattern.finditer(text):
            for i in range(m.start(), m.end()):
                if mask[i] in ".!?。！？":
                    mask[i] = "_"

    masked = "".join(mask)
    n = len(text)
    boundaries: list[int] = []
    i = 0
    while i < n:
        ch = masked[i]
        if ch in "。！？":
            end = i + 1
            while end < n and text[end] in "”’\"')）】]":
                end += 1
            boundaries.append(end)
            i = end
            continue
        if ch in ".!?":
            end = i + 1
            while end < n and text[end] in "\"')】]":
                end += 1
            # Split if end of text, or followed by whitespace + (Upper / CJK / LaTeX macro / digit / quote / $)
            if end == n:
                boundaries.append(end)
                i = end
                continue
            if end < n and text[end].isspace():
                j = end
                while j < n and text[j].isspace():
                    j += 1
                if j == n or (
                    text[j].isupper()
                    or text[j] in "\\$\"'(（【["
                    or ("\u4e00" <= text[j] <= "\u9fff")
                ):
                    boundaries.append(end)
                    i = end
                    continue
        i += 1

    spans: list[tuple[int, int]] = []
    start = 0
    for b in boundaries:
        # Advance leading whitespace into previous trailing_sep if start > 0
        if b > start:
            spans.append((start, b))
            start = b
    if start < n:
        if spans and text[start:].strip() == "":
            # Pure trailing whitespace attaches to last sentence's trailing_sep
            pass
        else:
            spans.append((start, n))

    if not spans:
        return [{"original": text, "trailing_sep": ""}]

    records: list[dict[str, str]] = []
    for idx, (s_idx, e_idx) in enumerate(spans):
        # Trim leading/trailing whitespace accurately into separators
        real_s = s_idx
        while real_s < e_idx and text[real_s].isspace():
            real_s += 1
        real_e = e_idx
        while real_e > real_s and text[real_e - 1].isspace():
            real_e -= 1

        if idx == 0 and real_s > 0:
            # Keep any leading whitespace inside caller's block prefix, or preserve if none
            real_s = 0

        next_real_s = n
        if idx + 1 < len(spans):
            ns, ne = spans[idx + 1]
            next_real_s = ns
            while next_real_s < ne and text[next_real_s].isspace():
                next_real_s += 1

        orig = text[real_s:real_e]
        sep = text[real_e:next_real_s]
        if orig:
            records.append({"original": orig, "trailing_sep": sep})
        elif records:
            records[-1]["trailing_sep"] += sep

    return records


PASSTHROUGH_ENV_START_RE = re.compile(
    r"^\s*\\begin\{(equation|align|gather|multline|eqnarray|math|displaymath|lstlisting|verbatim|tabular|tabularx|longtable|tikzpicture|thebibliography)(\*?)\}"
)
LATEX_SECTION_RE = re.compile(
    r"^\s*\\(?:part|chapter|section|subsection|subsubsection|paragraph)\*?(?:\[[^\]]*\])?\{(.+)\}\s*$"
)
MD_HEADING_RE = re.compile(r"^\s*(#{1,6})\s+(.+?)\s*$")
LATEX_STRUCTURAL_LINE_RE = re.compile(
    r"^\s*\\(?:documentclass|usepackage|usetikzlibrary|bibliographystyle|bibliography|maketitle|tableofcontents|newpage|clearpage|centering|includegraphics|label|title|author|date|affiliation|keywords|IEEEkeywords|begin\{(?:document|figure|table|itemize|enumerate|description|center|IEEEkeywords)\}|end\{(?:document|figure|table|itemize|enumerate|description|center|abstract|IEEEkeywords)\})\b"
)
MD_LIST_LINE_RE = re.compile(r"^(\s*(?:[-*+]|\d+\.)\s+)(.+?)(\r?\n?)$")
LATEX_ITEM_LINE_RE = re.compile(r"^(\s*\\item(?:\[[^\]]*\])?\s+)(.+?)(\r?\n?)$")
LATEX_CAPTION_LINE_RE = re.compile(r"^(\s*\\caption(?:\[[^\]]*\])?\{)(.+)(\}\s*\r?\n?)$")


def infer_manuscript_register(raw_text: str) -> str:
    lower = raw_text.lower()
    if re.search(r"reviewer\s*#?\d|response\s+to\s+reviewer|审稿(?:人|意见)|回复审稿", raw_text, re.IGNORECASE):
        return "rebuttal"
    if re.search(r"基金|立项依据|经费预算|研究目标与内容|大创|srtp|grant\s+proposal|specific\s+aims|broader\s+impacts", raw_text, re.IGNORECASE):
        return "grant_proposal"
    if re.search(r"\\chapter\{|第[一二三四五六七]章|学位论文|dissertation|master'?s\s+thesis", raw_text, re.IGNORECASE):
        return "thesis"
    non_empty_lines = [ln for ln in raw_text.splitlines() if ln.strip()]
    if len(non_empty_lines) <= 18 and (
        "\\begin{abstract}" in lower
        or lower.lstrip().startswith("abstract")
        or raw_text.lstrip().startswith("摘要")
    ):
        return "abstract"
    return "journal_paper"


def decompose_manuscript(raw_text: str, is_latex: bool) -> list[dict[str, Any]]:
    """Decompose manuscript into ordered `passthrough` and `prose` blocks with 100% lossless round-trip."""
    lines = raw_text.splitlines(keepends=True)
    blocks: list[dict[str, Any]] = []
    current_section = "Preamble" if (is_latex and "\\begin{document}" in raw_text) else "Document Root"
    in_preamble = bool(is_latex and "\\begin{document}" in raw_text)

    i = 0
    n = len(lines)
    prose_counter = 0

    def add_passthrough(raw_chunk: str, reason: str) -> None:
        if not raw_chunk:
            return
        if blocks and blocks[-1]["type"] == "passthrough" and blocks[-1]["reason"] == reason:
            blocks[-1]["raw"] += raw_chunk
        else:
            blocks.append(
                {
                    "type": "passthrough",
                    "reason": reason,
                    "section": current_section,
                    "raw": raw_chunk,
                }
            )

    def add_prose_block(raw_chunk: str, prefix: str, body: str, suffix: str) -> None:
        nonlocal prose_counter
        if not body.strip():
            add_passthrough(raw_chunk, "whitespace")
            return
        # Move any leading/trailing whitespace of `body` into `prefix` / `suffix`
        lead_len = len(body) - len(body.lstrip())
        trail_len = len(body) - len(body.rstrip())
        if lead_len:
            prefix = prefix + body[:lead_len]
            body = body[lead_len:]
        if trail_len:
            suffix = body[len(body) - trail_len :] + suffix
            body = body[: len(body) - trail_len]

        sents = split_prose_into_sentences(body)
        reconstructed = prefix + "".join(s["original"] + s["trailing_sep"] for s in sents) + suffix
        if reconstructed != raw_chunk:
            # Mathematical safeguard: fallback to single-sentence block so round-trip is ALWAYS 100% lossless
            sents = [{"original": body, "trailing_sep": ""}]
            reconstructed = prefix + body + suffix
            if reconstructed != raw_chunk:
                add_passthrough(raw_chunk, "fallback_unparsed")
                return

        prose_counter += 1
        pid = f"P{prose_counter:02d}"
        sent_objs = []
        for s_idx, s in enumerate(sents, start=1):
            sent_objs.append(
                {
                    "sentence_id": f"{pid}-S{s_idx:02d}",
                    "original": s["original"],
                    "trailing_sep": s["trailing_sep"],
                }
            )
        blocks.append(
            {
                "type": "prose",
                "block_id": pid,
                "section": current_section,
                "prefix": prefix,
                "suffix": suffix,
                "raw": raw_chunk,
                "sentences": sent_objs,
            }
        )

    while i < n:
        line = lines[i]
        stripped = line.strip()

        # LaTeX preamble handling
        if in_preamble:
            add_passthrough(line, "latex_preamble")
            if "\\begin{document}" in line:
                in_preamble = False
                current_section = "Main Text"
            i += 1
            continue

        # Blank line or horizontal rule
        if not stripped or re.match(r"^([-*_]\s*){3,}$", stripped):
            add_passthrough(line, "blank_or_rule")
            i += 1
            continue

        # Fenced code block
        fence_m = re.match(r"^\s*(`{3,}|~{3,})", line)
        if fence_m:
            fence = fence_m.group(1)
            chunk = [line]
            i += 1
            while i < n:
                chunk.append(lines[i])
                if re.match(rf"^\s*{re.escape(fence)}\s*$", lines[i]):
                    i += 1
                    break
                i += 1
            add_passthrough("".join(chunk), "fenced_code")
            continue

        # HTML comment block
        if stripped.startswith("<!--"):
            chunk = [line]
            i += 1
            while "-->" not in chunk[-1] and i < n:
                chunk.append(lines[i])
                i += 1
            add_passthrough("".join(chunk), "html_comment")
            continue

        # Display math $$ ... $$
        if stripped.startswith("$$"):
            chunk = [line]
            i += 1
            if not (stripped.endswith("$$") and len(stripped) > 2):
                while i < n:
                    chunk.append(lines[i])
                    if lines[i].strip().endswith("$$"):
                        i += 1
                        break
                    i += 1
            add_passthrough("".join(chunk), "display_math")
            continue

        # Display math \[ ... \]
        if stripped.startswith(r"\["):
            chunk = [line]
            i += 1
            if not stripped.endswith(r"\]"):
                while i < n:
                    chunk.append(lines[i])
                    if lines[i].strip().endswith(r"\]"):
                        i += 1
                        break
                    i += 1
            add_passthrough("".join(chunk), "display_math")
            continue

        # Multi-line LaTeX math / tabular / verbatim environments
        env_m = PASSTHROUGH_ENV_START_RE.match(line)
        if env_m:
            env_name = env_m.group(1) + env_m.group(2)
            end_pat = re.compile(rf"\\end\{{{re.escape(env_name)}\}}")
            chunk = [line]
            i += 1
            if not end_pat.search(line):
                while i < n:
                    chunk.append(lines[i])
                    if end_pat.search(lines[i]):
                        i += 1
                        break
                    i += 1
            add_passthrough("".join(chunk), f"latex_env_{env_m.group(1)}")
            continue

        # LaTeX comment line
        if stripped.startswith("%"):
            add_passthrough(line, "latex_comment")
            i += 1
            continue

        # Markdown table row
        if stripped.startswith("|") and stripped.endswith("|"):
            add_passthrough(line, "markdown_table")
            i += 1
            continue

        # Markdown heading
        md_h = MD_HEADING_RE.match(line)
        if md_h:
            current_section = md_h.group(2).strip()
            add_passthrough(line, "markdown_heading")
            i += 1
            continue

        # LaTeX section heading
        lx_h = LATEX_SECTION_RE.match(line)
        if lx_h:
            current_section = lx_h.group(1).strip()
            add_passthrough(line, "latex_section")
            i += 1
            continue

        # \begin{abstract}
        if re.match(r"^\s*\\begin\{abstract\}\s*$", line):
            current_section = "Abstract"
            add_passthrough(line, "latex_abstract_open")
            i += 1
            continue

        # Standalone LaTeX structural commands
        if LATEX_STRUCTURAL_LINE_RE.match(line):
            add_passthrough(line, "latex_structural")
            i += 1
            continue

        # Single-line \caption{...}
        cap_m = LATEX_CAPTION_LINE_RE.match(line)
        if cap_m and cap_m.group(2).count("{") == cap_m.group(2).count("}"):
            add_prose_block(line, cap_m.group(1), cap_m.group(2), cap_m.group(3))
            i += 1
            continue

        # Markdown blockquote note/callout header line (`> ...`)
        if stripped.startswith(">"):
            lead_m = re.match(r"^(\s*>\s*)(.*?)(\r?\n?)$", line)
            if lead_m:
                add_prose_block(line, lead_m.group(1), lead_m.group(2), lead_m.group(3))
                i += 1
                continue

        # Markdown or LaTeX list item
        list_m = MD_LIST_LINE_RE.match(line) or LATEX_ITEM_LINE_RE.match(line)
        if list_m:
            add_prose_block(line, list_m.group(1), list_m.group(2), list_m.group(3))
            i += 1
            continue

        # Contiguous plain prose lines -> merge into one prose paragraph block
        para_lines = [line]
        i += 1
        while i < n:
            nxt = lines[i]
            nxt_s = nxt.strip()
            if (
                not nxt_s
                or re.match(r"^([-*_]\s*){3,}$", nxt_s)
                or re.match(r"^\s*(`{3,}|~{3,})", nxt)
                or nxt_s.startswith(("<!--", "$$", r"\[", "%", "|", ">"))
                or PASSTHROUGH_ENV_START_RE.match(nxt)
                or MD_HEADING_RE.match(nxt)
                or LATEX_SECTION_RE.match(nxt)
                or re.match(r"^\s*\\begin\{abstract\}\s*$", nxt)
                or LATEX_STRUCTURAL_LINE_RE.match(nxt)
                or LATEX_CAPTION_LINE_RE.match(nxt)
                or MD_LIST_LINE_RE.match(nxt)
                or LATEX_ITEM_LINE_RE.match(nxt)
            ):
                break
            para_lines.append(nxt)
            i += 1

        raw_para = "".join(para_lines)
        lead_ws = re.match(r"^(\s*)", raw_para).group(1)  # type: ignore[union-attr]
        trail_ws_m = re.search(r"(\s*)$", raw_para)
        trail_ws = trail_ws_m.group(1) if trail_ws_m else ""
        end_pos = len(raw_para) - len(trail_ws)
        body = raw_para[len(lead_ws) : end_pos] if end_pos >= len(lead_ws) else ""
        add_prose_block(raw_para, lead_ws, body, trail_ws)

    # Verify lossless round-trip
    reconstructed_doc = "".join(
        b["raw"]
        if b["type"] == "passthrough"
        else (b["prefix"] + "".join(s["original"] + s["trailing_sep"] for s in b["sentences"]) + b["suffix"])
        for b in blocks
    )
    if reconstructed_doc != raw_text:
        raise RuntimeError("Internal invariant failure: manuscript block decomposition was not 100% lossless.")

    return blocks


def _extract_acronym_expansion(prefix_text: str, acr: str) -> str:
    """Extract the minimal plausible full-form expansion immediately preceding `(ACR)`."""
    # Stop at clause/sentence boundaries so earlier words are never swallowed
    tail = re.split(r"[,.;:!?()\[\]\n]", prefix_text)[-1].strip()
    if not tail:
        return ""
    # Chinese expansion (2-14 CJK chars right before parenthesis)
    zh_m = re.search(r"([\u4e00-\u9fff]{2,14})$", tail)
    if zh_m:
        return zh_m.group(1)
    words = [w for w in re.split(r"\s+", tail) if w]
    if not words:
        return ""
    letters = [c.lower() for c in acr if c.isalpha()]
    max_w = min(len(words), max(len(letters) + 2, 1), 6)
    # Try matching the shortest suffix of words whose initials (or single-word internal parts) cover `acr`
    for k in range(1, max_w + 1):
        cand = words[-k:]
        # Skip leading English stopwords/articles when k > 1
        if k > 1 and cand[0].lower() in {"a", "an", "the", "of", "in", "on", "for", "to", "by", "with", "before", "after", "and", "or", "is", "are", "was", "were", "be", "being", "used"}:
            continue
        if k == 1:
            # Single compound word (e.g., Polyimide -> PI, electroadhesion -> EA)
            w_low = cand[0].lower()
            if letters and w_low.startswith(letters[0]):
                pos = 0
                ok = True
                for ch in letters:
                    idx = w_low.find(ch, pos)
                    if idx < 0:
                        ok = False
                        break
                    pos = idx + 1
                if ok:
                    return cand[0]
        else:
            # Multi-word phrase: split hyphenated parts too
            parts: list[str] = []
            for w in cand:
                parts.extend([p for p in re.split(r"-", w) if p])
            initials = [p[0].lower() for p in parts if p and p[0].isalpha()]
            if letters and initials and initials[0] == letters[0]:
                # Check if `letters` is a subsequence of `initials`
                it = iter(initials)
                if all(ch in it for ch in letters):
                    return " ".join(cand)
    # Fallback: take at most len(letters) trailing non-stopword tokens
    fallback = words[-min(len(words), max(len(letters), 1)) :]
    while len(fallback) > 1 and fallback[0].lower() in {"a", "an", "the", "of", "in", "on", "for", "to", "by", "with", "before", "after", "and", "or", "is", "are", "was", "were", "used"}:
        fallback = fallback[1:]
    return " ".join(fallback)


def detect_acronyms_and_variants(sentences: list[dict[str, Any]]) -> dict[str, Any]:
    """Scan acronyms (first-use & re-definition) and hyphenation/casing terminology drift."""
    acronym_paren_re = re.compile(r"[\(（]([A-Z][A-Z0-9\-]{1,7})s?[\)）]")
    acronym_use_re = re.compile(r"\b([A-Z][A-Z0-9]{1,6})s?\b")

    first_seen: dict[str, tuple[int, int, str]] = {}
    definitions: dict[str, list[dict[str, Any]]] = defaultdict(list)
    occurrences: Counter[str] = Counter()

    for s_idx, s in enumerate(sentences):
        sid = s["sentence_id"]
        # Strip LaTeX commands and citation keys before scanning acronyms (preserving length/order)
        clean = INLINE_FORMULA_RE.sub(lambda m: " " * len(m.group(0)), s["original"])
        clean = LATEX_CITE_RE.sub(lambda m: " " * len(m.group(0)), clean)
        clean = LATEX_REF_RE.sub(lambda m: " " * len(m.group(0)), clean)

        def_spans: dict[str, list[tuple[int, int]]] = defaultdict(list)
        for m in acronym_paren_re.finditer(clean):
            acr = m.group(1)
            if acr in ROMAN_NUMERALS:
                continue
            prefix = clean[: m.start()]
            expansion = _extract_acronym_expansion(prefix, acr)
            if expansion:
                definitions[acr].append(
                    {
                        "sentence_id": sid,
                        "expansion": expansion,
                        "_pos": (s_idx, m.start(1)),
                    }
                )
                def_spans[acr].append((m.start(1), m.end(1)))

        for m in acronym_use_re.finditer(clean):
            acr = m.group(1)
            if acr in ROMAN_NUMERALS or acr in UNIT_CANONICAL_MAP.values():
                continue
            occurrences[acr] += 1
            if acr not in first_seen:
                first_seen[acr] = (s_idx, m.start(1), sid)

    acronym_issues: list[dict[str, Any]] = []
    acronym_inventory: list[dict[str, Any]] = []
    for acr, count in sorted(occurrences.items()):
        defs_raw = definitions.get(acr, [])
        first_s_idx, first_char_idx, first_sid = first_seen[acr]
        defs_public = [{"sentence_id": d["sentence_id"], "expansion": d["expansion"]} for d in defs_raw]
        first_def_pos = defs_raw[0]["_pos"] if defs_raw else None
        used_before_def = bool(first_def_pos is not None and (first_s_idx, first_char_idx) < first_def_pos)
        acronym_inventory.append(
            {
                "acronym": acr,
                "count": count,
                "first_sentence_id": first_sid,
                "definitions": defs_public,
                "is_universal": acr in UNIVERSAL_ACRONYMS,
            }
        )
        if acr not in UNIVERSAL_ACRONYMS:
            if not defs_raw:
                acronym_issues.append(
                    {
                        "type": "undefined_acronym",
                        "acronym": acr,
                        "first_sentence_id": first_sid,
                        "count": count,
                        "detail": f"Acronym '{acr}' used {count} time(s) starting at {first_sid} without explicit full-form definition.",
                    }
                )
            elif used_before_def:
                acronym_issues.append(
                    {
                        "type": "used_before_definition",
                        "acronym": acr,
                        "first_sentence_id": first_sid,
                        "defined_at": defs_raw[0]["sentence_id"],
                        "detail": f"Acronym '{acr}' appears at {first_sid} before its first definition at {defs_raw[0]['sentence_id']}.",
                    }
                )
        if len(defs_raw) > 1:
            acronym_issues.append(
                {
                    "type": "redundant_redefinition",
                    "acronym": acr,
                    "definitions": defs_public,
                    "detail": f"Acronym '{acr}' is defined {len(defs_raw)} times ({', '.join(d['sentence_id'] for d in defs_raw)}).",
                }
            )

    # Scan hyphenation vs space-separated bigrams / compound words (e.g. `electro-adhesion` vs `electroadhesion`,
    # `wall-climbing` vs `wall climbing`) AND mid-sentence pure case-only terminology drift
    full_prose = "\n".join(
        INLINE_FORMULA_RE.sub(" ", s["original"]).replace("\u00a0", " ") for s in sentences
    )
    hyphenated = re.findall(r"\b([A-Za-z]{3,15})-([A-Za-z]{3,15})\b", full_prose)
    variant_clusters: list[dict[str, Any]] = []
    seen_keys: set[str] = set()
    for p1, p2 in hyphenated:
        key = (p1 + p2).lower()
        if key in seen_keys:
            continue
        hyph_pat = re.compile(rf"\b{re.escape(p1)}-{re.escape(p2)}\b", re.IGNORECASE)
        spaced_pat = re.compile(rf"\b{re.escape(p1)}\s+{re.escape(p2)}\b", re.IGNORECASE)
        joined_pat = re.compile(rf"\b{re.escape(p1)}{re.escape(p2)}\b", re.IGNORECASE)

        forms: dict[str, int] = {}
        for pat in (hyph_pat, spaced_pat, joined_pat):
            for m in pat.finditer(full_prose):
                surface = re.sub(r"\s+", " ", m.group(0))
                forms[surface.lower()] = forms.get(surface.lower(), 0) + 1
        if len(forms) > 1:
            seen_keys.add(key)
            variant_clusters.append(
                {
                    "concept_key": key,
                    "observed_forms": forms,
                    "detail": f"Inconsistent spelling/hyphenation variants detected: {forms}",
                }
            )

    # Mid-sentence case-only drift (e.g. `Electroadhesion` vs `electroadhesion` away from sentence start)
    mid_case_forms: dict[str, Counter[str]] = defaultdict(Counter)
    for s in sentences:
        clean_s = INLINE_FORMULA_RE.sub(" ", s["original"])
        clean_s = LATEX_CITE_RE.sub(" ", clean_s)
        clean_s = LATEX_REF_RE.sub(" ", clean_s)
        clean_s = re.sub(r"\\[a-zA-Z]+\*?(?:\[[^\]]*\])?(?:\{[^{}]*\})?", " ", clean_s)
        for m in re.finditer(r"\b([A-Za-z]{5,})\b", clean_s):
            word = m.group(1)
            # Ignore sentence-initial words (only whitespace/quotes/opening punctuation before)
            if not clean_s[: m.start()].strip(" \t\r\n\"'([（【"):
                continue
            # Ignore all-caps acronyms
            if word.isupper():
                continue
            mid_case_forms[word.lower()][word] += 1

    for low_key, form_cnt in sorted(mid_case_forms.items()):
        if low_key in seen_keys:
            continue
        has_lower = any(w.islower() for w in form_cnt)
        has_cap = any(w[0].isupper() for w in form_cnt)
        if len(form_cnt) > 1 and has_lower and has_cap:
            seen_keys.add(low_key)
            variant_clusters.append(
                {
                    "concept_key": low_key,
                    "observed_forms": dict(form_cnt),
                    "detail": f"Inconsistent mid-sentence capitalization variants detected: {dict(form_cnt)}",
                }
            )

    return {
        "acronyms": acronym_inventory,
        "acronym_issues": acronym_issues,
        "variant_clusters": variant_clusters,
    }


def detect_language_mix(raw_text: str) -> str:
    zh_chars = len(re.findall(r"[\u4e00-\u9fff]", raw_text))
    en_words = len(re.findall(r"\b[A-Za-z]{2,}\b", raw_text))
    if zh_chars > 20 and en_words > 30:
        return "bilingual_zh_en"
    if zh_chars > 20:
        return "zh"
    return "en"


def build_skeleton_ledger(profile: dict[str, Any]) -> dict[str, Any]:
    """Generate a pre-populated `polish_ledger.json` skeleton so edits stay 100% aligned."""
    entries: list[dict[str, Any]] = []
    for sent in profile["sentences"]:
        entries.append(
            {
                "sentence_id": sent["sentence_id"],
                "section": sent["section"],
                "action": "unchanged",
                "original": sent["original"],
                "polished": sent["original"],
                "edit_types": [],
                "rationale": "",
                "requires_author_confirmation": False,
                "author_confirmation_note": "",
            }
        )
    return {
        "manuscript_source": profile["source_file"],
        "target_register": profile["target_register"],
        "language": profile["language"],
        "global_notes": "Skeleton generated by pre_scan_manuscript.py. Update 'action', 'polished', 'edit_types', and 'rationale' for modified sentences.",
        "entries": entries,
    }


def scan_manuscript_file(
    input_path: Path,
    register: str = "auto",
) -> dict[str, Any]:
    raw_bytes = input_path.read_bytes()
    raw_text = raw_bytes.decode("utf-8-sig", errors="replace")
    suffix = input_path.suffix.lower()
    is_latex = suffix == ".tex" or ("\\documentclass" in raw_text or "\\begin{document}" in raw_text or "\\cite{" in raw_text)

    if register == "auto":
        target_register = infer_manuscript_register(raw_text)
        register_inferred = True
    else:
        target_register = register
        register_inferred = False

    blocks = decompose_manuscript(raw_text, is_latex=is_latex)
    flat_sentences: list[dict[str, Any]] = []
    total_anchors = Counter()
    total_hedges = Counter()
    total_style_issues = 0

    for b in blocks:
        if b["type"] != "prose":
            continue
        for s in b["sentences"]:
            anchors = extract_protected_anchors(s["original"])
            hedges = detect_epistemic_hedges(s["original"])
            diagnostics = scan_style_diagnostics(s["original"], target_register=target_register)

            for k, v in anchors.items():
                total_anchors[k] += len(v)
            for k, v in hedges.items():
                total_hedges[k] += len(v)
            total_style_issues += len(diagnostics)

            enriched = {
                "sentence_id": s["sentence_id"],
                "block_id": b["block_id"],
                "section": b["section"],
                "original": s["original"],
                "protected_anchors": anchors,
                "epistemic_hedges": hedges,
                "style_diagnostics": diagnostics,
            }
            flat_sentences.append(enriched)

    term_scan = detect_acronyms_and_variants(flat_sentences)
    language = detect_language_mix(raw_text)

    return {
        "source_file": input_path.as_posix(),
        "format": "latex" if is_latex else ("markdown" if suffix == ".md" else "plain_text"),
        "language": language,
        "target_register": target_register,
        "register_inferred": register_inferred,
        "char_count": len(raw_text),
        "prose_block_count": sum(1 for b in blocks if b["type"] == "prose"),
        "passthrough_block_count": sum(1 for b in blocks if b["type"] == "passthrough"),
        "sentence_count": len(flat_sentences),
        "anchor_totals": {
            "numbers_and_units": total_anchors["numbers_and_units"],
            "formulas": total_anchors["formulas"],
            "citations": total_anchors["citations"],
            "cross_refs": total_anchors["cross_refs"],
        },
        "hedging_totals": {
            "level1_tentative": total_hedges["level1_tentative"],
            "level2_conditional_correlational": total_hedges["level2_conditional_correlational"],
            "level3_strong_causal": total_hedges["level3_strong_causal"],
        },
        "diagnostic_summary": {
            "style_and_chinglish_issue_count": total_style_issues,
            "acronym_issue_count": len(term_scan["acronym_issues"]),
            "terminology_variant_cluster_count": len(term_scan["variant_clusters"]),
        },
        "terminology_scan": term_scan,
        "sentences": flat_sentences,
        "blocks": blocks,
    }


def render_prescan_markdown(profile: dict[str, Any]) -> str:
    """Render a compact LLM-friendly sentence & diagnostic table so the agent never needs to parse huge JSON."""
    tscan = profile.get("terminology_scan") or {}
    lines: list[str] = [
        f"# Manuscript Pre-Scan Summary (`{profile.get('source_file')}`)",
        "",
        f"- **Format**: `{profile.get('format')}` | **Language**: `{profile.get('language')}` | "
        f"**Target Register**: `{profile.get('target_register')}` (inferred=`{profile.get('register_inferred')}`)",
        f"- **Sentences**: `{profile.get('sentence_count')}` | "
        f"**Protected Anchors**: `{profile.get('anchor_totals')}` | "
        f"**Hedging Baseline**: `{profile.get('hedging_totals')}`",
        f"- **Pre-Scan Diagnostics**: `{profile.get('diagnostic_summary')}`",
        "",
    ]

    if tscan.get("acronym_issues") or tscan.get("variant_clusters"):
        lines.extend(["## 1. Document-Wide Terminology & Acronym Issues", ""])
        for ai in tscan.get("acronym_issues") or []:
            lines.append(f"- **[{ai.get('type')}]** `{ai.get('acronym')}`: {ai.get('detail')}")
        for vc in tscan.get("variant_clusters") or []:
            lines.append(f"- **[variant_drift]** `{vc.get('concept_key')}`: {vc.get('observed_forms')}")
        lines.append("")

    lines.extend(["## 2. Sentence-by-Sentence Index (Edit ONLY Sentences That Need Improvement)", ""])
    cur_sec = None
    for s in profile.get("sentences") or []:
        if s.get("section") != cur_sec:
            cur_sec = s.get("section")
            lines.append(f"### Section: {cur_sec}")
        sid = s["sentence_id"]
        orig = s["original"]
        anc = s.get("protected_anchors") or {}
        anc_tags = []
        for k in ("numbers_and_units", "formulas", "citations", "cross_refs"):
            vals = [x["raw"] for x in anc.get(k) or []]
            if vals:
                anc_tags.append(f"{k}={vals}")
        hedges = s.get("epistemic_hedges") or {}
        h_tags = [f"{lv}:{vals}" for lv, vals in hedges.items() if vals]
        diags = s.get("style_diagnostics") or []
        d_tags = [f"{d['category']}({d['matched']})" for d in diags]
        lines.append(f"- **`{sid}`**: {orig}")
        meta_bits = []
        if anc_tags:
            meta_bits.append("FROZEN[" + "; ".join(anc_tags) + "]")
        if h_tags:
            meta_bits.append("HEDGES[" + "; ".join(h_tags) + "]")
        if d_tags:
            meta_bits.append("ISSUES[" + "; ".join(d_tags) + "]")
        if meta_bits:
            lines.append("  - " + " | ".join(meta_bits))
    lines.append("")
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Pre-scan an academic manuscript to freeze factual anchors, hedging levels, and terminology diagnostics."
    )
    parser.add_argument("--input", required=True, help="Path to source manuscript (.txt, .md, .tex).")
    parser.add_argument(
        "--register",
        choices=["auto", *SUPPORTED_REGISTERS],
        default="auto",
        help="Target academic register (default: auto-infer).",
    )
    parser.add_argument("--out", required=True, help="Output path for manuscript_profile.json.")
    parser.add_argument(
        "--out-md",
        default=None,
        help="Optional output path for compact LLM-readable pre_scan_summary.md.",
    )
    parser.add_argument(
        "--skeleton-ledger",
        default=None,
        help="Optional path to emit a pre-populated polish_ledger.json skeleton.",
    )
    parser.add_argument(
        "--allow-meta-file",
        action="store_true",
        help="Allow scanning challenge/meta filenames such as task.md or case.json.",
    )
    args = parser.parse_args()

    input_path = Path(args.input)
    if not input_path.exists():
        print(
            json.dumps(
                {"status": "error", "error": "INPUT_NOT_FOUND", "detail": f"Input manuscript not found: {input_path.as_posix()}"},
                ensure_ascii=False,
            ),
            file=sys.stderr,
        )
        return 2
    if input_path.is_dir():
        print(
            json.dumps(
                {"status": "error", "error": "INPUT_IS_DIRECTORY", "detail": f"Expected a manuscript file, got directory: {input_path.as_posix()}"},
                ensure_ascii=False,
            ),
            file=sys.stderr,
        )
        return 2
    if not args.allow_meta_file and input_path.name.lower() in META_FILENAMES:
        print(
            json.dumps(
                {
                    "status": "error",
                    "error": "META_FILE_BLOCKED",
                    "detail": f"Refusing to scan challenge/meta file '{input_path.name}' as a manuscript. Select the actual manuscript file (or pass --allow-meta-file if truly intended).",
                },
                ensure_ascii=False,
            ),
            file=sys.stderr,
        )
        return 2
    if not args.allow_meta_file and input_path.suffix.lower() not in ALLOWED_MANUSCRIPT_EXTS:
        print(
            json.dumps(
                {
                    "status": "error",
                    "error": "UNSUPPORTED_MANUSCRIPT_EXTENSION",
                    "detail": f"Refusing to scan non-manuscript extension '{input_path.suffix}' ({input_path.name}). Supported manuscript extensions: {sorted(ALLOWED_MANUSCRIPT_EXTS)} (or pass --allow-meta-file).",
                },
                ensure_ascii=False,
            ),
            file=sys.stderr,
        )
        return 2
    if not args.allow_meta_file:
        preview_text = input_path.read_bytes()[:16384].decode("utf-8-sig", errors="replace")
        meta_reason = _looks_like_meta_or_spec(preview_text)
        if meta_reason:
            print(
                json.dumps(
                    {
                        "status": "error",
                        "error": "META_CONTENT_BLOCKED",
                        "detail": f"Refusing to scan '{input_path.name}' as a manuscript because it {meta_reason} (pass --allow-meta-file if truly intended).",
                    },
                    ensure_ascii=False,
                ),
                file=sys.stderr,
            )
            return 2

    def _same_path(a: Path, b: Path) -> bool:
        if a.resolve() == b.resolve():
            return True
        if a.exists() and b.exists():
            try:
                return os.path.samefile(a, b)
            except OSError:
                return False
        return False

    out_path = Path(args.out)
    planned_outs: list[tuple[str, Path]] = [("--out", out_path)]
    if args.out_md:
        planned_outs.append(("--out-md", Path(args.out_md)))
    if args.skeleton_ledger:
        planned_outs.append(("--skeleton-ledger", Path(args.skeleton_ledger)))

    for flag, p_out in planned_outs:
        if _same_path(p_out, input_path):
            print(
                json.dumps(
                    {
                        "status": "error",
                        "error": "OUTPUT_PATH_COLLISION",
                        "detail": f"{flag} ({p_out.as_posix()}) collides with --input ({input_path.as_posix()}).",
                    },
                    ensure_ascii=False,
                ),
                file=sys.stderr,
            )
            return 2

    for idx_a in range(len(planned_outs)):
        for idx_b in range(idx_a + 1, len(planned_outs)):
            flag_a, p_a = planned_outs[idx_a]
            flag_b, p_b = planned_outs[idx_b]
            if _same_path(p_a, p_b):
                print(
                    json.dumps(
                        {
                            "status": "error",
                            "error": "OUTPUT_PATH_COLLISION",
                            "detail": f"{flag_a} ({p_a.as_posix()}) collides with {flag_b} ({p_b.as_posix()}).",
                        },
                        ensure_ascii=False,
                    ),
                    file=sys.stderr,
                )
                return 2

    profile = scan_manuscript_file(input_path, register=args.register)
    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(profile, ensure_ascii=False, indent=2), encoding="utf-8")

    if args.out_md:
        md_path = Path(args.out_md)
        md_path.parent.mkdir(parents=True, exist_ok=True)
        md_path.write_text(render_prescan_markdown(profile), encoding="utf-8")

    if args.skeleton_ledger:
        skel_path = Path(args.skeleton_ledger)
        skel_path.parent.mkdir(parents=True, exist_ok=True)
        skel = build_skeleton_ledger(profile)
        skel_path.write_text(json.dumps(skel, ensure_ascii=False, indent=2), encoding="utf-8")

    print(
        json.dumps(
            {
                "status": "ok",
                "source_file": profile["source_file"],
                "format": profile["format"],
                "language": profile["language"],
                "target_register": profile["target_register"],
                "register_inferred": profile["register_inferred"],
                "sentence_count": profile["sentence_count"],
                "anchor_totals": profile["anchor_totals"],
                "hedging_totals": profile["hedging_totals"],
                "diagnostic_summary": profile["diagnostic_summary"],
                "out": out_path.as_posix(),
                "out_md": Path(args.out_md).as_posix() if args.out_md else None,
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
