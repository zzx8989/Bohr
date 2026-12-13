#!/usr/bin/env python3
"""Multi-format scientific paper structure, fine-grained anchor, and boundary extractor.

Zero mandatory third-party pip dependencies (Python 3.9+ stdlib).
For PDF inputs, adaptively selects:
  1. PyMuPDF (`fitz`) if preinstalled
  2. Pure-Python `pypdf` (`cm @ tm` layout-aware two-column + PUA Symbol recovery) if preinstalled
  3. Poppler `pdftotext` CLI if available on PATH
Also natively parses Markdown (`.md`), JATS XML (`.xml`/`.nxml`), LaTeX (`.tex`),
structured JSON (`.json`), and plain text (`.txt`).

Outputs `paper_skeleton.json` (and optional `--out-md` summary) containing:
  - Native section hierarchy (`sections`) in original argumentative order (never forced into templates)
  - Fine-grained anchored paragraphs (`paragraphs`: `P-0001`.. with physical/printed page or XML id / line range)
  - Figures and tables (`figures_and_tables`: `FIG-001`.., `TAB-001`.. with alias map and extracted rows)
  - Quantitative finding sentence candidates (`quantitative_candidates`)
  - Validity precondition, assumption, and limitation sentence candidates (`condition_and_limit_candidates`)
  - Honest degradation & layout warnings (`skeleton_warnings`)
"""

from __future__ import annotations

import sys

sys.dont_write_bytecode = True

import argparse
import importlib.util
import math
import re
import shutil
import statistics
import subprocess
import xml.etree.ElementTree as ET
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from notes_common import (  # noqa: E402
    NotesDataError,
    atomic_write_text,
    read_text_loss_checked,
    require_dict,
    strict_json_dumps,
    strict_json_read,
)

# ---------------------------------------------------------------------------
# Text cleaning, ligature normalization, and PUA Symbol recovery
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
    "\uf020": " ", "\uf022": "∀", "\uf024": "∃", "\uf025": "%", "\uf027": "′",
    "\uf028": "(", "\uf029": ")", "\uf02a": "×", "\uf02b": "+", "\uf02c": ",",
    "\uf02d": "−", "\uf02e": ".", "\uf02f": "/", "\uf03a": ":", "\uf03b": ";",
    "\uf03c": "<", "\uf03d": "=", "\uf03e": ">", "\uf040": "≅", "\uf044": "Δ",
    "\uf046": "Φ", "\uf047": "Γ", "\uf04c": "Λ", "\uf050": "Π", "\uf051": "Θ",
    "\uf053": "Σ", "\uf055": "Υ", "\uf057": "Ω", "\uf058": "Ξ", "\uf059": "Ψ",
    "\uf05b": "[", "\uf05d": "]", "\uf05e": "^", "\uf05f": "_", "\uf061": "α",
    "\uf062": "β", "\uf063": "χ", "\uf064": "δ", "\uf065": "ε", "\uf066": "φ",
    "\uf067": "γ", "\uf068": "η", "\uf069": "ι", "\uf06a": "ϕ", "\uf06b": "κ",
    "\uf06c": "λ", "\uf06d": "μ", "\uf06e": "ν", "\uf06f": "ο", "\uf070": "π",
    "\uf071": "θ", "\uf072": "ρ", "\uf073": "σ", "\uf074": "τ", "\uf075": "υ",
    "\uf076": "ϖ", "\uf077": "ω", "\uf078": "ξ", "\uf079": "ψ", "\uf07a": "ζ",
    "\uf07b": "{", "\uf07c": "|", "\uf07d": "}", "\uf07e": "~", "\uf0a3": "≤",
    "\uf0a5": "∞", "\uf0ab": "↔", "\uf0ac": "←", "\uf0ad": "↑", "\uf0ae": "→",
    "\uf0af": "↓", "\uf0b0": "°", "\uf0b1": "±", "\uf0b2": "″", "\uf0b3": "≥",
    "\uf0b4": "×", "\uf0b5": "∝", "\uf0b6": "∂", "\uf0b7": "•", "\uf0b8": "÷",
    "\uf0b9": "≠", "\uf0ba": "≡", "\uf0bb": "≈", "\uf0bc": "…", "\uf0c5": "⊕",
    "\uf0c6": "∅", "\uf0ce": "∈", "\uf0cf": "∉", "\uf0d0": "∠", "\uf0d1": "∇",
    "\uf0d6": "√", "\uf0d7": "⋅", "\uf0de": "⇒", "\uf0e5": "∑", "\uf0ec": "{",
    "\uf0ed": "|", "\uf0ee": "}", "\uf0ef": "|", "\uf0f2": "∫",
}

_PUA_RE = re.compile(r"[\ue000-\uf8ff]")
_KERNING_RUN_RE = re.compile(r"(?:(?<![A-Za-z0-9])[A-Za-z](?: [A-Za-z]){3,}(?![A-Za-z0-9]))")
_COMMON_SHORT_WORDS = {
    "a", "an", "as", "at", "be", "by", "do", "for", "from", "if", "in", "is", "it",
    "of", "on", "or", "so", "the", "to", "up", "we", "and", "are", "but", "can", "had",
    "has", "not", "our", "out", "per", "see", "set", "two", "use", "via", "was", "with",
    "that", "this", "then", "than", "were", "when", "used", "into", "over", "each",
    "both", "fig", "figure", "table", "walls", "wall", "shows", "show", "within",
    "avoid", "applied", "membrane", "electrode", "electrodes", "voltage", "between",
}


def clean_scientific_text(text: str, repair_kerning: bool = True) -> tuple[str, dict[str, Any]]:
    """Normalize ligatures, recover PUA Symbol glyphs, and conservatively fix kerning splits."""
    lig_cnt = 0
    chars: list[str] = []
    for ch in text:
        if ch in LIGATURE_MAP:
            lig_cnt += 1
            chars.append(LIGATURE_MAP[ch])
        else:
            chars.append(ch)
    s = re.sub(r"[ \t]+", " ", "".join(chars))

    pua_replaced = 0
    unmapped_pua: dict[str, int] = {}

    def _sub_pua(m: re.Match[str]) -> str:
        nonlocal pua_replaced
        ch = m.group(0)
        if ch in PUA_SYMBOL_MAP:
            pua_replaced += 1
            return PUA_SYMBOL_MAP[ch]
        code = f"U+{ord(ch):04X}"
        unmapped_pua[code] = unmapped_pua.get(code, 0) + 1
        return ch

    s = _PUA_RE.sub(_sub_pua, s)
    kern_repairs = 0
    if repair_kerning:
        s, c1 = re.subn(r"(?<=\d)\s*\.\s*(?=\d)", ".", s)
        s, c2 = re.subn(r"(?<=[a-z0-9])\.(?=[A-Z][a-z])", ". ", s)
        kern_repairs += c1 + c2

        def _collapse_run(m: re.Match[str]) -> str:
            nonlocal kern_repairs
            seg = m.group(0)
            joined = seg.replace(" ", "")
            if len(joined) >= 5 or joined.lower() in _COMMON_SHORT_WORDS:
                kern_repairs += 1
                return joined
            return seg

        s = _KERNING_RUN_RE.sub(_collapse_run, s)

        def _fix_small_caps(m: re.Match[str]) -> str:
            nonlocal kern_repairs
            kern_repairs += 1
            return m.group(1) + m.group(2)

        s = re.sub(r"\b([A-Z])\s+([A-Z]{2,})\b", _fix_small_caps, s)
        s = re.sub(r"\s+([,;:])", r"\1", s)

    s = re.sub(r"\s{2,}", " ", s).strip()
    return s, {
        "ligatures_normalized": lig_cnt,
        "pua_replaced": pua_replaced,
        "unmapped_pua": unmapped_pua,
        "kerning_repairs": kern_repairs,
    }


def join_wrapped_lines(lines: list[str]) -> tuple[str, int]:
    """Join wrapped lines while removing soft line-break hyphens and preserving compound hyphens."""
    if not lines:
        return "", 0
    dehy = 0
    buf = ""
    compound_prefixes = {
        "additive", "non", "self", "multi", "high", "low", "two", "three",
        "double", "single", "cross", "inter", "intra", "quasi", "semi", "co",
    }
    for raw in lines:
        line = raw.strip()
        if not line:
            continue
        if not buf:
            buf = line
            continue
        if re.search(r"[a-z]{2}-$", buf) and re.match(r"^[a-z]", line):
            prefix_word = buf.rstrip("-").split()[-1].lower() if buf.rstrip("-").split() else ""
            if prefix_word in compound_prefixes:
                buf = buf + line
            else:
                buf = buf[:-1] + line
                dehy += 1
        elif buf.endswith("-") and not buf.endswith("--") and re.match(r"^[a-z]", line):
            prefix_word = buf.rstrip("-").split()[-1].lower() if buf.rstrip("-").split() else ""
            if prefix_word in compound_prefixes:
                buf = buf + line
            else:
                buf = buf[:-1] + line
                dehy += 1
        else:
            buf = buf + " " + line
    return re.sub(r"\s{2,}", " ", buf).strip(), dehy


# ---------------------------------------------------------------------------
# Heading, Caption, Number, Quant & Condition Candidate Patterns
# ---------------------------------------------------------------------------

NON_CORE_SECTION_RE = re.compile(
    r"^(?:\d+(?:\.\d+)*\.?\s+|[IVXLCDM]+\.\s+)?(?:"
    r"References(?:\s+and\s+Notes)?|Bibliography|Acknowledgments?|Acknowledgements?|"
    r"Author\s+Contributions?|Competing\s+Interests?|Conflict\s+of\s+Interest|"
    r"Funding|Data\s+Availability|Supplementary\s+Materials?|Appendix|Appendices|"
    r"参考文献|致\s*谢|作者贡献|利益冲突|附录"
    r")\b",
    re.IGNORECASE,
)

FIRST_REAL_SECTION_RE = re.compile(
    r"^(?:"
    r"Abstract|ABSTRACT|摘\s*要|"
    r"(?:1\.?|I\.)\s*(?:Introduction|INTRODUCTION|引\s*言|绪\s*论)|"
    r"Introduction|INTRODUCTION|引\s*言"
    r")\b"
)

SECTION_HEADING_RE = re.compile(
    r"^(?:"
    r"(?:[IVXLCDM]+\.\s+[A-Z])|"
    r"(?:[A-Z]\.\s+[A-Z])|"
    r"(?:\d+(?:\.\d+){0,3}\.?\s+[A-Z\u4e00-\u9fff])|"
    r"(?:[一二三四五六七八九十]+[、.]\s*[\u4e00-\u9fff])|"
    r"(?:Abstract|ABSTRACT|Introduction|INTRODUCTION|Background|BACKGROUND|"
    r"Related\s+Work|RELATED\s+WORK|Materials?\s+and\s+Methods?|MATERIALS?\s+AND\s+METHODS?|"
    r"Methods?|METHODS?|Methodology|METHODOLOGY|Experimental(?:\s+Setup|\s+Results|\s+Design)?|"
    r"Results?(?:\s+and\s+Discussion)?|RESULTS?(?:\s+AND\s+DISCUSSION)?|"
    r"Discussion|DISCUSSION|Conclusion(?:s)?|CONCLUSION(?:S)?|"
    r"Limitations?|LIMITATIONS?|Future\s+Work|FUTURE\s+WORK|"
    r"Acknowledgments?|ACKNOWLEDGMENTS?|References(?:\s+and\s+Notes)?|REFERENCES(?:\s+AND\s+NOTES)?|"
    r"Appendix|APPENDIX|摘\s*要|引\s*言|研究方法|实验结果|讨论|结\s*论|局限性|参考文献)\b"
    r")"
)

POST_REF_HEADING_RE = re.compile(
    r"^(?:Appendix|APPENDIX|Acknowledgments?|ACKNOWLEDGMENTS?|Supplementary|Materials?\s+and\s+Methods?|MATERIALS?\s+AND\s+METHODS?)\b",
    re.IGNORECASE,
)

CAPTION_RE = re.compile(
    r"^(?:(Fig(?:ure)?\.?\s*S?\d+)(?:\s*[.:：]\s*|\s+(?=[A-Z(]))|(TABLE\s+[IVXLCDM0-9]+|Table\s+S?\d+)(?:\s*[.:：]\s*|\s+(?=[A-Z(]))|(图\s*\d+|表\s*\d+))"
)
CAPTION_BODY_VERB_RE = re.compile(
    r"^Fig(?:ure)?\.?\s*S?\d+[A-Za-z]?\s+(?:shows?|illustrates?|depicts?|plots?|presents?|demonstrates?|compares?|gives?|summarizes?|is\s|are\s|can\s|in\s)\b",
    re.IGNORECASE,
)

EQ_NUM_RE = re.compile(r"(?:\s|^)\((\d{1,3}[a-z]?)\)\s*$")
REF_START_RE = re.compile(r"^(?:\[(\d{1,4})\]|(\d{1,4})\s*\.)\s+\S")

COVER_KEYWORDS = (
    "citation (version of record)",
    "open access books",
    "terms of service",
    "use of think article",
    "use of this article is subject",
)
WATERMARK_KEYWORDS = (
    "downloaded from https://",
    "downloaded from http://",
    "authorized licensed use limited to",
)

# Numeric token extraction for deterministic grounding checks
NUMERIC_TOKEN_RE = re.compile(
    r"(?<![A-Za-z0-9_])[-−+]?\d+(?:,\d{3})*(?:\.\d+)?(?:[eE][-+]?\d+)?(?![A-Za-z0-9_])"
)

# Sentence-level quantitative measurement cues
QUANT_SENTENCE_RE = re.compile(
    r"(?:"
    r"\b\d+(?:\.\d+)?\s*(?:%|±|kV|V|mV|mA|μA|A|W|mW|N|mN|kN|g|kg|mg|mm|cm|m|μm|nm|"
    r"s|ms|μs|Hz|kHz|MHz|Pa|kPa|MPa|GPa|°|°C|K|rad|rpm|dB|Ω|MΩ|pF|nF|μF|"
    r"mm/s|cm/s|m/s|body\s+lengths?(?:\s*/\s*s|\s+per\s+second)?|N/cm\^?2|W/kg|J/g|fold|times)\b|"
    r"\bp\s*[<≤=>]\s*0\.\d+\b|"
    r"\bR\^?2\s*[=≈]\s*0\.\d+\b|"
    r"\b(?:accuracy|precision|recall|F1|AUC|RMSE|MAE|speed|velocity|payload|weight|force|pressure|voltage|power|efficiency)\b[^.!?。！？]{0,45}\b\d+(?:\.\d+)?"
    r")",
    re.IGNORECASE,
)

# Sentence-level precondition, assumption, scope regime, and limitation cues
CONDITION_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    (
        "precondition",
        re.compile(
            r"(?:\b(?:assuming|assumption|assumes|under\s+(?:the\s+)?(?:condition|assumption|regime|applied|indoor|dry|clean|flat|smooth)|"
            r"provided\s+that|prerequisite|only\s+(?:when|if|valid|applicable|holds)|valid\s+(?:for|under|when|within)|"
            r"require[sd]?\s+to\s+maintain|in\s+order\s+to\s+avoid|to\s+prevent\s+(?:breakdown|peeling|slipping|detachment)|"
            r"when\s+(?:the\s+)?(?:applied\s+)?voltage\s+is|at\s+an?\s+(?:applied\s+|driving\s+)?(?:voltage|frequency|humidity|roughness)\s+of)\b|"
            r"(?:前提|假设|假定|仅当|仅在|成立条件|适用条件|必须满足|在.{1,16}条件下))",
            re.IGNORECASE,
        ),
    ),
    (
        "limitation",
        re.compile(
            r"(?:\b(?:limitation|limited\s+(?:to|by)|restrict(?:ed|s)?\s+to|bottleneck|drawback|shortcoming|"
            r"however,\s+(?:the|our|this|it|when)|not\s+yet\s+able|unable\s+to|remain[s]?\s+challenging|"
            r"sensitive\s+to|degrade[sd]?\s+(?:on|under|when|with)|slower\s+than|tethered|untethered\s+operation\s+is\s+limited)\b|"
            r"(?:局限|不足|受限于|缺点|瓶颈|尚不能|难以在|尚未考虑|有待进一步))",
            re.IGNORECASE,
        ),
    ),
    (
        "failure_boundary",
        re.compile(
            r"(?:\b(?:fail[s]?\s+(?:when|to|on|under|above|below)|detach(?:es|ed|ment)?|peel(?:s|ing)?\s+off|"
            r"slip(?:s|page|ping)?|dielectric\s+breakdown|saturat(?:es|ion)|threshold|upper\s+bound|lower\s+bound|"
            r"cannot\s+(?:climb|adhere|support|exceed|operate)|exceed(?:s|ing)?\s+the\s+maximum)\b|"
            r"(?:失效|脱落|滑移|击穿|阈值|上限|下限|无法吸附|超过极限))",
            re.IGNORECASE,
        ),
    ),
]

ABBREV_PROTECT_RE = re.compile(
    r"\b(?:Fig|Figs|Eq|Eqs|Ref|Refs|Sec|Secs|Tab|al|et|i\.e|e\.g|vs|ca|cf|Dr|Prof|No|Vol|pp|approx)\.",
    re.IGNORECASE,
)


def split_academic_sentences(text: str) -> list[str]:
    """Split scientific prose into sentences without breaking on abbreviations or decimals."""
    if not text:
        return []
    protected = ABBREV_PROTECT_RE.sub(lambda m: m.group(0).replace(".", "\u2024"), text)
    protected = re.sub(r"(?<=\d)\.(?=\d)", "\u2024", protected)
    raw_parts = re.split(r"(?<=[.!?。！？])\s+", protected)
    out: list[str] = []
    for p in raw_parts:
        restored = p.replace("\u2024", ".").strip()
        if len(restored) >= 15:
            out.append(restored)
    return out


def extract_numbers_from_text(text: str) -> list[str]:
    """Extract normalized numeric strings from a paragraph or table row for provenance checks."""
    nums: list[str] = []
    seen: set[str] = set()
    for m in NUMERIC_TOKEN_RE.finditer(text):
        raw = m.group(0).replace(",", "").replace("−", "-")
        if raw.startswith("+"):
            raw = raw[1:]
        if raw not in seen:
            seen.add(raw)
            nums.append(raw)
    return nums


def parse_heading_number_and_level(title: str, default_level: int = 1) -> tuple[str, int, str]:
    """Extract original section numbering (if any), heading depth level, and clean title."""
    t = title.strip()
    # Arabic hierarchical numbering: "2.1.3 Method", "1. Introduction", "2 Experimental"
    m_num = re.match(r"^(\d+(?:\.\d+){0,3})\.?\s+(.+)$", t)
    if m_num:
        sec_num = m_num.group(1)
        lvl = min(4, sec_num.count(".") + 1)
        return sec_num, lvl, m_num.group(2).strip()

    # Roman numerals: "II. WORKING PRINCIPLE"
    m_rom = re.match(r"^([IVXLCDM]+)\.\s+(.+)$", t)
    if m_rom:
        return m_rom.group(1), 1, m_rom.group(2).strip()

    # Alpha sub-heading: "A. Electrode Design"
    m_alpha = re.match(r"^([A-Z])\.\s+(.+)$", t)
    if m_alpha:
        return m_alpha.group(1), 2, m_alpha.group(2).strip()

    # Chinese numbering: "一、引言"
    m_cn = re.match(r"^([一二三四五六七八九十]+)[、.]\s*(.+)$", t)
    if m_cn:
        return m_cn.group(1), 1, m_cn.group(2).strip()

    return "", default_level, t


def normalize_figure_or_table_aliases(item_id: str, caption: str, kind: str) -> list[str]:
    """Generate canonical and natural aliases (e.g. 'TAB-001', 'Table 1', 'TABLE I') for anchor lookup."""
    aliases = [item_id]
    m = CAPTION_RE.match(caption.strip())
    if m:
        raw_label = (m.group(1) or m.group(2) or m.group(3) or "").strip().rstrip(".:：")
        if raw_label:
            norm_space = re.sub(r"\s+", " ", raw_label)
            aliases.append(norm_space)
            # Also add "Figure X" <-> "Fig. X" equivalence
            m_fig = re.match(r"^Fig(?:ure)?\.?\s*(S?\d+[A-Za-z]?)$", norm_space, re.IGNORECASE)
            if m_fig:
                num = m_fig.group(1)
                for v in (f"Figure {num}", f"Fig. {num}", f"Fig {num}"):
                    if v not in aliases:
                        aliases.append(v)
            m_tab = re.match(r"^Table\s+(S?[IVXLCDM0-9]+[A-Za-z]?)$", norm_space, re.IGNORECASE)
            if m_tab:
                num = m_tab.group(1)
                for v in (f"Table {num}", f"TABLE {num}"):
                    if v not in aliases:
                        aliases.append(v)
    return aliases


# ---------------------------------------------------------------------------
# PDF Layout-Aware Extraction (PyMuPDF `fitz` -> Pure `pypdf` -> `pdftotext`)
# ---------------------------------------------------------------------------

@dataclass
class Span:
    x0: float
    y0: float
    x1: float
    y1: float
    font_size: float
    font_name: str
    is_bold: bool
    is_italic: bool
    is_rotated: bool
    text: str


@dataclass
class LineSegment:
    x0: float
    y0: float
    x1: float
    y1: float
    font_size: float
    is_bold: bool
    is_italic: bool
    is_rotated: bool
    text: str
    raw_text: str
    kerning_flagged: bool = False
    pua_replaced: int = 0
    unmapped_pua: dict[str, int] = field(default_factory=dict)
    sub_super_reconstructed: int = 0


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


def _est_text_width(text: str, font_size: float) -> float:
    w = 0.0
    for ch in text:
        if "\u4e00" <= ch <= "\u9fff":
            w += font_size * 0.92
        elif ch in "il.,:;!'|()[] ":
            w += font_size * 0.25
        elif ch in "mwMW@#":
            w += font_size * 0.65
        else:
            w += font_size * 0.40
    return max(w, font_size * 0.25)


def _extract_drawn_image_boxes_pypdf(page: Any, page_height: float) -> list[list[float]]:
    boxes: list[list[float]] = []
    try:
        contents = page.get_contents()
        if contents is None:
            return boxes
        data = contents.get_data()
    except Exception:
        return boxes
    pattern = re.compile(
        rb"([-+]?\d*\.?\d+)\s+([-+]?\d*\.?\d+)\s+([-+]?\d*\.?\d+)\s+"
        rb"([-+]?\d*\.?\d+)\s+([-+]?\d*\.?\d+)\s+([-+]?\d*\.?\d+)\s+cm\s+(/[A-Za-z0-9_.\-]+)\s+Do"
    )
    for m in pattern.finditer(data):
        try:
            a, _b, _c, d, e, f = [float(x) for x in m.groups()[:6]]
            w, h = abs(a), abs(d)
            if w < 12 or h < 12:
                continue
            y0_top = page_height - (f + (h if d > 0 else 0.0))
            boxes.append([round(e, 1), round(y0_top, 1), round(e + w, 1), round(y0_top + h, 1)])
        except Exception:
            continue
    return boxes


def _extract_page_spans_pypdf(
    page: Any, page_width: float, page_height: float
) -> tuple[list[Span], list[list[float]], str | None]:
    spans: list[Span] = []
    last_pos: dict[str, Any] = {"x1": 0.0, "y_pdf": page_height, "fs": 10.0, "rot": False}
    accumulated_len = 0

    def visitor(text: str, cm: list[float], tm: list[float], font_dict: Any, font_size: float) -> None:
        nonlocal accumulated_len
        if not text:
            return
        stripped = text.strip("\r\n")
        if not stripped:
            return
        font_name = ""
        if font_dict:
            try:
                font_name = str(font_dict.get("/BaseFont", ""))
            except Exception:
                font_name = ""

        is_origin_call = (
            abs(tm[4]) < 1e-6 and abs(tm[5]) < 1e-6
            and abs(cm[4]) < 1e-6 and abs(cm[5]) < 1e-6
            and abs(tm[0] - 1.0) < 1e-6 and abs(tm[1]) < 1e-6
        )
        if is_origin_call:
            if ("\n" in stripped and len(stripped) > 80) or (
                accumulated_len > 150 and len(stripped) >= accumulated_len * 0.6
            ):
                return
            x0 = float(last_pos["x1"])
            y_pdf = float(last_pos["y_pdf"])
            eff_fs = float(last_pos["fs"])
            is_rotated = bool(last_pos["rot"])
        else:
            mat = _mult_mat(tm, cm)
            eff_fs = round(abs(font_size * math.hypot(mat[2], mat[3])), 2)
            if eff_fs < 1.5:
                eff_fs = float(last_pos["fs"])
            x0 = float(mat[4])
            y_pdf = float(mat[5])
            is_rotated = abs(mat[1]) > 0.25 or abs(mat[2]) > 0.25

        clean_chunk = stripped.replace("\n", " ")
        if not clean_chunk.strip():
            return
        est_w = _est_text_width(clean_chunk, eff_fs)
        y_top_base = page_height - y_pdf
        y0 = y_top_base - eff_fs * 0.85
        y1 = max(y0 + 1.0, y_top_base + eff_fs * 0.2)
        x1 = min(page_width, x0 + est_w)
        lower_fn = font_name.lower()
        is_bold = any(k in lower_fn for k in ("bold", "black", "heavy", "medi", ".b"))
        is_italic = any(k in lower_fn for k in ("italic", "oblique", "slant", ".i"))

        spans.append(
            Span(
                x0=x0, y0=y0, x1=x1, y1=y1,
                font_size=eff_fs, font_name=font_name,
                is_bold=is_bold, is_italic=is_italic, is_rotated=is_rotated,
                text=clean_chunk,
            )
        )
        accumulated_len += len(clean_chunk)
        last_pos["x1"] = x1
        last_pos["y_pdf"] = y_pdf
        last_pos["fs"] = eff_fs
        last_pos["rot"] = is_rotated

    try:
        page.extract_text(visitor_text=visitor)
    except Exception as exc:
        return [], [], f"{type(exc).__name__}: {exc}"

    # Repair pypdf 6.x upward tm[5] coordinate-reset collisions within the same column
    if len(spans) >= 20:
        est_gut = _estimate_page_gutter(spans, page_width) or (page_width * 0.5)
        col_max_y: dict[int, float] = {}
        col_y_counts: dict[int, list[float]] = {0: [], 1: []}
        col_shift: dict[int, float] = {0: 0.0, 1: 0.0}
        prev_col: int | None = None
        prev_raw_y: dict[int, float] = {}

        for sp in spans:
            if sp.is_rotated:
                continue
            col = 0 if sp.x0 < est_gut else 1
            raw_y = sp.y0
            if col != prev_col:
                col_shift[col] = 0.0
            elif (
                col in prev_raw_y
                and raw_y < prev_raw_y[col] - max(22.0, sp.font_size * 2.2)
                and col in col_max_y
                and (col_max_y[col] - raw_y) >= max(24.0, sp.font_size * 2.4)
            ):
                line_occupied = (
                    sum(1 for oy in col_y_counts[col] if abs(raw_y - oy) <= max(4.0, sp.font_size * 0.45)) >= 2
                )
                if line_occupied:
                    line_step = max(sp.font_size * 1.32, 11.5)
                    col_shift[col] = (col_max_y[col] + line_step) - raw_y

            shift = col_shift[col]
            if shift > 0.0:
                sp.y0 += shift
                sp.y1 += shift
            col_max_y[col] = max(col_max_y.get(col, sp.y0), sp.y0)
            col_y_counts[col].append(sp.y0)
            prev_raw_y[col] = raw_y
            prev_col = col

    img_boxes = _extract_drawn_image_boxes_pypdf(page, page_height)
    return spans, img_boxes, None


def _extract_page_spans_fitz(page: Any) -> tuple[list[Span], list[list[float]], str | None]:
    spans: list[Span] = []
    img_boxes: list[list[float]] = []
    try:
        data = page.get_text("dict")
        for block in data.get("blocks", []):
            if block.get("type") == 1:
                bbox = block.get("bbox")
                if bbox and (bbox[2] - bbox[0]) >= 12 and (bbox[3] - bbox[1]) >= 12:
                    img_boxes.append([round(float(v), 1) for v in bbox])
                continue
            if block.get("type") != 0:
                continue
            for line in block.get("lines", []):
                line_dir = line.get("dir", (1.0, 0.0))
                is_rotated = abs(float(line_dir[1])) > 0.25
                for sp in line.get("spans", []):
                    txt = sp.get("text", "")
                    if not txt or not txt.strip():
                        continue
                    bbox = sp.get("bbox", [0, 0, 0, 0])
                    flags = int(sp.get("flags", 0))
                    font_name = str(sp.get("font", ""))
                    is_bold = bool(flags & 16) or ("bold" in font_name.lower())
                    is_italic = bool(flags & 2) or ("italic" in font_name.lower())
                    spans.append(
                        Span(
                            x0=float(bbox[0]), y0=float(bbox[1]),
                            x1=float(bbox[2]), y1=float(bbox[3]),
                            font_size=round(float(sp.get("size", 10.0)), 2),
                            font_name=font_name,
                            is_bold=is_bold, is_italic=is_italic, is_rotated=is_rotated,
                            text=txt,
                        )
                    )
    except Exception as exc:
        return [], [], f"{type(exc).__name__}: {exc}"
    return spans, img_boxes, None


def _has_kerning_corruption(text: str) -> bool:
    tokens = text.split()
    if len(tokens) < 6:
        return False
    single_alpha = sum(
        1 for tok in tokens if len(tok) == 1 and tok.isalpha() and tok not in {"a", "A", "I"}
    )
    return single_alpha >= 5 and (single_alpha / len(tokens)) >= 0.45


def _estimate_page_gutter(spans: list[Span], page_width: float) -> float | None:
    left_starts = [s.x0 for s in spans if not s.is_rotated and s.x0 < page_width * 0.25 and len(s.text.strip()) >= 4]
    right_starts = [s.x0 for s in spans if not s.is_rotated and page_width * 0.46 <= s.x0 <= page_width * 0.62 and len(s.text.strip()) >= 4]
    if len(left_starts) >= 8 and len(right_starts) >= 8:
        right_edge = min(statistics.median(right_starts), sorted(right_starts)[max(0, len(right_starts) // 6)])
        return right_edge - 8.0
    return None


def _merge_spans_to_line_segments(spans: list[Span], page_width: float) -> list[LineSegment]:
    if not spans:
        return []
    fs_candidates = [s.font_size for s in spans if 5.0 <= s.font_size <= 16.0 and not s.is_rotated]
    median_fs = statistics.median(fs_candidates) if fs_candidates else 10.0
    y_tol = max(3.0, median_fs * 0.38)
    x_gap_split = max(14.0, median_fs * 1.45)
    est_gutter_x = _estimate_page_gutter(spans, page_width)

    ordered = sorted(spans, key=lambda s: (round((s.y0 + s.y1) * 0.5 / y_tol), s.x0))
    y_bands: list[list[Span]] = []
    for sp in ordered:
        if sp.is_rotated:
            y_bands.append([sp])
            continue
        ym = 0.5 * (sp.y0 + sp.y1)
        placed = False
        for band in reversed(y_bands[-5:]):
            if band[0].is_rotated:
                continue
            band_ym = statistics.mean(0.5 * (b.y0 + b.y1) for b in band)
            if abs(ym - band_ym) <= y_tol:
                band.append(sp)
                placed = True
                break
        if not placed:
            y_bands.append([sp])

    segments: list[LineSegment] = []
    for band in y_bands:
        band.sort(key=lambda s: s.x0)
        sub_groups: list[list[Span]] = [[band[0]]]
        for sp in band[1:]:
            prev = sub_groups[-1][-1]
            grp_x0 = sub_groups[-1][0].x0
            crosses_gutter = (
                est_gutter_x is not None
                and grp_x0 < est_gutter_x - 20.0
                and sp.x0 >= est_gutter_x - 2.0
                and sp.font_size < median_fs * 1.35
                and sub_groups[-1][0].font_size < median_fs * 1.35
            )
            prev_is_sub = sp.font_size <= sub_groups[-1][0].font_size * 0.85
            if crosses_gutter or (sp.x0 - prev.x1 > x_gap_split) or (sp.x0 < grp_x0 - 5.0 and not prev_is_sub):
                sub_groups.append([sp])
            else:
                sub_groups[-1].append(sp)

        for grp in sub_groups:
            normal_fs = max(s.font_size for s in grp)
            normal_ym_list = [0.5 * (s.y0 + s.y1) for s in grp if s.font_size >= normal_fs * 0.82]
            base_ym = statistics.mean(normal_ym_list) if normal_ym_list else 0.5 * (grp[0].y0 + grp[0].y1)

            raw_parts: list[str] = []
            sub_sup_count = 0
            for idx, sp in enumerate(grp):
                chunk = sp.text
                if not chunk:
                    continue
                if idx > 0:
                    prev = grp[idx - 1]
                    gap = sp.x0 - prev.x1
                    sp_ym = 0.5 * (sp.y0 + sp.y1)
                    dy = sp_ym - base_ym
                    is_small = sp.font_size <= normal_fs * 0.78 and len(chunk.strip()) <= 8
                    if is_small and dy > normal_fs * 0.14 and abs(gap) < normal_fs * 0.8:
                        raw_parts.append(f"_{{{chunk.strip()}}}")
                        sub_sup_count += 1
                        continue
                    if is_small and dy < -normal_fs * 0.14 and abs(gap) < normal_fs * 0.8:
                        raw_parts.append(f"^{{{chunk.strip()}}}")
                        sub_sup_count += 1
                        continue
                    if gap > max(1.2, sp.font_size * 0.15) and not (
                        raw_parts and raw_parts[-1].endswith(" ")
                    ) and not chunk.startswith((" ", ",", ".", ";", ":", ")", "]")):
                        raw_parts.append(" ")
                raw_parts.append(chunk)

            raw_text = "".join(raw_parts).strip()
            if not raw_text:
                continue
            cleaned, stats = clean_scientific_text(raw_text, repair_kerning=True)
            if not cleaned:
                continue
            segments.append(
                LineSegment(
                    x0=round(min(s.x0 for s in grp), 1),
                    y0=round(min(s.y0 for s in grp), 1),
                    x1=round(max(s.x1 for s in grp), 1),
                    y1=round(max(s.y1 for s in grp), 1),
                    font_size=round(statistics.median(s.font_size for s in grp), 2),
                    is_bold=any(s.is_bold for s in grp) and sum(len(s.text) for s in grp if s.is_bold) >= 0.5 * len(raw_text),
                    is_italic=all(s.is_italic for s in grp),
                    is_rotated=any(s.is_rotated for s in grp),
                    text=cleaned,
                    raw_text=raw_text,
                    kerning_flagged=_has_kerning_corruption(cleaned),
                    pua_replaced=stats["pua_replaced"],
                    unmapped_pua=stats["unmapped_pua"],
                    sub_super_reconstructed=sub_sup_count,
                )
            )
    segments.sort(key=lambda seg: (round(seg.y0, 1), seg.x0))
    return segments


def _normalize_hf_pattern(text: str) -> str:
    s = re.sub(r"\d+", "#", text.strip())
    return re.sub(r"\s+", " ", s).lower()


def _detect_headers_footers_and_page_map(
    pages_segments: list[list[LineSegment]],
    page_dims: list[tuple[float, float]],
) -> tuple[list[dict[str, Any]], set[tuple[int, int]]]:
    n_pages = len(pages_segments)
    top_patterns: Counter[str] = Counter()
    bot_patterns: Counter[str] = Counter()
    all_patterns: Counter[str] = Counter()
    cand_top: list[tuple[int, int, LineSegment]] = []
    cand_bot: list[tuple[int, int, LineSegment]] = []

    for pidx, segs in enumerate(pages_segments):
        _w, h = page_dims[pidx]
        seen_on_page: set[str] = set()
        for sidx, seg in enumerate(segs):
            pat = _normalize_hf_pattern(seg.text)
            if len(seg.text) <= 160 and pat not in seen_on_page:
                all_patterns[pat] += 1
                seen_on_page.add(pat)
            if seg.y0 < h * 0.085 and len(seg.text) <= 140:
                top_patterns[pat] += 1
                cand_top.append((pidx, sidx, seg))
            elif seg.y1 > h * 0.915 and len(seg.text) <= 140:
                bot_patterns[pat] += 1
                cand_bot.append((pidx, sidx, seg))

    threshold = max(2, int(n_pages * 0.25)) if n_pages >= 4 else 2
    hf_indices: set[tuple[int, int]] = set()
    page_hf: dict[int, list[dict[str, Any]]] = {i: [] for i in range(n_pages)}

    def _is_running_hf(pat: str, count: int) -> bool:
        if count >= threshold or pat == "#":
            return True
        if any(k in pat for k in ("ieee transactions", "vol.", "www.", "copyright", "issn", "sci. robot.")):
            return True
        return False

    for pidx, sidx, seg in cand_top:
        pat = _normalize_hf_pattern(seg.text)
        if _is_running_hf(pat, top_patterns[pat]):
            hf_indices.add((pidx, sidx))
            page_hf[pidx].append({"kind": "header", "text": seg.text, "y0": seg.y0})

    for pidx, sidx, seg in cand_bot:
        pat = _normalize_hf_pattern(seg.text)
        if _is_running_hf(pat, bot_patterns[pat]):
            hf_indices.add((pidx, sidx))
            page_hf[pidx].append({"kind": "footer", "text": seg.text, "y0": seg.y0})

    for pidx, segs in enumerate(pages_segments):
        for sidx, seg in enumerate(segs):
            if (pidx, sidx) in hf_indices:
                continue
            low = seg.text.lower()
            pat = _normalize_hf_pattern(seg.text)
            if seg.is_rotated or any(wk in low for wk in WATERMARK_KEYWORDS) or (
                all_patterns[pat] >= max(3, int(n_pages * 0.4)) and len(seg.text) > 20
            ):
                hf_indices.add((pidx, sidx))
                page_hf[pidx].append({"kind": "watermark", "text": seg.text, "y0": seg.y0})

    median_w = statistics.median(w for w, _ in page_dims) if page_dims else 595.0
    median_h = statistics.median(h for _, h in page_dims) if page_dims else 792.0
    page_map: list[dict[str, Any]] = []
    for pidx, segs in enumerate(pages_segments):
        w, h = page_dims[pidx]
        full_lower = " ".join(s.text.lower() for s in segs[:25])
        is_cover = any(k in full_lower for k in COVER_KEYWORDS)
        if pidx == 0 and (abs(w - median_w) > 15 or abs(h - median_h) > 15) and len(segs) < 40:
            is_cover = True

        printed_page: int | None = None
        for item in page_hf[pidx]:
            if item["kind"] == "watermark":
                continue
            m_of = re.search(r"\b(\d{1,3})\s*o\s*f\s*\d(?:\s*\d)?\b", item["text"])
            if m_of:
                printed_page = int(m_of.group(1))
                break
            if any(k in item["text"].lower() for k in ("sci. robot.", "may ", "jan ", "feb ", "mar ", "apr ", "jun ", "jul ", "aug ", "sep ", "oct ", "nov ", "dec ")):
                continue
            nums = re.findall(r"(?:^|\s)(\d{1,4})(?:\s|$)", item["text"])
            if nums:
                val = int(nums[-1] if item["kind"] == "header" else nums[0])
                if 1 <= val <= 5000 and val not in range(2005, 2030):
                    printed_page = val
                    break

        page_map.append(
            {
                "pdf_page": pidx + 1,
                "printed_page": printed_page,
                "is_cover_or_terms_page": is_cover,
            }
        )
    return page_map, hf_indices


def _detect_columns_and_order(
    segs: list[LineSegment], page_width: float
) -> tuple[list[LineSegment], str, float | None]:
    if not segs:
        return [], "empty", None
    center_min = page_width * 0.42
    center_max = page_width * 0.58
    left_only = [s for s in segs if s.x1 <= center_max]
    right_only = [s for s in segs if s.x0 >= center_min]
    spanning = [s for s in segs if s.x0 < center_min and s.x1 > center_max]

    is_two_col = len(left_only) >= 5 and len(right_only) >= 5 and (len(left_only) + len(right_only)) >= len(segs) * 0.55
    if not is_two_col:
        return sorted(segs, key=lambda s: (round(s.y0, 1), s.x0)), "single_column", None

    gutter_x = 0.5 * (max(s.x1 for s in left_only) + min(s.x0 for s in right_only))
    if not (page_width * 0.38 <= gutter_x <= page_width * 0.62):
        gutter_x = page_width * 0.5

    wide_spanning = [s for s in spanning if (s.x1 - s.x0) >= page_width * 0.45 or s.font_size >= 11.5]
    spanning_sorted = sorted(wide_spanning, key=lambda s: s.y0)
    bands: list[tuple[float, float]] = []
    cur_y = -1e6
    for sp in spanning_sorted:
        if sp.y0 > cur_y + 12.0:
            bands.append((cur_y, sp.y0))
        cur_y = max(cur_y, sp.y1)
    bands.append((cur_y, 1e9))

    ordered_out: list[LineSegment] = []
    used: set[int] = set()
    segs_indexed = list(enumerate(segs))
    spanning_ids = {id(s) for s in spanning_sorted}
    sp_ptr = 0

    for y_start, y_end in bands:
        band_items = [
            (i, s)
            for i, s in segs_indexed
            if i not in used and id(s) not in spanning_ids and y_start <= 0.5 * (s.y0 + s.y1) < y_end
        ]
        l_col = sorted([x for x in band_items if 0.5 * (x[1].x0 + x[1].x1) < gutter_x], key=lambda x: (x[1].y0, x[1].x0))
        r_col = sorted([x for x in band_items if 0.5 * (x[1].x0 + x[1].x1) >= gutter_x], key=lambda x: (x[1].y0, x[1].x0))
        for i, s in l_col:
            used.add(i)
            ordered_out.append(s)
        for i, s in r_col:
            used.add(i)
            ordered_out.append(s)
        while sp_ptr < len(spanning_sorted) and spanning_sorted[sp_ptr].y0 <= y_end + 12.0:
            sp_line = spanning_sorted[sp_ptr]
            for i, s in segs_indexed:
                if s is sp_line and i not in used:
                    used.add(i)
                    ordered_out.append(s)
                    break
            sp_ptr += 1

    for i, s in segs_indexed:
        if i not in used:
            ordered_out.append(s)
    return ordered_out, "two_column", round(gutter_x, 1)


def _is_valid_heading_text(txt: str) -> bool:
    if not re.search(r"[A-Za-z\u4e00-\u9fff]{2,}", txt):
        return False
    if any(ch in txt for ch in ("=", "∂", "∫", "≤", "≥", "{", "}", "→", "†", "*", "@")):
        return False
    if txt.startswith("[") and REF_START_RE.match(txt):
        return False
    if re.match(r"^\d{1,3}\.\s+[A-Z]\.\s*[A-Z]", txt) or ("," in txt and len(txt) > 50):
        return False
    low = txt.lower()
    if any(
        b in low
        for b in (
            "research article", "review article", "original article", "short communication",
            "science robotics", "downloaded from", "received ", "accepted ", "published ",
            "copyright ", "corresponding author", "department of ", "university of ",
        )
    ):
        return False
    return True


def _classify_pdf_line(seg: LineSegment, body_fs: float, in_references: bool) -> str:
    txt = seg.text.strip()
    if CAPTION_RE.match(txt) and not CAPTION_BODY_VERB_RE.match(txt):
        return "caption"
    if EQ_NUM_RE.search(txt) and len(txt) <= 140:
        return "equation"
    if len(txt) == 1 and seg.font_size >= body_fs * 1.5:
        return "dropcap"
    if in_references:
        if POST_REF_HEADING_RE.match(txt) and len(txt) <= 90 and _is_valid_heading_text(txt):
            return "heading"
        return "body"
    if _is_valid_heading_text(txt):
        if seg.font_size >= body_fs * 1.15 and len(txt) <= 160:
            return "heading"
        if SECTION_HEADING_RE.match(txt) and len(txt) <= 115 and (seg.is_bold or seg.font_size >= body_fs * 0.95):
            return "heading"
        if (
            seg.is_bold
            and seg.font_size >= body_fs * 0.94
            and (txt[0].isupper() or "\u4e00" <= txt[0] <= "\u9fff")
            and 6 <= len(txt) <= 85
            and not txt.endswith((".", ",", ";", ":"))
            and not txt.startswith(("Abstract", "Index Terms", "Keywords", "("))
            and not any(w in txt for w in ("Top view", "Front view"))
        ):
            return "heading"
        if (
            txt.isupper()
            and 4 <= len(txt) <= 75
            and re.search(r"\b[A-Z]{4,}\b", txt)
            and not re.search(r"\b(?:19|20)\d{2}\b|US\d+", txt)
            and not txt.startswith("FIG")
        ):
            return "heading"
    if seg.font_size <= body_fs * 0.72 and len(txt) <= 35 and not re.search(r"[a-z]{5,}", txt):
        return "figure_label"
    return "body"


def _split_kv_table_line(text: str) -> list[str] | None:
    m = re.match(
        r"^([A-Za-z\u4e00-\u9fff][A-Za-z\u4e00-\u9fff\-\u2010\u2013\s/()]{2,38}?)\s+"
        r"([≥≤~≈<>]?\s*\d+(?:\.\d+)?(?:\s*[×x*]\s*\d+(?:\.\d+)?)?\s*[A-Za-z/%°μΩ]+(?:\s*/\s*[A-Za-z]+)?(?:\s*[×≤≥].*)?)$",
        text.strip(),
    )
    if m:
        return [m.group(1).strip(), m.group(2).strip()]
    m2 = re.match(r"^([A-Za-z\u4e00-\u9fff][A-Za-z\-\u2010\u2013\s]{2,32}?)\s+(\d+.*)$", text.strip())
    if m2:
        return [m2.group(1).strip(), m2.group(2).strip()]
    return None


def _detect_text_table_around_caption(
    raw_page_segs: list[LineSegment],
    caption_seg: LineSegment,
    gutter_x: float | None,
    page_width: float,
    body_fs: float,
) -> dict[str, Any] | None:
    in_left = caption_seg.x1 <= (gutter_x + 15 if gutter_x else page_width)
    in_right = caption_seg.x0 >= (gutter_x - 15 if gutter_x else 0.0)
    col_segs = [
        s for s in raw_page_segs
        if s is not caption_seg
        and (
            gutter_x is None
            or (in_left and in_right)
            or (in_left and 0.5 * (s.x0 + s.x1) < gutter_x)
            or (in_right and 0.5 * (s.x0 + s.x1) >= gutter_x)
        )
    ]
    for direction in ("above", "below"):
        if direction == "above":
            cand = [s for s in col_segs if caption_seg.y0 - 240 <= s.y0 < caption_seg.y0 - 2]
        else:
            cand = [s for s in col_segs if caption_seg.y1 + 2 < s.y0 <= caption_seg.y1 + 240]
        rows_by_y: list[list[LineSegment]] = []
        for s in sorted(cand, key=lambda z: (z.y0, z.x0)):
            if rows_by_y and abs(s.y0 - rows_by_y[-1][0].y0) <= 4.5:
                rows_by_y[-1].append(s)
            else:
                rows_by_y.append([s])
        ordered_rows = list(reversed(rows_by_y)) if direction == "above" else rows_by_y

        multi_rows: list[list[LineSegment]] = []
        for row in ordered_rows:
            if len(row) >= 2:
                multi_rows.append(sorted(row, key=lambda z: z.x0))
            elif multi_rows:
                break

        kv_rows: list[tuple[list[str], list[LineSegment]]] = []
        for row in ordered_rows:
            merged_txt = " ".join(c.text for c in sorted(row, key=lambda z: z.x0))
            if CAPTION_RE.match(merged_txt):
                if kv_rows:
                    break
                continue
            avg_fs = statistics.mean(c.font_size for c in row)
            if avg_fs <= body_fs * 0.94 and len(merged_txt) <= 70:
                pair = _split_kv_table_line(merged_txt)
                if pair:
                    kv_rows.append((pair, row))
                    continue
            if kv_rows:
                break

        if len(kv_rows) >= 3 and len(kv_rows) > len(multi_rows):
            if direction == "above":
                kv_rows.reverse()
            str_rows = [["Parameter", "Value"]] + [p for p, _ in kv_rows]
            all_cells = [c for _, r in kv_rows for c in r]
            return {"rows": str_rows, "cell_segments": [id(c) for c in all_cells]}

        if len(multi_rows) >= 2:
            if direction == "above":
                multi_rows.reverse()
            max_cols = max(len(r) for r in multi_rows)
            str_rows = [[c.text for c in r] + [""] * (max_cols - len(r)) for r in multi_rows]
            all_cells = [c for r in multi_rows for c in r]
            return {"rows": str_rows, "cell_segments": [id(c) for c in all_cells]}
    return None


def _detect_non_text_table_gap(
    raw_page_segs: list[LineSegment],
    caption_seg: LineSegment,
    img_boxes: list[list[float]],
    gutter_x: float | None,
) -> bool:
    col_segs = [
        s for s in raw_page_segs
        if s is not caption_seg
        and (
            gutter_x is None
            or (caption_seg.x0 < gutter_x and s.x0 < gutter_x)
            or (caption_seg.x0 >= gutter_x and s.x0 >= gutter_x)
        )
    ]
    below = [s for s in col_segs if s.y0 > caption_seg.y1 + 2]
    next_y = min((s.y0 for s in below), default=caption_seg.y1 + 120.0)
    gap_pt = next_y - caption_seg.y1
    overlapping_img = any(
        abs(ib[1] - caption_seg.y1) < 60 or (ib[1] <= caption_seg.y0 <= ib[3])
        for ib in img_boxes
    )
    return gap_pt >= 65.0 or overlapping_img


def parse_pdf_to_raw_elements(pdf_path: Path, password: str = "") -> dict[str, Any]:
    """Extract structured sections, paragraphs, figures/tables, and warnings from a PDF."""
    has_fitz = importlib.util.find_spec("fitz") is not None
    has_pypdf = importlib.util.find_spec("pypdf") is not None
    pdftotext_bin = shutil.which("pdftotext")

    warnings: list[dict[str, Any]] = []
    pages_raw_spans: list[list[Span]] = []
    pages_img_boxes: list[list[list[float]]] = []
    page_dims: list[tuple[float, float]] = []
    backend_used = False
    open_errors: list[dict[str, Any]] = []

    if has_fitz:
        backend = "pymupdf_fitz"
        doc = None
        try:
            import fitz  # type: ignore

            doc = fitz.open(str(pdf_path))
        except Exception as exc:
            open_errors.append({"code": "pdf_open_error", "severity": "medium", "backend": backend, "detail": f"{type(exc).__name__}: {exc}"})
            doc = None

        if doc is not None:
            if doc.is_encrypted:
                ok = doc.authenticate(password or "")
                if not ok:
                    warnings.append({
                        "code": "encrypted_or_restricted_pdf",
                        "severity": "high",
                        "detail": "PDF is encrypted and could not be unlocked with empty/provided password.",
                    })
                    return {
                        "status": "failed",
                        "backend": backend,
                        "title": pdf_path.stem,
                        "page_count": len(doc),
                        "page_map": [],
                        "raw_sections": [],
                        "raw_paragraphs": [],
                        "figures_and_tables": [],
                        "warnings": warnings,
                    }
            for page in doc:
                rect = page.rect
                page_dims.append((float(rect.width), float(rect.height)))
                sp, imgs, err = _extract_page_spans_fitz(page)
                if err:
                    warnings.append({"code": "page_extract_error", "severity": "medium", "pdf_page": page.number + 1, "detail": err})
                pages_raw_spans.append(sp)
                pages_img_boxes.append(imgs)
            backend_used = True

    if not backend_used and has_pypdf:
        backend = "pypdf_layout_visitor"
        reader = None
        try:
            import pypdf  # type: ignore

            reader = pypdf.PdfReader(str(pdf_path))
        except Exception as exc:
            open_errors.append({"code": "pdf_open_error", "severity": "medium", "backend": backend, "detail": f"{type(exc).__name__}: {exc}"})
            reader = None

        if reader is not None:
            if reader.is_encrypted:
                try:
                    res = reader.decrypt(password or "")
                    if res == 0:
                        warnings.append({
                            "code": "encrypted_or_restricted_pdf",
                            "severity": "high",
                            "detail": "PDF is password-encrypted and decryption returned 0.",
                        })
                        return {
                            "status": "failed",
                            "backend": backend,
                            "title": pdf_path.stem,
                            "page_count": 0,
                            "page_map": [],
                            "raw_sections": [],
                            "raw_paragraphs": [],
                            "figures_and_tables": [],
                            "warnings": warnings,
                        }
                except Exception as exc:
                    warnings.append({
                        "code": "encrypted_or_restricted_pdf",
                        "severity": "high",
                        "detail": f"Encrypted PDF could not be decrypted in current runtime: {type(exc).__name__}: {exc}",
                    })
                    return {
                        "status": "failed",
                        "backend": backend,
                        "title": pdf_path.stem,
                        "page_count": 0,
                        "page_map": [],
                        "raw_sections": [],
                        "raw_paragraphs": [],
                        "figures_and_tables": [],
                        "warnings": warnings,
                    }
            try:
                total_pages = len(reader.pages)
                pages_iter = list(reader.pages)
            except Exception as exc:
                open_errors.append({"code": "pdf_open_error", "severity": "medium", "backend": backend, "detail": f"{type(exc).__name__}: {exc}"})
                total_pages = 0
                pages_iter = []

            if pages_iter:
                for pidx, page in enumerate(pages_iter):
                    mb = page.mediabox
                    pw, ph = float(mb.width), float(mb.height)
                    page_dims.append((pw, ph))
                    sp, imgs, err = _extract_page_spans_pypdf(page, pw, ph)
                    if err:
                        is_crypto = "cryptography" in err or "DependencyError" in err
                        warnings.append({
                            "code": "encrypted_or_restricted_pdf" if is_crypto else "page_extract_error",
                            "severity": "high" if is_crypto else "medium",
                            "pdf_page": pidx + 1,
                            "detail": err,
                        })
                        if is_crypto:
                            return {
                                "status": "failed",
                                "backend": backend,
                                "title": pdf_path.stem,
                                "page_count": total_pages,
                                "page_map": [],
                                "raw_sections": [],
                                "raw_paragraphs": [],
                                "figures_and_tables": [],
                                "warnings": warnings,
                            }
                    pages_raw_spans.append(sp)
                    pages_img_boxes.append(imgs)
                backend_used = True

    if not backend_used and pdftotext_bin:
        backend = "poppler_pdftotext_cli"
        proc = subprocess.run(
            [pdftotext_bin, "-enc", "UTF-8", str(pdf_path), "-"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=False,
        )
        if proc.returncode != 0:
            open_errors.append({"code": "pdftotext_failed", "severity": "high", "backend": backend, "detail": proc.stderr.strip()})
        else:
            pages_txt = proc.stdout.split("\f")
            if pages_txt and not pages_txt[-1].strip():
                pages_txt.pop()
            fb_res = _parse_plain_text_pages_fallback(pdf_path.stem, pages_txt, backend)
            if open_errors:
                fb_res["warnings"] = open_errors + (fb_res.get("warnings") or [])
            return fb_res

    if not backend_used:
        if open_errors:
            for oe in open_errors:
                oe["severity"] = "high"
            return {
                "status": "failed",
                "backend": open_errors[-1].get("backend", "none"),
                "title": pdf_path.stem,
                "page_count": 0,
                "page_map": [],
                "raw_sections": [],
                "raw_paragraphs": [],
                "figures_and_tables": [],
                "warnings": open_errors,
            }
        return {
            "status": "failed",
            "backend": "none",
            "title": pdf_path.stem,
            "page_count": 0,
            "page_map": [],
            "raw_sections": [],
            "raw_paragraphs": [],
            "figures_and_tables": [],
            "warnings": [{
                "code": "missing_pdf_backend",
                "severity": "high",
                "detail": "Neither fitz (PyMuPDF), pypdf, nor pdftotext CLI is available to read binary PDF.",
            }],
        }

    if open_errors:
        for oe in open_errors:
            oe["code"] = "pdf_backend_fallback"
            oe["severity"] = "info"
        warnings.extend(open_errors)

    pages_segments = [_merge_spans_to_line_segments(sp_list, page_dims[i][0]) for i, sp_list in enumerate(pages_raw_spans)]
    all_fs = [
        seg.font_size
        for segs in pages_segments
        for seg in segs
        if 7.0 <= seg.font_size <= 13.5 and len(seg.text) > 25 and not seg.is_rotated
    ]
    body_fs = statistics.median(all_fs) if all_fs else 10.0

    page_map, hf_indices = _detect_headers_footers_and_page_map(pages_segments, page_dims)
    cover_pages = [pm["pdf_page"] for pm in page_map if pm["is_cover_or_terms_page"]]
    if cover_pages:
        warnings.append({
            "code": "printed_page_offset_or_cover",
            "severity": "info",
            "pdf_pages": cover_pages,
            "detail": "Publisher cover/terms page detected; physical pdf_page and printed_page tracked separately.",
        })
    if len(pages_segments) > 35:
        warnings.append({
            "code": "ultra_long_document",
            "severity": "info",
            "page_count": len(pages_segments),
            "detail": f"Long document ({len(pages_segments)} pages); use section anchors for targeted reading.",
        })

    first_content_page = next((pm["pdf_page"] for pm in page_map if not pm["is_cover_or_terms_page"]), 1)
    first_page_segs = pages_segments[first_content_page - 1] if 1 <= first_content_page <= len(pages_segments) else []
    max_first_page_fs = max((s.font_size for s in first_page_segs if not s.is_rotated and len(s.text) >= 4), default=body_fs)

    raw_sections: list[dict[str, Any]] = []
    raw_paragraphs: list[dict[str, Any]] = []
    figures_and_tables: list[dict[str, Any]] = []

    pua_total = 0
    kerning_lines = 0
    two_col_pages = 0
    scanned_pages: list[int] = []
    title_fragments: list[tuple[float, str]] = []
    seen_first_real_section = False
    in_references = False
    pending_dropcap = ""

    # Create initial front-matter container so pre-section lines (abstract without heading, etc.) are anchored
    current_sec_idx: int | None = None

    def _ensure_front_matter(pdf_page: int, printed_page: int | None) -> int:
        nonlocal current_sec_idx
        if current_sec_idx is None:
            raw_sections.append({
                "title": "Front Matter & Abstract",
                "level_hint": 1,
                "pdf_page": pdf_page,
                "printed_page": printed_page,
                "is_front_matter": True,
            })
            current_sec_idx = len(raw_sections) - 1
        return current_sec_idx

    for pidx, segs in enumerate(pages_segments):
        pdf_page = pidx + 1
        printed_page = page_map[pidx]["printed_page"]
        is_cover = page_map[pidx]["is_cover_or_terms_page"]
        if is_cover:
            continue

        pw, _ph = page_dims[pidx]
        img_boxes = pages_img_boxes[pidx]
        body_segs = [s for sidx, s in enumerate(segs) if (pidx, sidx) not in hf_indices]
        total_chars = sum(len(s.text) for s in body_segs)

        if total_chars < 40 and img_boxes:
            scanned_pages.append(pdf_page)
            continue

        ordered, layout_kind, gutter_x = _detect_columns_and_order(body_segs, pw)
        if layout_kind == "two_column":
            two_col_pages += 1

        for s in ordered:
            pua_total += s.pua_replaced
            if s.kerning_flagged:
                kerning_lines += 1

        consumed_seg_ids: set[int] = set()
        for seg in ordered:
            if id(seg) in consumed_seg_ids:
                continue
            m_cap = CAPTION_RE.match(seg.text)
            if not m_cap or CAPTION_BODY_VERB_RE.match(seg.text):
                continue
            is_table_cap = bool(m_cap.group(2) or (m_cap.group(3) and m_cap.group(3).startswith("表")))
            cap_lines = [seg]
            seg_pos = ordered.index(seg)
            for nxt in ordered[seg_pos + 1 :]:
                x_tol = 60 if is_table_cap else 25
                if (
                    abs(nxt.x0 - seg.x0) <= x_tol
                    and 0 < nxt.y0 - cap_lines[-1].y1 <= seg.font_size * 1.4
                    and nxt.font_size <= max(seg.font_size + 0.5, body_fs * 0.92)
                    and not CAPTION_RE.match(nxt.text)
                    and not (SECTION_HEADING_RE.match(nxt.text) and not nxt.text.isupper())
                ):
                    cap_lines.append(nxt)
                    if is_table_cap and nxt.text.isupper():
                        break
                else:
                    break

            cap_text, _ = join_wrapped_lines([c.text for c in cap_lines])
            for c in cap_lines:
                consumed_seg_ids.add(id(c))

            if is_table_cap:
                tab_idx = sum(1 for x in figures_and_tables if x["kind"] == "table") + 1
                item_id = f"TAB-{tab_idx:03d}"
                text_tab = _detect_text_table_around_caption(body_segs, seg, gutter_x, pw, body_fs)
                if text_tab:
                    for cid in text_tab["cell_segments"]:
                        consumed_seg_ids.add(cid)
                    figures_and_tables.append({
                        "anchor_id": item_id,
                        "kind": "table",
                        "caption": cap_text,
                        "pdf_page": pdf_page,
                        "printed_page": printed_page,
                        "locator": f"p.{printed_page or pdf_page} (pdf p.{pdf_page})",
                        "extraction_status": "extracted_table",
                        "rows": text_tab["rows"],
                        "aliases": normalize_figure_or_table_aliases(item_id, cap_text, "table"),
                    })
                else:
                    is_non_text = _detect_non_text_table_gap(body_segs, cap_lines[-1], img_boxes, gutter_x)
                    status_str = "unparsed_non_text_table" if is_non_text else "caption_only"
                    figures_and_tables.append({
                        "anchor_id": item_id,
                        "kind": "table",
                        "caption": cap_text,
                        "pdf_page": pdf_page,
                        "printed_page": printed_page,
                        "locator": f"p.{printed_page or pdf_page} (pdf p.{pdf_page})",
                        "extraction_status": status_str,
                        "rows": [],
                        "aliases": normalize_figure_or_table_aliases(item_id, cap_text, "table"),
                    })
                    if is_non_text:
                        warnings.append({
                            "code": "unparsed_non_text_table",
                            "severity": "medium",
                            "anchor_id": item_id,
                            "pdf_page": pdf_page,
                            "detail": f"Table '{cap_text[:80]}' has no text-layer rows (vector-outlined or raster table).",
                        })
            else:
                fig_idx = sum(1 for x in figures_and_tables if x["kind"] == "figure") + 1
                item_id = f"FIG-{fig_idx:03d}"
                figures_and_tables.append({
                    "anchor_id": item_id,
                    "kind": "figure",
                    "caption": cap_text,
                    "pdf_page": pdf_page,
                    "printed_page": printed_page,
                    "locator": f"p.{printed_page or pdf_page} (pdf p.{pdf_page})",
                    "extraction_status": "caption_extracted",
                    "rows": [],
                    "aliases": normalize_figure_or_table_aliases(item_id, cap_text, "figure"),
                })

        para_buf: list[LineSegment] = []

        def _flush_para() -> None:
            nonlocal para_buf, pending_dropcap
            if not para_buf:
                return
            joined, _ = join_wrapped_lines([x.text for x in para_buf])
            if pending_dropcap:
                if joined and joined[0].isupper():
                    joined = pending_dropcap + joined
                pending_dropcap = ""
            para_buf = []
            if not joined or in_references:
                return
            sec_i = _ensure_front_matter(pdf_page, printed_page)
            if (
                raw_paragraphs
                and raw_paragraphs[-1]["sec_idx"] == sec_i
                and raw_paragraphs[-1]["text"]
                and raw_paragraphs[-1]["text"][-1] not in ".!?。！？:：]"
                and (joined[0].islower() or joined[0] in "([,;0123456789")
            ):
                prev_t = raw_paragraphs[-1]["text"]
                if prev_t.endswith("-") and joined[0].islower():
                    raw_paragraphs[-1]["text"] = prev_t[:-1] + joined
                else:
                    raw_paragraphs[-1]["text"] = prev_t + " " + joined
                raw_paragraphs[-1]["end_pdf_page"] = pdf_page
            else:
                raw_paragraphs.append({
                    "sec_idx": sec_i,
                    "pdf_page": pdf_page,
                    "end_pdf_page": pdf_page,
                    "printed_page": printed_page,
                    "text": joined,
                })

        for seg in ordered:
            if id(seg) in consumed_seg_ids:
                continue
            cls = _classify_pdf_line(seg, body_fs, in_references)
            if cls == "dropcap":
                pending_dropcap = seg.text.strip()
                continue
            if cls == "figure_label":
                continue

            if cls == "heading":
                txt = seg.text.strip()
                # Large display-font title lines on first content page always belong to document_title
                if (
                    pdf_page == first_content_page
                    and max_first_page_fs >= body_fs * 1.4
                    and seg.font_size >= max_first_page_fs * 0.85
                    and not FIRST_REAL_SECTION_RE.match(txt)
                    and not re.match(r"^(?:\d+(?:\.\d+)*\.?\s+|[IVXLCDM]+\.\s+)", txt)
                ):
                    title_fragments.append((seg.font_size, txt))
                    continue

                # Before the first real section on page 1, keep bylines/affiliations out of sections
                if (
                    pdf_page == first_content_page
                    and not seen_first_real_section
                    and not FIRST_REAL_SECTION_RE.match(txt)
                    and not re.match(r"^(?:\d+(?:\.\d+)*\.?\s+|[IVXLCDM]+\.\s+)", txt)
                ):
                    if seg.font_size >= body_fs * 1.22:
                        title_fragments.append((seg.font_size, txt))
                    else:
                        para_buf.append(seg)
                    continue

                _flush_para()
                seen_first_real_section = True

                m_abs = re.match(
                    r"^(Abstract|ABSTRACT|摘\s*要)(?:\s*[—:\-–]+\s*|\s+(?=[A-Z\u4e00-\u9fff]))(.+)$",
                    txt,
                )
                if m_abs:
                    raw_sections.append({
                        "title": m_abs.group(1),
                        "level_hint": 1,
                        "pdf_page": pdf_page,
                        "printed_page": printed_page,
                        "is_front_matter": False,
                    })
                    current_sec_idx = len(raw_sections) - 1
                    para_buf.append(
                        LineSegment(
                            x0=seg.x0, y0=seg.y0, x1=seg.x1, y1=seg.y1,
                            font_size=seg.font_size, is_bold=seg.is_bold,
                            is_italic=seg.is_italic, is_rotated=seg.is_rotated,
                            text=m_abs.group(2), raw_text=m_abs.group(2),
                        )
                    )
                    continue

                # Merge split same-line small-caps headings OR multi-line wrapped headings
                prev_sec = raw_sections[-1] if raw_sections else None
                same_col = (
                    prev_sec is not None
                    and (
                        gutter_x is None
                        or (prev_sec.get("_x0", 0.0) < gutter_x and seg.x0 < gutter_x)
                        or (prev_sec.get("_x0", 0.0) >= gutter_x and seg.x0 >= gutter_x)
                    )
                )
                has_paras_since_prev = any(rp["sec_idx"] == len(raw_sections) - 1 for rp in raw_paragraphs)
                is_same_line_frag = (
                    prev_sec is not None
                    and not prev_sec.get("is_front_matter")
                    and prev_sec["pdf_page"] == pdf_page
                    and same_col
                    and abs(prev_sec.get("_y0", -999.0) - seg.y0) <= 3.5
                )
                is_wrapped_heading_line = (
                    prev_sec is not None
                    and not prev_sec.get("is_front_matter")
                    and not has_paras_since_prev
                    and prev_sec["pdf_page"] == pdf_page
                    and same_col
                    and (prev_sec["title"].isupper() == txt.isupper())
                    and 0 < (seg.y0 - prev_sec.get("_y1", -999.0)) <= seg.font_size * 1.5
                    and abs(prev_sec.get("_fs", body_fs) - seg.font_size) <= 0.8
                    and not re.match(r"^(?:\d+(?:\.\d+)*\.?\s+|[IVXLCDM]+\.\s+|[A-Z]\.\s+)", txt)
                    and not FIRST_REAL_SECTION_RE.match(txt)
                )
                if is_same_line_frag or is_wrapped_heading_line:
                    prev_sec["title"] = re.sub(r"\s+", " ", prev_sec["title"] + " " + txt).strip()
                    prev_sec["_y1"] = max(prev_sec.get("_y1", seg.y1), seg.y1)
                    continue

                if re.match(r"^(?:\d+\.?\s*|[IVXLCDM]+\.\s*)?(?:References|REFERENCES|Bibliography|参考文献)\b", txt):
                    in_references = True
                elif in_references and POST_REF_HEADING_RE.match(txt):
                    in_references = False

                lvl_hint = 1 if (seg.font_size >= body_fs * 1.12 or txt.isupper()) else 2
                raw_sections.append({
                    "title": txt,
                    "level_hint": lvl_hint,
                    "pdf_page": pdf_page,
                    "printed_page": printed_page,
                    "is_front_matter": False,
                    "_x0": seg.x0,
                    "_y0": seg.y0,
                    "_y1": seg.y1,
                    "_fs": seg.font_size,
                })
                current_sec_idx = len(raw_sections) - 1
            elif cls == "equation":
                # Keep equations attached to body provenance so equation parameters remain verifiable
                para_buf.append(seg)
            else:
                if in_references:
                    continue
                if para_buf:
                    prev = para_buf[-1]
                    dy = seg.y0 - prev.y1
                    col_jump = gutter_x is not None and (
                        (prev.x0 < gutter_x <= seg.x0) or (seg.x0 < gutter_x <= prev.x0)
                    )
                    tstar_jump = (
                        dy > 35.0
                        and abs(seg.x0 - prev.x0) < 4.5
                        and prev.text
                        and prev.text[-1] not in ".!?。！？:："
                    )
                    indent_start = (
                        prev.text.endswith((".", "!", "?", "。", "！", "？"))
                        and (seg.x0 - prev.x0) > 6.0
                    )
                    if (not tstar_jump and (dy > max(6.5, body_fs * 0.72) or dy < -10.0)) or col_jump or indent_start:
                        _flush_para()
                para_buf.append(seg)

        _flush_para()

    if scanned_pages:
        warnings.append({
            "code": "scanned_or_no_text_layer",
            "severity": "high",
            "pdf_pages": scanned_pages,
            "detail": f"{len(scanned_pages)} page(s) lack an extractable text layer.",
        })
    if two_col_pages > 0:
        warnings.append({
            "code": "two_column_layout_reconstructed",
            "severity": "info",
            "two_column_pages": two_col_pages,
            "detail": f"Detected multi-column layout on {two_col_pages} page(s); reconstructed column reading order.",
        })
    if pua_total > 0 or kerning_lines > 0:
        warnings.append({
            "code": "pua_or_kerning_normalized",
            "severity": "low",
            "pua_symbols_recovered": pua_total,
            "kerning_flagged_lines": kerning_lines,
            "detail": f"Recovered {pua_total} legacy PUA math/Greek symbols; flagged {kerning_lines} kerning-corrupted line(s).",
        })

    if title_fragments:
        max_tfs = max(fs for fs, _ in title_fragments)
        doc_title = " ".join(t for fs, t in title_fragments if fs >= max_tfs * 0.85)
    else:
        doc_title = pdf_path.stem

    status = "completed"
    if not raw_paragraphs and scanned_pages:
        status = "failed"
    elif scanned_pages or any(w["code"] == "unparsed_non_text_table" for w in warnings):
        status = "partial"

    return {
        "status": status,
        "backend": backend,
        "title": doc_title,
        "page_count": len(pages_segments),
        "page_map": page_map,
        "raw_sections": raw_sections,
        "raw_paragraphs": raw_paragraphs,
        "figures_and_tables": figures_and_tables,
        "warnings": warnings,
    }


def _parse_plain_text_pages_fallback(title: str, pages_txt: list[str], backend: str) -> dict[str, Any]:
    raw_sections: list[dict[str, Any]] = []
    raw_paragraphs: list[dict[str, Any]] = []
    figures_and_tables: list[dict[str, Any]] = []
    warnings: list[dict[str, Any]] = []
    scanned_pages: list[int] = []
    cur_sec: int | None = None

    for pidx, ptxt in enumerate(pages_txt):
        pdf_page = pidx + 1
        if len(ptxt.strip()) < 40:
            scanned_pages.append(pdf_page)
            continue
        blocks = re.split(r"\n\s*\n", ptxt)
        for blk in blocks:
            lines = [clean_scientific_text(ln)[0] for ln in blk.splitlines() if ln.strip()]
            if not lines:
                continue
            first = lines[0]
            if CAPTION_RE.match(first):
                joined, _ = join_wrapped_lines(lines)
                is_tab = bool(re.match(r"^(?:TABLE|Table|表)\b", joined))
                kind = "table" if is_tab else "figure"
                cnt = sum(1 for x in figures_and_tables if x["kind"] == kind) + 1
                aid = f"{'TAB' if is_tab else 'FIG'}-{cnt:03d}"
                figures_and_tables.append({
                    "anchor_id": aid,
                    "kind": kind,
                    "caption": joined,
                    "pdf_page": pdf_page,
                    "printed_page": None,
                    "locator": f"pdf p.{pdf_page}",
                    "extraction_status": "caption_only",
                    "rows": [],
                    "aliases": normalize_figure_or_table_aliases(aid, joined, kind),
                })
                continue
            if len(lines) == 1 and SECTION_HEADING_RE.match(first) and len(first) <= 115:
                raw_sections.append({
                    "title": first,
                    "level_hint": 1,
                    "pdf_page": pdf_page,
                    "printed_page": None,
                    "is_front_matter": False,
                })
                cur_sec = len(raw_sections) - 1
                continue
            if cur_sec is None:
                raw_sections.append({
                    "title": "Front Matter & Abstract",
                    "level_hint": 1,
                    "pdf_page": pdf_page,
                    "printed_page": None,
                    "is_front_matter": True,
                })
                cur_sec = 0
            joined, _ = join_wrapped_lines(lines)
            if joined:
                raw_paragraphs.append({
                    "sec_idx": cur_sec,
                    "pdf_page": pdf_page,
                    "end_pdf_page": pdf_page,
                    "printed_page": None,
                    "text": joined,
                })

    if scanned_pages:
        warnings.append({
            "code": "scanned_or_no_text_layer",
            "severity": "high",
            "pdf_pages": scanned_pages,
            "detail": f"{len(scanned_pages)} page(s) lack extractable text in pdftotext output.",
        })
    unparsed_tabs = [ft["anchor_id"] for ft in figures_and_tables if ft["kind"] == "table" and not ft["rows"]]
    if unparsed_tabs:
        warnings.append({
            "code": "unparsed_table_in_plaintext_pdf",
            "severity": "medium",
            "anchor_ids": unparsed_tabs,
            "detail": "Plain-text pdftotext fallback captured table caption(s) without structured cell rows.",
        })
    if not raw_paragraphs and not warnings:
        warnings.append({
            "code": "empty_or_no_content",
            "severity": "high",
            "detail": "No extractable body paragraphs found in PDF.",
        })

    if not raw_paragraphs:
        status = "failed"
    elif scanned_pages or unparsed_tabs:
        status = "partial"
    else:
        status = "completed"

    return {
        "status": status,
        "backend": backend,
        "title": title,
        "page_count": len(pages_txt),
        "page_map": [{"pdf_page": i + 1, "printed_page": None, "is_cover_or_terms_page": False} for i in range(len(pages_txt))],
        "raw_sections": raw_sections,
        "raw_paragraphs": raw_paragraphs,
        "figures_and_tables": figures_and_tables,
        "warnings": warnings,
    }


# ---------------------------------------------------------------------------
# Markdown / Plain-Text / LaTeX / JATS XML / JSON Native Parsers
# ---------------------------------------------------------------------------

def parse_markdown_or_text(path: Path, is_markdown: bool) -> dict[str, Any]:
    text, bad_chars = read_text_loss_checked(path)
    lines = text.splitlines()
    warnings: list[dict[str, Any]] = []
    if bad_chars > 0:
        warnings.append({
            "code": "decoding_loss",
            "severity": "medium",
            "detail": f"Replaced {bad_chars} malformed UTF-8 byte sequence(s) while reading '{path.name}'.",
        })

    doc_title = path.stem
    raw_sections: list[dict[str, Any]] = []
    raw_paragraphs: list[dict[str, Any]] = []
    figures_and_tables: list[dict[str, Any]] = []
    cur_sec: int | None = None

    idx = 0
    # Skip optional YAML frontmatter while harvesting title if present
    if lines and lines[0].strip() == "---":
        for end_i in range(1, min(len(lines), 60)):
            if lines[end_i].strip() == "---":
                for fm_line in lines[1:end_i]:
                    m_t = re.match(r"^title\s*:\s*(.+)$", fm_line.strip(), re.IGNORECASE)
                    if m_t:
                        doc_title = m_t.group(1).strip().strip("\"'")
                idx = end_i + 1
                break

    para_lines: list[str] = []
    para_start_line = idx + 1
    pending_table_caption: tuple[str, int] | None = None

    def _ensure_sec(line_no: int) -> int:
        nonlocal cur_sec
        if cur_sec is None:
            raw_sections.append({
                "title": "Front Matter & Abstract",
                "level_hint": 1,
                "line_start": line_no,
                "is_front_matter": True,
            })
            cur_sec = 0
        return cur_sec

    def _flush_md_para(end_line: int) -> None:
        nonlocal para_lines, pending_table_caption
        if not para_lines:
            return
        joined = " ".join(ln.strip() for ln in para_lines if ln.strip())
        joined, _ = clean_scientific_text(joined, repair_kerning=False)
        para_lines = []
        if not joined:
            return
        if CAPTION_RE.match(joined):
            is_tab = bool(re.match(r"^(?:TABLE|Table|表)\b", joined))
            if is_tab:
                pending_table_caption = (joined, para_start_line)
                return
            fig_cnt = sum(1 for x in figures_and_tables if x["kind"] == "figure") + 1
            aid = f"FIG-{fig_cnt:03d}"
            figures_and_tables.append({
                "anchor_id": aid,
                "kind": "figure",
                "caption": joined,
                "line_start": para_start_line,
                "line_end": end_line,
                "locator": f"L{para_start_line}-L{end_line}",
                "extraction_status": "caption_extracted",
                "rows": [],
                "aliases": normalize_figure_or_table_aliases(aid, joined, "figure"),
            })
            return
        sec_i = _ensure_sec(para_start_line)
        raw_paragraphs.append({
            "sec_idx": sec_i,
            "line_start": para_start_line,
            "line_end": end_line,
            "text": joined,
        })

    in_code_fence = False
    while idx < len(lines):
        line_no = idx + 1
        raw_ln = lines[idx]
        stripped = raw_ln.strip()

        if stripped.startswith("```"):
            in_code_fence = not in_code_fence
            idx += 1
            continue
        if in_code_fence:
            idx += 1
            continue

        if not stripped:
            _flush_md_para(line_no - 1)
            idx += 1
            continue

        # Markdown pipe table block
        if is_markdown and stripped.startswith("|") and stripped.endswith("|") and stripped.count("|") >= 3:
            _flush_md_para(line_no - 1)
            t_start = line_no
            t_rows: list[list[str]] = []
            while idx < len(lines):
                s_row = lines[idx].strip()
                if not (s_row.startswith("|") and s_row.count("|") >= 2):
                    break
                cells = [c.strip() for c in s_row.strip("|").split("|")]
                if not all(re.match(r"^:?-{2,}:?$", c) for c in cells if c):
                    t_rows.append(cells)
                idx += 1
            t_end = idx
            cap_text = pending_table_caption[0] if pending_table_caption else f"Table {sum(1 for x in figures_and_tables if x['kind']=='table')+1}"
            if pending_table_caption:
                t_start = min(t_start, pending_table_caption[1])
                pending_table_caption = None
            tab_cnt = sum(1 for x in figures_and_tables if x["kind"] == "table") + 1
            aid = f"TAB-{tab_cnt:03d}"
            figures_and_tables.append({
                "anchor_id": aid,
                "kind": "table",
                "caption": cap_text,
                "line_start": t_start,
                "line_end": t_end,
                "locator": f"L{t_start}-L{t_end}",
                "extraction_status": "extracted_table",
                "rows": t_rows,
                "aliases": normalize_figure_or_table_aliases(aid, cap_text, "table"),
            })
            continue

        if pending_table_caption:
            tab_cnt = sum(1 for x in figures_and_tables if x["kind"] == "table") + 1
            aid = f"TAB-{tab_cnt:03d}"
            figures_and_tables.append({
                "anchor_id": aid,
                "kind": "table",
                "caption": pending_table_caption[0],
                "line_start": pending_table_caption[1],
                "line_end": pending_table_caption[1],
                "locator": f"L{pending_table_caption[1]}",
                "extraction_status": "caption_only",
                "rows": [],
                "aliases": normalize_figure_or_table_aliases(aid, pending_table_caption[0], "table"),
            })
            pending_table_caption = None

        # Markdown image line `![caption](path)`
        m_img = re.match(r"^!\[([^\]]+)\]\(([^)]+)\)$", stripped)
        if is_markdown and m_img:
            _flush_md_para(line_no - 1)
            cap = m_img.group(1).strip()
            fig_cnt = sum(1 for x in figures_and_tables if x["kind"] == "figure") + 1
            aid = f"FIG-{fig_cnt:03d}"
            figures_and_tables.append({
                "anchor_id": aid,
                "kind": "figure",
                "caption": cap,
                "line_start": line_no,
                "line_end": line_no,
                "locator": f"L{line_no}",
                "extraction_status": "caption_extracted",
                "rows": [],
                "aliases": normalize_figure_or_table_aliases(aid, cap, "figure"),
            })
            idx += 1
            continue

        # ATX Heading `# ...`
        m_h = re.match(r"^(#{1,6})\s+(.+)$", stripped) if is_markdown else None
        if m_h:
            _flush_md_para(line_no - 1)
            hashes, h_title = len(m_h.group(1)), m_h.group(2).strip()
            if hashes == 1 and not raw_sections and not FIRST_REAL_SECTION_RE.match(h_title):
                doc_title = h_title
                idx += 1
                continue
            lvl = max(1, hashes - 1) if hashes > 1 else 1
            raw_sections.append({
                "title": h_title,
                "level_hint": lvl,
                "line_start": line_no,
                "is_front_matter": False,
            })
            cur_sec = len(raw_sections) - 1
            idx += 1
            continue

        # Plain-text heading detection
        if not is_markdown and not para_lines and SECTION_HEADING_RE.match(stripped) and len(stripped) <= 110:
            raw_sections.append({
                "title": stripped,
                "level_hint": 1,
                "line_start": line_no,
                "is_front_matter": False,
            })
            cur_sec = len(raw_sections) - 1
            idx += 1
            continue

        if not para_lines:
            para_start_line = line_no
        para_lines.append(stripped)
        idx += 1

    _flush_md_para(len(lines))
    if pending_table_caption:
        tab_cnt = sum(1 for x in figures_and_tables if x["kind"] == "table") + 1
        aid = f"TAB-{tab_cnt:03d}"
        figures_and_tables.append({
            "anchor_id": aid,
            "kind": "table",
            "caption": pending_table_caption[0],
            "line_start": pending_table_caption[1],
            "line_end": pending_table_caption[1],
            "locator": f"L{pending_table_caption[1]}",
            "extraction_status": "caption_only",
            "rows": [],
            "aliases": normalize_figure_or_table_aliases(aid, pending_table_caption[0], "table"),
        })

    if not raw_paragraphs:
        warnings.append({
            "code": "empty_or_no_content",
            "severity": "high",
            "detail": f"No body paragraphs extracted from '{path.name}'.",
        })

    return {
        "status": "completed" if raw_paragraphs else "failed",
        "backend": "markdown_native" if is_markdown else "plaintext_native",
        "title": doc_title,
        "page_count": None,
        "page_map": [],
        "raw_sections": raw_sections,
        "raw_paragraphs": raw_paragraphs,
        "figures_and_tables": figures_and_tables,
        "warnings": warnings,
    }


def _strip_xml_ns(tag: str) -> str:
    return tag.split("}", 1)[1] if "}" in tag else tag


def _xml_elem_text(elem: ET.Element) -> str:
    return re.sub(r"\s+", " ", "".join(elem.itertext())).strip()


def parse_jats_xml(path: Path) -> dict[str, Any]:
    """Parse JATS / NLM XML scientific articles while preserving native XML `@id` anchors."""
    content, bad_chars = read_text_loss_checked(path)
    warnings: list[dict[str, Any]] = []
    if bad_chars > 0:
        warnings.append({
            "code": "decoding_loss",
            "severity": "medium",
            "detail": f"Replaced {bad_chars} malformed UTF-8 byte sequence(s) while reading '{path.name}'.",
        })
    try:
        root = ET.fromstring(content)
    except ET.ParseError as exc:
        warnings.append({"code": "xml_parse_error", "severity": "high", "detail": str(exc)})
        return {
            "status": "failed",
            "backend": "jats_xml_native",
            "title": path.stem,
            "page_count": None,
            "page_map": [],
            "raw_sections": [],
            "raw_paragraphs": [],
            "figures_and_tables": [],
            "warnings": warnings,
        }

    doc_title = path.stem
    for el in root.iter():
        if _strip_xml_ns(el.tag) == "article-title":
            t = _xml_elem_text(el)
            if t:
                doc_title = t
                break

    raw_sections: list[dict[str, Any]] = []
    raw_paragraphs: list[dict[str, Any]] = []
    figures_and_tables: list[dict[str, Any]] = []

    def _handle_fig_or_table(el: ET.Element, kind: str) -> None:
        src_id = el.attrib.get("id", "")
        label_txt = ""
        cap_txt = ""
        rows: list[list[str]] = []
        for child in el.iter():
            ctag = _strip_xml_ns(child.tag)
            if ctag == "label" and not label_txt:
                label_txt = _xml_elem_text(child)
            elif ctag == "caption" and not cap_txt:
                cap_txt = _xml_elem_text(child)
            elif kind == "table" and ctag == "tr":
                cells = [
                    _xml_elem_text(c)
                    for c in child
                    if _strip_xml_ns(c.tag) in {"th", "td"}
                ]
                if cells:
                    rows.append(cells)
        full_cap = f"{label_txt}: {cap_txt}".strip(": ") if (label_txt or cap_txt) else (src_id or kind)
        cnt = sum(1 for x in figures_and_tables if x["kind"] == kind) + 1
        aid = f"{'TAB' if kind == 'table' else 'FIG'}-{cnt:03d}"
        aliases = normalize_figure_or_table_aliases(aid, full_cap, kind)
        if src_id and src_id not in aliases:
            aliases.append(src_id)
            aliases.append(f"jats:{src_id}")
        figures_and_tables.append({
            "anchor_id": aid,
            "source_id": src_id or None,
            "kind": kind,
            "caption": full_cap,
            "locator": f"jats:{src_id}" if src_id else aid,
            "extraction_status": "extracted_table" if rows else "caption_extracted",
            "rows": rows,
            "aliases": aliases,
        })

    def _walk_sec(sec_el: ET.Element, depth: int, default_title: str = "") -> None:
        sec_src_id = sec_el.attrib.get("id", "")
        label_txt = ""
        title_txt = ""
        for ch in sec_el:
            ct = _strip_xml_ns(ch.tag)
            if ct == "label":
                label_txt = _xml_elem_text(ch)
            elif ct == "title":
                title_txt = _xml_elem_text(ch)
        combined = f"{label_txt} {title_txt}".strip() or default_title or "Untitled Section"
        raw_sections.append({
            "title": combined,
            "source_id": sec_src_id or None,
            "level_hint": depth,
            "is_front_matter": False,
        })
        this_sec_idx = len(raw_sections) - 1

        for ch in sec_el:
            ct = _strip_xml_ns(ch.tag)
            if ct == "p":
                ptxt = _xml_elem_text(ch)
                if ptxt:
                    p_src_id = ch.attrib.get("id", "")
                    raw_paragraphs.append({
                        "sec_idx": this_sec_idx,
                        "source_id": p_src_id or None,
                        "text": ptxt,
                    })
            elif ct == "sec":
                _walk_sec(ch, depth + 1)
            elif ct == "fig":
                _handle_fig_or_table(ch, "figure")
            elif ct == "table-wrap":
                _handle_fig_or_table(ch, "table")

    for top in root.iter():
        ttag = _strip_xml_ns(top.tag)
        if ttag == "abstract":
            has_subsec = any(_strip_xml_ns(c.tag) == "sec" for c in top)
            if has_subsec:
                for c in top:
                    if _strip_xml_ns(c.tag) == "sec":
                        _walk_sec(c, 1, "Abstract")
            else:
                _walk_sec(top, 1, "Abstract")
        elif ttag == "body":
            body_unsec_idx: int | None = None
            for c in top:
                ct = _strip_xml_ns(c.tag)
                if ct == "sec":
                    body_unsec_idx = None
                    _walk_sec(c, 1)
                elif ct == "p":
                    ptxt = _xml_elem_text(c)
                    if not ptxt:
                        continue
                    if body_unsec_idx is None:
                        sec_label = "Body Continuation" if raw_sections else "Introduction"
                        raw_sections.append({"title": sec_label, "level_hint": 1, "is_front_matter": False})
                        body_unsec_idx = len(raw_sections) - 1
                    raw_paragraphs.append({
                        "sec_idx": body_unsec_idx,
                        "source_id": c.attrib.get("id") or None,
                        "text": ptxt,
                    })
                elif ct == "fig":
                    _handle_fig_or_table(c, "figure")
                elif ct == "table-wrap":
                    _handle_fig_or_table(c, "table")

    if not raw_paragraphs:
        warnings.append({
            "code": "empty_or_no_content",
            "severity": "high",
            "detail": f"No body paragraphs extracted from '{path.name}'.",
        })

    return {
        "status": "completed" if raw_paragraphs else "failed",
        "backend": "jats_xml_native",
        "title": doc_title,
        "page_count": None,
        "page_map": [],
        "raw_sections": raw_sections,
        "raw_paragraphs": raw_paragraphs,
        "figures_and_tables": figures_and_tables,
        "warnings": warnings,
    }


def parse_latex(path: Path) -> dict[str, Any]:
    """Parse LaTeX `.tex` manuscript preserving native section hierarchy, labels, and tables."""
    raw, bad_chars = read_text_loss_checked(path)
    warnings: list[dict[str, Any]] = []
    if bad_chars > 0:
        warnings.append({
            "code": "decoding_loss",
            "severity": "medium",
            "detail": f"Replaced {bad_chars} malformed UTF-8 byte sequence(s) while reading '{path.name}'.",
        })
    lines = raw.splitlines()
    # Strip pure comments while keeping line numbers aligned
    cleaned_lines = [re.sub(r"(?<!\\)%.*$", "", ln) for ln in lines]

    full_txt = "\n".join(cleaned_lines)
    m_title = re.search(r"\\title(?:\[[^\]]*\])?\{([^}]+)\}", full_txt)
    doc_title = re.sub(r"\s+", " ", m_title.group(1)).strip() if m_title else path.stem

    raw_sections: list[dict[str, Any]] = []
    raw_paragraphs: list[dict[str, Any]] = []
    figures_and_tables: list[dict[str, Any]] = []

    sec_counters = [0, 0, 0]
    cur_sec: int | None = None
    para_buf: list[str] = []
    para_start = 1
    in_env: str | None = None
    env_buf: list[str] = []
    env_start = 1

    sec_cmd_re = re.compile(r"\\(section|subsection|subsubsection)(\*?)(?:\[[^\]]*\])?\{([^}]+)\}")

    def _flush_tex_para(end_ln: int) -> None:
        nonlocal para_buf, cur_sec
        if not para_buf:
            return
        txt = " ".join(para_buf).strip()
        para_buf = []
        txt = re.sub(r"\\(?:cite|citep|citet|ref|eqref)\{([^}]+)\}", r"[\1]", txt)
        txt = re.sub(r"\\(?:textbf|textit|emph|texttt)\{([^}]+)\}", r"\1", txt)
        txt = re.sub(r"\s+", " ", txt).strip()
        if not txt or txt.startswith("\\documentclass") or txt.startswith("\\usepackage"):
            return
        if cur_sec is None:
            raw_sections.append({"title": "Front Matter", "level_hint": 1, "line_start": para_start, "is_front_matter": True})
            cur_sec = 0
        raw_paragraphs.append({
            "sec_idx": cur_sec,
            "line_start": para_start,
            "line_end": end_ln,
            "text": txt,
        })

    def _finalize_tex_env(env_name: str, buf: list[str], start_ln: int, end_ln: int) -> None:
        nonlocal cur_sec
        blk = "\n".join(buf)
        if env_name == "abstract":
            body = re.sub(r"\\(?:begin|end)\{abstract\}", "", blk).strip()
            body = re.sub(r"\s+", " ", body)
            raw_sections.append({"title": "Abstract", "level_hint": 1, "line_start": start_ln, "is_front_matter": False})
            cur_sec = len(raw_sections) - 1
            if body:
                raw_paragraphs.append({"sec_idx": cur_sec, "line_start": start_ln, "line_end": end_ln, "text": body})
        elif env_name in {"figure", "figure*", "table", "table*"}:
            kind = "table" if env_name.startswith("table") else "figure"
            m_cap = re.search(r"\\caption(?:\[[^\]]*\])?\{([^}]+)\}", blk)
            m_lbl = re.search(r"\\label\{([^}]+)\}", blk)
            cap = m_cap.group(1).strip() if m_cap else f"{kind.capitalize()} (L{start_ln})"
            src_id = m_lbl.group(1).strip() if m_lbl else None
            cnt = sum(1 for x in figures_and_tables if x["kind"] == kind) + 1
            aid = f"{'TAB' if kind == 'table' else 'FIG'}-{cnt:03d}"
            rows: list[list[str]] = []
            if kind == "table":
                m_tab = re.search(r"\\begin\{tabular\}\{[^}]*\}(.*?)\\end\{tabular\}", blk, re.DOTALL)
                if m_tab:
                    for r_raw in m_tab.group(1).split("\\\\"):
                        r_clean = re.sub(r"\\(?:hline|toprule|midrule|bottomrule|cline\{[^}]+\})", "", r_raw).strip()
                        if "&" in r_clean:
                            rows.append([c.strip() for c in r_clean.split("&")])
            prefix = f"Table {cnt}: " if (kind == "table" and not cap.lower().startswith("table")) else (
                f"Figure {cnt}: " if (kind == "figure" and not cap.lower().startswith("fig")) else ""
            )
            full_cap = prefix + cap
            aliases = normalize_figure_or_table_aliases(aid, full_cap, kind)
            if src_id:
                aliases.append(src_id)
            figures_and_tables.append({
                "anchor_id": aid,
                "source_id": src_id,
                "kind": kind,
                "caption": full_cap,
                "line_start": start_ln,
                "line_end": end_ln,
                "locator": f"L{start_ln}-L{end_ln}",
                "extraction_status": "extracted_table" if rows else "caption_extracted",
                "rows": rows,
                "aliases": aliases,
            })

    for idx, ln in enumerate(cleaned_lines):
        line_no = idx + 1
        s = ln.strip()

        if in_env:
            env_buf.append(s)
            if f"\\end{{{in_env}}}" in s:
                _finalize_tex_env(in_env, env_buf, env_start, line_no)
                in_env = None
                env_buf = []
            continue

        started_env = False
        for env_name in ("abstract", "figure", "figure*", "table", "table*"):
            if f"\\begin{{{env_name}}}" in s:
                _flush_tex_para(line_no - 1)
                if f"\\end{{{env_name}}}" in s:
                    _finalize_tex_env(env_name, [s], line_no, line_no)
                else:
                    in_env = env_name
                    env_buf = [s]
                    env_start = line_no
                started_env = True
                break
        if started_env or in_env:
            continue

        m_sec = sec_cmd_re.search(s)
        if m_sec:
            _flush_tex_para(line_no - 1)
            cmd, star, stitle = m_sec.group(1), m_sec.group(2), m_sec.group(3).strip()
            lvl = {"section": 1, "subsection": 2, "subsubsection": 3}[cmd]
            if not star:
                sec_counters[lvl - 1] += 1
                for k in range(lvl, 3):
                    sec_counters[k] = 0
                num_str = ".".join(str(sec_counters[k]) for k in range(lvl))
                full_stitle = f"{num_str} {stitle}"
            else:
                full_stitle = stitle
            raw_sections.append({
                "title": full_stitle,
                "level_hint": lvl,
                "line_start": line_no,
                "is_front_matter": False,
            })
            cur_sec = len(raw_sections) - 1
            continue

        if not s:
            _flush_tex_para(line_no - 1)
            continue
        if any(s.startswith(cmd) for cmd in ("\\documentclass", "\\usepackage", "\\maketitle", "\\begin{document}", "\\end{document}", "\\bibliographystyle", "\\bibliography")):
            continue
        if not para_buf:
            para_start = line_no
        para_buf.append(s)

    _flush_tex_para(len(cleaned_lines))
    if not raw_paragraphs:
        warnings.append({
            "code": "empty_or_no_content",
            "severity": "high",
            "detail": f"No body paragraphs extracted from '{path.name}'.",
        })
    return {
        "status": "completed" if raw_paragraphs else "failed",
        "backend": "latex_native",
        "title": doc_title,
        "page_count": None,
        "page_map": [],
        "raw_sections": raw_sections,
        "raw_paragraphs": raw_paragraphs,
        "figures_and_tables": figures_and_tables,
        "warnings": warnings,
    }


def parse_json_input(path: Path) -> dict[str, Any]:
    """Normalize pre-extracted JSON document inputs into the unified raw elements contract."""
    try:
        data = require_dict(strict_json_read(path), "json_paper", source=path.as_posix())
    except NotesDataError as exc:
        return {
            "status": "failed",
            "backend": "json_native",
            "title": path.stem,
            "page_count": None,
            "page_map": [],
            "raw_sections": [],
            "raw_paragraphs": [],
            "figures_and_tables": [],
            "warnings": [{"code": exc.code.lower(), "severity": "high", "detail": exc.message}],
        }

    meta_obj = data.get("metadata") if isinstance(data.get("metadata"), dict) else {}
    doc_title = (
        meta_obj.get("title")
        or data.get("title")
        or path.stem
    )
    raw_sections: list[dict[str, Any]] = []
    sec_title_to_idx: dict[str, int] = {}

    for s in data.get("sections", []) if isinstance(data.get("sections"), list) else []:
        if not isinstance(s, dict):
            continue
        stitle = str(s.get("title") or s.get("heading") or "Untitled Section")
        raw_sections.append({
            "title": stitle,
            "source_id": s.get("id") or s.get("section_id"),
            "level_hint": int(s.get("level", 1)) if str(s.get("level", 1)).isdigit() else 1,
            "pdf_page": s.get("pdf_page") or s.get("page"),
            "printed_page": s.get("printed_page"),
            "is_front_matter": False,
        })
        sec_title_to_idx[stitle] = len(raw_sections) - 1

    raw_paragraphs: list[dict[str, Any]] = []
    for p in data.get("paragraphs", []) if isinstance(data.get("paragraphs"), list) else []:
        if not isinstance(p, dict):
            continue
        ptxt = str(p.get("text") or p.get("content") or "").strip()
        if not ptxt or p.get("is_cover"):
            continue
        st = str(p.get("section") or p.get("section_title") or "Front Matter")
        if st not in sec_title_to_idx:
            raw_sections.append({
                "title": st,
                "level_hint": 1,
                "pdf_page": p.get("pdf_page") or p.get("page"),
                "printed_page": p.get("printed_page"),
                "is_front_matter": st.lower().startswith("front matter"),
            })
            sec_title_to_idx[st] = len(raw_sections) - 1
        raw_paragraphs.append({
            "sec_idx": sec_title_to_idx[st],
            "source_id": p.get("id") or p.get("paragraph_id"),
            "pdf_page": p.get("pdf_page") or p.get("page"),
            "end_pdf_page": p.get("end_pdf_page") or p.get("pdf_page") or p.get("page"),
            "printed_page": p.get("printed_page"),
            "text": ptxt,
        })

    figures_and_tables: list[dict[str, Any]] = []
    for t in data.get("tables", []) if isinstance(data.get("tables"), list) else []:
        if not isinstance(t, dict):
            continue
        cnt = sum(1 for x in figures_and_tables if x["kind"] == "table") + 1
        aid = str(t.get("id") or f"TAB-{cnt:03d}")
        cap = str(t.get("caption") or aid)
        pp = t.get("pdf_page") or t.get("page")
        prp = t.get("printed_page")
        figures_and_tables.append({
            "anchor_id": aid,
            "kind": "table",
            "caption": cap,
            "pdf_page": pp,
            "printed_page": prp,
            "locator": f"p.{prp or pp}" if (prp or pp) else aid,
            "extraction_status": t.get("extraction_status") or ("extracted_table" if t.get("rows") else "caption_only"),
            "rows": t.get("rows", []) if isinstance(t.get("rows"), list) else [],
            "aliases": normalize_figure_or_table_aliases(aid, cap, "table"),
        })
    for f in data.get("figures", []) if isinstance(data.get("figures"), list) else []:
        if not isinstance(f, dict):
            continue
        cnt = sum(1 for x in figures_and_tables if x["kind"] == "figure") + 1
        aid = str(f.get("id") or f"FIG-{cnt:03d}")
        cap = str(f.get("caption") or aid)
        pp = f.get("pdf_page") or f.get("page")
        prp = f.get("printed_page")
        figures_and_tables.append({
            "anchor_id": aid,
            "kind": "figure",
            "caption": cap,
            "pdf_page": pp,
            "printed_page": prp,
            "locator": f"p.{prp or pp}" if (prp or pp) else aid,
            "extraction_status": "caption_extracted",
            "rows": [],
            "aliases": normalize_figure_or_table_aliases(aid, cap, "figure"),
        })

    warnings_val = data.get("boundaries_and_uncertainty", data.get("skeleton_warnings", []))
    warnings = list(warnings_val) if isinstance(warnings_val, list) else []
    if not raw_paragraphs and not warnings:
        warnings.append({
            "code": "empty_or_no_content",
            "severity": "high",
            "detail": f"JSON input '{path.name}' contains no extractable body paragraphs (if this is case.json, pass the actual paper file).",
        })

    return {
        "status": data.get("status") or ("completed" if raw_paragraphs else "failed"),
        "backend": "json_native",
        "title": str(doc_title),
        "page_count": data.get("page_count"),
        "page_map": data.get("page_map", []) if isinstance(data.get("page_map"), list) else [],
        "raw_sections": raw_sections,
        "raw_paragraphs": raw_paragraphs,
        "figures_and_tables": figures_and_tables,
        "warnings": warnings,
    }


# ---------------------------------------------------------------------------
# Unified Skeleton Assembly (`paper_skeleton.json`)
# ---------------------------------------------------------------------------

def _extract_metadata_hints(input_path: Path, raw_paragraphs: list[dict[str, Any]], doc_title: str) -> dict[str, Any]:
    """Heuristically extract DOI and publication year hints from front-matter text/filename without fabrication."""
    head_text = " ".join(p.get("text", "") for p in raw_paragraphs[:8]) + " " + doc_title
    doi_m = re.search(r"\b(10\.\d{4,9}/[^\s,;\"'<>)\]]+)", head_text)
    doi = doi_m.group(1).rstrip(".") if doi_m else None
    year = None
    yr_m = re.search(r"(?:©|copyright|published|received|accepted|vol\.[^.]{0,30})\D*((?:19|20)\d{2})\b", head_text, re.IGNORECASE)
    if yr_m:
        year = int(yr_m.group(1))
    else:
        fn_yr = re.search(r"((?:19|20)\d{2})", input_path.stem)
        if fn_yr:
            year = int(fn_yr.group(1))
    return {"doi": doi, "year": year}


def build_paper_skeleton(input_path: Path, password: str = "") -> dict[str, Any]:
    suffix = input_path.suffix.lower()
    lower_name = input_path.name.lower()
    if suffix == ".pdf":
        raw = parse_pdf_to_raw_elements(input_path, password=password)
        fmt = "pdf"
    elif suffix in {".md", ".markdown"}:
        raw = parse_markdown_or_text(input_path, is_markdown=True)
        fmt = "markdown"
    elif suffix in {".xml", ".nxml"} or lower_name.endswith(".xml.txt") or lower_name.endswith(".nxml.txt"):
        raw = parse_jats_xml(input_path)
        fmt = "jats_xml"
    elif suffix == ".tex":
        raw = parse_latex(input_path)
        fmt = "latex"
    elif suffix == ".json":
        raw = parse_json_input(input_path)
        fmt = "json"
    else:
        head_probe = input_path.read_text(encoding="utf-8-sig", errors="ignore")[:300].lstrip()
        if head_probe.startswith(("<?xml", "<article", "<pmc-articleset")):
            raw = parse_jats_xml(input_path)
            fmt = "jats_xml"
        else:
            raw = parse_markdown_or_text(input_path, is_markdown=False)
            fmt = "plaintext"

    raw_sections = raw["raw_sections"]
    raw_paragraphs = raw["raw_paragraphs"]

    # Map raw section index -> paragraphs
    sec_to_raw_paras: dict[int, list[dict[str, Any]]] = {i: [] for i in range(len(raw_sections))}
    for rp in raw_paragraphs:
        sec_to_raw_paras.setdefault(rp["sec_idx"], []).append(rp)

    sections: list[dict[str, Any]] = []
    paragraphs: list[dict[str, Any]] = []
    quant_candidates: list[dict[str, Any]] = []
    cond_candidates: list[dict[str, Any]] = []

    core_order = 0
    for r_idx, rsec in enumerate(raw_sections):
        r_paras = sec_to_raw_paras.get(r_idx, [])
        is_fm = bool(rsec.get("is_front_matter"))
        # Skip empty front-matter placeholder
        if is_fm and not r_paras:
            continue

        sec_id = f"SEC-{len(sections) + 1:03d}"
        sec_num, lvl, clean_title = parse_heading_number_and_level(
            rsec["title"], default_level=int(rsec.get("level_hint", 1))
        )
        is_non_core = is_fm or bool(NON_CORE_SECTION_RE.match(rsec["title"].strip()))
        # Core sections must contain body paragraphs (container headings with 0 direct paragraphs are structural parents)
        is_core = (not is_non_core) and (len(r_paras) > 0)
        if is_core:
            core_order += 1

        sec_para_ids: list[str] = []
        for rp in r_paras:
            pid = f"P-{len(paragraphs) + 1:04d}"
            sec_para_ids.append(pid)
            pp = rp.get("pdf_page")
            prp = rp.get("printed_page")
            ls = rp.get("line_start")
            le = rp.get("line_end")
            src_id = rp.get("source_id")

            if pp is not None:
                loc = f"p.{prp} (pdf p.{pp})" if (prp and prp != pp) else f"p.{prp or pp}"
            elif ls is not None:
                loc = f"L{ls}-L{le}" if (le and le != ls) else f"L{ls}"
            elif src_id:
                loc = f"jats:{src_id}"
            else:
                loc = pid

            ptxt = rp["text"]
            p_nums = extract_numbers_from_text(ptxt)
            p_entry: dict[str, Any] = {
                "anchor_id": pid,
                "source_paragraph_id": src_id,
                "section_id": sec_id,
                "section_title": rsec["title"],
                "pdf_page": pp,
                "printed_page": prp,
                "line_start": ls,
                "line_end": le,
                "locator": loc,
                "numbers_in_text": p_nums,
                "text": ptxt,
            }
            paragraphs.append(p_entry)

            # Extract sentence-level quantitative and precondition/limitation candidates
            if not is_non_core:
                for sent in split_academic_sentences(ptxt):
                    if QUANT_SENTENCE_RE.search(sent):
                        s_nums = extract_numbers_from_text(sent)
                        if s_nums:
                            quant_candidates.append({
                                "anchor_id": pid,
                                "section_id": sec_id,
                                "locator": loc,
                                "numbers": s_nums[:12],
                                "sentence": sent,
                            })
                    matched_cats: list[str] = []
                    for cat_name, pat in CONDITION_PATTERNS:
                        if pat.search(sent):
                            matched_cats.append(cat_name)
                    if matched_cats:
                        cond_candidates.append({
                            "anchor_id": pid,
                            "section_id": sec_id,
                            "locator": loc,
                            "categories": matched_cats,
                            "sentence": sent,
                        })

        pp_sec = rsec.get("pdf_page")
        prp_sec = rsec.get("printed_page")
        ls_sec = rsec.get("line_start")
        if pp_sec is not None:
            sec_loc = f"p.{prp_sec} (pdf p.{pp_sec})" if (prp_sec and prp_sec != pp_sec) else f"p.{prp_sec or pp_sec}"
        elif ls_sec is not None:
            sec_loc = f"L{ls_sec}"
        elif rsec.get("source_id"):
            sec_loc = f"jats:{rsec['source_id']}"
        else:
            sec_loc = sec_para_ids[0] if sec_para_ids else sec_id

        sections.append({
            "section_id": sec_id,
            "source_section_id": rsec.get("source_id"),
            "order_index": len(sections) + 1,
            "core_order_index": core_order if is_core else None,
            "number": sec_num,
            "level": lvl,
            "title": rsec["title"],
            "clean_title": clean_title,
            "is_core_section": is_core,
            "pdf_page": pp_sec,
            "printed_page": prp_sec,
            "line_start": ls_sec,
            "locator": sec_loc,
            "anchor_start": sec_para_ids[0] if sec_para_ids else None,
            "anchor_end": sec_para_ids[-1] if sec_para_ids else None,
            "paragraph_count": len(sec_para_ids),
            "paragraph_ids": sec_para_ids,
        })

    # Enrich table numbers_in_text so numeric verifier can validate numbers cited from extracted tables
    figures_and_tables = raw["figures_and_tables"]
    for item in figures_and_tables:
        flat_text = item.get("caption", "")
        for row in item.get("rows", []):
            flat_text += " " + " ".join(str(c) for c in row)
        item["numbers_in_text"] = extract_numbers_from_text(flat_text)

    # Build fast valid anchor lookup summary
    valid_anchors = {
        "paragraph_anchors": [p["anchor_id"] for p in paragraphs],
        "source_paragraph_ids": [p["source_paragraph_id"] for p in paragraphs if p.get("source_paragraph_id")],
        "section_anchors": [s["section_id"] for s in sections],
        "figure_and_table_anchors": [ft["anchor_id"] for ft in figures_and_tables],
        "figure_and_table_aliases": {
            alias: ft["anchor_id"]
            for ft in figures_and_tables
            for alias in ft.get("aliases", [])
        },
    }

    metadata_hints = _extract_metadata_hints(input_path, raw_paragraphs, raw["title"])

    return {
        "schema_version": "1.1",
        "source_file": input_path.name,
        "source_path": input_path.as_posix(),
        "input_format": fmt,
        "backend": raw["backend"],
        "status": raw["status"],
        "document_title": raw["title"],
        "metadata_hints": metadata_hints,
        "page_count": raw["page_count"],
        "page_map": raw["page_map"],
        "stats": {
            "total_sections": len(sections),
            "core_sections": sum(1 for s in sections if s["is_core_section"]),
            "total_paragraphs": len(paragraphs),
            "total_figures": sum(1 for x in figures_and_tables if x["kind"] == "figure"),
            "total_tables": sum(1 for x in figures_and_tables if x["kind"] == "table"),
            "quantitative_candidates": len(quant_candidates),
            "condition_and_limit_candidates": len(cond_candidates),
            "warning_count": len(raw["warnings"]),
        },
        "sections": sections,
        "paragraphs": paragraphs,
        "figures_and_tables": figures_and_tables,
        "quantitative_candidates": quant_candidates,
        "condition_and_limit_candidates": cond_candidates,
        "valid_anchor_index": valid_anchors,
        "skeleton_warnings": raw["warnings"],
    }


def render_skeleton_markdown(skeleton: dict[str, Any]) -> str:
    """Render a compact human/Agent-readable outline of sections, anchors, tables, and boundary cues."""
    hints = skeleton.get("metadata_hints") or {}
    lines: list[str] = [
        f"# Paper Structure Skeleton: {skeleton.get('document_title', '')}",
        "",
        f"- **Source**: `{skeleton.get('source_file')}` (`{skeleton.get('input_format')}` via `{skeleton.get('backend')}`)",
        f"- **Metadata Hints**: `year={hints.get('year')}` | `doi={hints.get('doi')}`",
        f"- **Extraction Status**: `{skeleton.get('status')}`",
        f"- **Core Sections (with body paragraphs)**: `{skeleton['stats']['core_sections']}` / `{skeleton['stats']['total_sections']}` | "
        f"**Paragraphs**: `{skeleton['stats']['total_paragraphs']}` | "
        f"**Figures**: `{skeleton['stats']['total_figures']}` | **Tables**: `{skeleton['stats']['total_tables']}`",
        "",
        "## 1. Native Section Hierarchy (Original Order)",
        "",
        "| Order | Section ID | Core | Level | Original Title | Locator | Paragraph Span |",
        "|---|---|---|---|---|---|---|",
    ]
    for s in skeleton.get("sections", []):
        span = f"`{s['anchor_start']}..{s['anchor_end']}`" if s.get("anchor_start") else "*(no body paras)*"
        lines.append(
            f"| {s['order_index']} | `{s['section_id']}` | {'Yes' if s['is_core_section'] else 'No'} | "
            f"L{s['level']} | {s['title']} | {s['locator']} | {span} ({s['paragraph_count']}) |"
        )

    if skeleton.get("figures_and_tables"):
        lines.extend(["", "## 2. Figures & Tables Anchor Index", ""])
        for ft in skeleton["figures_and_tables"]:
            lines.append(
                f"- **`{ft['anchor_id']}`** ({ft['kind']}, {ft['locator']}, `{ft['extraction_status']}`): {ft['caption']}"
            )
            for r in ft.get("rows", [])[:10]:
                lines.append(f"  - Row: `{' | '.join(str(c) for c in r)}`")

    if skeleton.get("condition_and_limit_candidates"):
        lines.extend(["", "## 3. Detected Precondition, Assumption & Limitation Candidates", ""])
        for c in skeleton["condition_and_limit_candidates"][:30]:
            cats = ", ".join(c["categories"])
            lines.append(f"- [`{c['anchor_id']}` | {c['locator']} | *{cats}*] {c['sentence']}")

    if skeleton.get("quantitative_candidates"):
        lines.extend(["", "## 4. Top Quantitative Finding Candidates", ""])
        for q in skeleton["quantitative_candidates"][:30]:
            lines.append(f"- [`{q['anchor_id']}` | {q['locator']}] {q['sentence']}")

    if skeleton.get("skeleton_warnings"):
        lines.extend(["", "## 5. Skeleton Warnings & Extraction Boundaries", ""])
        for w in skeleton["skeleton_warnings"]:
            lines.append(f"- **`{w.get('code', w.get('kind', 'warning'))}`** (`{w.get('severity', 'info')}`): {w.get('detail', '')}")

    lines.extend(["", "## 6. Full Anchored Paragraphs", ""])
    for p in skeleton.get("paragraphs", []):
        src_tag = f" | src:{p['source_paragraph_id']}" if p.get("source_paragraph_id") else ""
        lines.append(f"### `{p['anchor_id']}` ({p['section_id']}: {p['section_title']} | {p['locator']}{src_tag})")
        lines.append(p["text"])
        lines.append("")

    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Extract native section hierarchy, fine-grained paragraph/table/figure anchors, and condition candidates."
    )
    parser.add_argument("--input", required=True, help="Path to input paper (.pdf, .md, .xml/.nxml, .tex, .json, .txt).")
    parser.add_argument("--out", required=True, help="Output path for paper_skeleton.json.")
    parser.add_argument("--out-md", default=None, help="Optional output path for readable paper_skeleton.md.")
    parser.add_argument("--password", default="", help="Optional password for encrypted PDFs.")
    args = parser.parse_args()

    in_path = Path(args.input)
    if not in_path.exists():
        print(strict_json_dumps({"error": f"Input file not found: {in_path}"}), file=sys.stderr)
        return 2

    skeleton = build_paper_skeleton(in_path, password=args.password)

    out_path = Path(args.out)
    atomic_write_text(out_path, strict_json_dumps(skeleton))

    if args.out_md:
        md_path = Path(args.out_md)
        atomic_write_text(md_path, render_skeleton_markdown(skeleton))

    print(
        strict_json_dumps(
            {
                "status": skeleton["status"],
                "source_file": skeleton["source_file"],
                "input_format": skeleton["input_format"],
                "backend": skeleton["backend"],
                "document_title": skeleton["document_title"],
                "stats": skeleton["stats"],
                "out_json": out_path.as_posix(),
                "out_md": Path(args.out_md).as_posix() if args.out_md else None,
            }
        )
    )
    return 0 if skeleton["status"] != "failed" else 1


if __name__ == "__main__":
    sys.exit(main())
