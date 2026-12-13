#!/usr/bin/env python3
"""Scientific PDF text normalization, PUA Symbol recovery, kerning repair, and de-hyphenation."""

from __future__ import annotations

import re
from typing import Any

# Common Unicode ligatures and whitespace quirks in academic PDFs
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
    "\u00ad": "",  # soft hyphen
}

# Private Use Area (U+F000-U+F0FF) mapping from legacy Symbol / Wingdings / MathType fonts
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

# Detect runs of >=4 single-letter tokens separated by single spaces (e.g. "o nw a l l s")
_KERNING_RUN_RE = re.compile(r"(?:(?<![A-Za-z0-9])[A-Za-z](?: [A-Za-z]){3,}(?![A-Za-z0-9]))")

# Short (<=4 char) English words that may appear split inside kerning-corrupted runs
_COMMON_SHORT_WORDS = {
    "a", "an", "as", "at", "be", "by", "do", "for", "from", "if", "in", "is", "it",
    "of", "on", "or", "so", "the", "to", "up", "we", "and", "are", "but", "can", "had",
    "has", "not", "our", "out", "per", "see", "set", "two", "use", "via", "was", "with",
    "that", "this", "then", "than", "were", "when", "used", "into", "over", "each",
    "both", "fig", "show", "data", "line", "rate", "time", "area", "mass", "load",
}

# Known academic section-heading words frequently split by PDF small-caps fonts (e.g. "M ETHODS")
_SMALL_CAPS_WORDS = frozenset(
    {
        "ABSTRACT",
        "INTRODUCTION",
        "BACKGROUND",
        "METHODS",
        "MATERIALS",
        "RESULTS",
        "DISCUSSION",
        "CONCLUSION",
        "CONCLUSIONS",
        "REFERENCES",
        "ACKNOWLEDGMENTS",
        "ACKNOWLEDGEMENTS",
        "APPENDIX",
        "EXPERIMENTAL",
        "EXPERIMENTS",
        "PRINCIPLE",
        "PRINCIPLES",
        "FABRICATION",
        "PROTOTYPE",
        "EVALUATION",
        "PERFORMANCE",
        "ANALYSIS",
        "MODELING",
        "MODELLING",
        "DESIGN",
        "SUMMARY",
        "OVERVIEW",
        "SUPPLEMENTARY",
    }
)

# Prefixes whose line-end hyphen denotes a genuine compound word rather than a soft break
_COMPOUND_HYPHEN_PREFIXES = frozenset(
    {
        "additive",
        "anti",
        "auto",
        "bio",
        "co",
        "cross",
        "double",
        "electro",
        "high",
        "inter",
        "intra",
        "low",
        "meta",
        "micro",
        "multi",
        "nano",
        "non",
        "over",
        "post",
        "pre",
        "quasi",
        "re",
        "real",
        "self",
        "semi",
        "single",
        "sub",
        "three",
        "two",
        "under",
        "well",
    }
)

# Standalone second-part tokens in hyphenated compounds (e.g. "evidence-\nbased", "data-\ndriven")
_COMPOUND_HYPHEN_SUFFIXES = frozenset(
    {
        "assisted",
        "aware",
        "based",
        "controlled",
        "dependent",
        "driven",
        "fold",
        "free",
        "guided",
        "independent",
        "informed",
        "known",
        "level",
        "like",
        "made",
        "only",
        "oriented",
        "powered",
        "related",
        "rich",
        "scale",
        "specific",
        "type",
        "wise",
    }
)


def has_kerning_corruption(text: str) -> bool:
    """Detect severe single-char spacing splits like 'o nw a l l s .F i g u r e1 C'."""
    tokens = text.split()
    if len(tokens) < 6:
        return False
    single_alpha = sum(
        1 for tok in tokens if len(tok) == 1 and tok.isalpha() and tok not in {"a", "A", "I"}
    )
    return single_alpha >= 5 and (single_alpha / len(tokens)) >= 0.45


def recover_pua_symbols(text: str) -> tuple[str, dict[str, Any]]:
    """Replace known PUA Symbol glyphs and report unmapped PUA codepoints."""
    replaced = 0
    unmapped: dict[str, int] = {}

    def _sub(match: re.Match[str]) -> str:
        nonlocal replaced
        ch = match.group(0)
        if ch in PUA_SYMBOL_MAP:
            replaced += 1
            return PUA_SYMBOL_MAP[ch]
        code = f"U+{ord(ch):04X}"
        unmapped[code] = unmapped.get(code, 0) + 1
        return ch

    cleaned = _PUA_RE.sub(_sub, text)
    return cleaned, {"pua_replaced": replaced, "unmapped_pua": unmapped}


def normalize_ligatures_and_spaces(text: str) -> tuple[str, int]:
    """Normalize PDF ligatures, non-breaking spaces, and zero-width characters."""
    count = 0
    out_chars: list[str] = []
    for ch in text:
        if ch in LIGATURE_MAP:
            count += 1
            out_chars.append(LIGATURE_MAP[ch])
        else:
            out_chars.append(ch)
    cleaned = "".join(out_chars)
    cleaned = re.sub(r"[ \t]+", " ", cleaned)
    return cleaned, count


def repair_kerning_artifacts(text: str) -> tuple[str, int]:
    """Conservatively repair severe single-character kerning splits (e.g. 'F i g u r e').

    Never merges legitimate standalone words/articles before uppercase acronyms (e.g. 'A GPU', 'I II')
    and only inserts missing post-period spaces when the line exhibits kerning corruption.
    """
    repairs = 0
    kerning_line = has_kerning_corruption(text)

    def _collapse_run(m: re.Match[str]) -> str:
        nonlocal repairs
        segment = m.group(0)
        joined = segment.replace(" ", "")
        # Avoid collapsing legitimate author initials like "E. V. Eason" (dots present)
        if len(joined) >= 5 or joined.lower() in _COMMON_SHORT_WORDS:
            repairs += 1
            return joined
        return segment

    # Fix decimal kerning spaces like "0 . 5" -> "0.5" (only when whitespace actually exists)
    new_text, dec_subs = re.subn(r"(?<=\d)(?:\s+\.\s*|\s*\.\s+)(?=\d)", ".", text)
    repairs += dec_subs

    # Only fix missing space after period before capitalized word on kerning-corrupted lines
    if kerning_line:
        new_text, dot_subs = re.subn(r"(?<=[a-z0-9])\.(?=[A-Z][a-z])", ". ", new_text)
        repairs += dot_subs

    # Collapse long single-letter runs (>= 4 single letters separated by spaces)
    new_text = _KERNING_RUN_RE.sub(_collapse_run, new_text)

    # Fix known small-caps split spacing like "M ETHODS" / "F ABRICATION" without touching "A GPU" or "I II"
    def _fix_small_caps(m: re.Match[str]) -> str:
        nonlocal repairs
        first, rest = m.group(1), m.group(2)
        combined = first + rest
        if combined in _SMALL_CAPS_WORDS:
            repairs += 1
            return combined
        return m.group(0)

    new_text = re.sub(r"\b([A-Z])\s+([A-Z]{3,})\b", _fix_small_caps, new_text)
    # Fix spurious space before punctuation from inline superscript/ORCID icon: "Guo , Member"
    new_text = re.sub(r"\s+([,;:])", r"\1", new_text)
    return new_text, repairs


def join_wrapped_lines(lines: list[str]) -> tuple[str, int]:
    """Join wrapped body lines cleanly while preserving genuine compound hyphens."""
    if not lines:
        return "", 0
    dehyphenations = 0
    buf = ""
    for raw_line in lines:
        line = raw_line.strip()
        if not line:
            continue
        if not buf:
            buf = line
            continue
        if buf.endswith("-") and not buf.endswith("--") and re.match(r"^[a-z]", line):
            tail_token = buf[:-1].split()[-1] if buf[:-1].split() else ""
            prefix_word = tail_token.lower()
            head_m = re.match(r"^[a-z]+", line)
            head_word = head_m.group(0).lower() if head_m else ""
            # Preserve genuine compound hyphens (known prefixes, standalone compound suffixes, or chained hyphens)
            if (
                prefix_word in _COMPOUND_HYPHEN_PREFIXES
                or head_word in _COMPOUND_HYPHEN_SUFFIXES
                or "-" in prefix_word
            ):
                buf = buf + line
            else:
                buf = buf[:-1] + line
                dehyphenations += 1
        else:
            buf = buf + " " + line
    return re.sub(r"\s{2,}", " ", buf).strip(), dehyphenations


def clean_scientific_text(text: str, repair_kerning: bool = True) -> tuple[str, dict[str, Any]]:
    """Apply full normalization pipeline and return cleaned text plus repair stats."""
    t1, lig_cnt = normalize_ligatures_and_spaces(text)
    t2, pua_stats = recover_pua_symbols(t1)
    kern_cnt = 0
    if repair_kerning:
        t2, kern_cnt = repair_kerning_artifacts(t2)
    t2 = re.sub(r"\s{2,}", " ", t2).strip()
    stats = {
        "ligatures_normalized": lig_cnt,
        "pua_replaced": pua_stats["pua_replaced"],
        "unmapped_pua": pua_stats["unmapped_pua"],
        "kerning_repairs": kern_cnt,
    }
    return t2, stats
