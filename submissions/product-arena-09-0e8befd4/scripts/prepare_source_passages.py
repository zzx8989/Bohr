#!/usr/bin/env python3
"""Read multi-format scientific papers (PDF / JATS XML / JSON / Markdown / TXT)
and produce fine-grained addressable passages & sentences (`source_passages.json`)
with exact provenance locators and atomic-decomposition signal tags.

Zero mandatory third-party dependencies (Python 3.9+ stdlib; adaptive `fitz` or `pypdf` for PDF).
Never fabricates missing PDF page numbers or metadata.
"""

from __future__ import annotations

import argparse
import json
import math
import re
import sys
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

_SCRIPT_DIR = str(Path(__file__).resolve().parent)
if _SCRIPT_DIR not in sys.path:
    sys.path.insert(0, _SCRIPT_DIR)

from nanopub_common import SCHEMA_VERSION, is_case_wrapper_json, is_task_instruction_markdown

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
    "\uf020": " ", "\uf025": "%", "\uf027": "′", "\uf028": "(", "\uf029": ")",
    "\uf02a": "×", "\uf02b": "+", "\uf02c": ",", "\uf02d": "−", "\uf02e": ".",
    "\uf02f": "/", "\uf03a": ":", "\uf03b": ";", "\uf03c": "<", "\uf03d": "=",
    "\uf03e": ">", "\uf044": "Δ", "\uf046": "Φ", "\uf047": "Γ", "\uf050": "Π",
    "\uf051": "Θ", "\uf053": "Σ", "\uf057": "Ω", "\uf061": "α", "\uf062": "β",
    "\uf063": "χ", "\uf064": "δ", "\uf065": "ε", "\uf066": "φ", "\uf067": "γ",
    "\uf068": "η", "\uf06b": "κ", "\uf06c": "λ", "\uf06d": "μ", "\uf06e": "ν",
    "\uf070": "π", "\uf071": "θ", "\uf072": "ρ", "\uf073": "σ", "\uf074": "τ",
    "\uf077": "ω", "\uf078": "ξ", "\uf079": "ψ", "\uf07a": "ζ", "\uf07e": "~",
    "\uf0a3": "≤", "\uf0a5": "∞", "\uf0ae": "→", "\uf0b0": "°", "\uf0b1": "±",
    "\uf0b3": "≥", "\uf0b4": "×", "\uf0b5": "∝", "\uf0b6": "∂", "\uf0b7": "•",
    "\uf0b8": "÷", "\uf0b9": "≠", "\uf0bb": "≈", "\uf0d6": "√", "\uf0d7": "⋅",
    "\uf0e5": "∑", "\uf0f2": "∫",
}

DOI_RE = re.compile(r"\b(10\.\d{4,9}/[-._;()/:A-Za-z0-9]+)\b")
YEAR_RE = re.compile(r"\b(19[89]\d|20[0-2]\d)\b")
HEADING_PDF_RE = re.compile(
    r"^(?:Abstract|ABSTRACT|Introduction|INTRODUCTION|Conclusion|CONCLUSION|Conclusions|CONCLUSIONS|"
    r"References|REFERENCES|Acknowledgments?|ACKNOWLEDGMENTS?|"
    r"(?:[IVX]{1,5}|\d+(?:\.\d+){0,2})[\.\s]+[A-Z][A-Za-z0-9,\-\s/()]{2,80})$"
)
CAPTION_RE = re.compile(
    r"^(?:Fig(?:ure)?\.?\s*S?\d+|TABLE\s+[IVXLCDM0-9]+|Table\s+\d+|图\s*\d+|表\s*\d+)\b"
)
WATERMARK_FRAGMENTS = (
    "downloaded from http",
    "authorized licensed use limited to",
    "all rights reserved",
)

ABBREV_PROTECT = (
    "Fig.", "Figs.", "Eq.", "Eqs.", "Ref.", "Refs.", "Tab.", "No.", "Vol.",
    "pp.", "et al.", "i.e.", "e.g.", "vs.", "cf.", "approx.", "ca.", "Dr.", "Prof.", "St.",
)

QUANT_RE = re.compile(
    r"(?:[<>≤≥≈~±]\s*\d|\b\d+(?:\.\d+)?\s*(?:%|mm/s|cm/s|m/s|mm|cm|m|μm|nm|mg|g|kg|"
    r"mN|N|kN|Pa|kPa|MPa|GPa|N/cm2|N/m2|V|kV|mV|Hz|kHz|MHz|mW|W|kW|mA|A|μA|°C|K|"
    r"s|ms|μs|min|h|dB|fold|times)\b|\bp\s*[<≤=]\s*0\.\d+)",
    re.IGNORECASE,
)
COMPARATIVE_RE = re.compile(
    r"\b(?:outperform\w*|exceed\w*|surpass\w*|higher\s+than|lower\s+than|greater\s+than|"
    r"faster\s+than|better\s+than|compared\s+(?:with|to)|versus|vs\.|superior\s+to|inferior\s+to)\b|"
    r"(?:优于|高于|低于|快于|超过|相比于?)",
    re.IGNORECASE,
)
CAUSAL_RE = re.compile(
    r"\b(?:caus\w+|lead\w*\s+to|result\w*\s+in|induc\w+|trigger\w*|inhib\w+|suppress\w*|"
    r"prevent\w*|promot\w*|due\s+to|because\s+of|attribut\w+\s+to|govern\w+\s+by)\b|"
    r"(?:导致|引起|诱发|抑制|促进|归因于|由于)",
    re.IGNORECASE,
)
CONDITIONAL_RE = re.compile(
    r"\b(?:under\b|when\b|if\b|at\s+\d|provided\s+that|in\s+the\s+range\s+of|"
    r"within\s+\d|for\s+humidity|on\s+[a-z,\s]+(?:wall|surface|substrate)s?)\b|"
    r"(?:在.{1,18}条件下|当.{1,18}时|在.{1,15}范围内)",
    re.IGNORECASE,
)
COMPOUND_RE = re.compile(
    r"(?:;\s+[A-Za-z\u4e00-\u9fff]|,\s*(?:whereas|while|and\s+(?:the|it|also|simultaneously)|but\s+)\b|"
    r"\bwhile\s+simultaneously\b|\bwhereas\b|不仅.{1,30}而且|同时.{2,30}(?:达到|降低|提高|保持))",
    re.IGNORECASE,
)
FAILURE_NEG_RE = re.compile(
    r"\b(?:fail\w*|breakdown|los(?:e|es|t)\s+adhesion|cannot\b|can\s+not\b|does\s+not\b|"
    r"do\s+not\b|no\s+significant|negligible|degrad\w+|instability|detach\w*|slip\w*)\b|"
    r"(?:失效|击穿|脱落|滑移|无法|无显著|未报告|未见)",
    re.IGNORECASE,
)
CROSS_MODAL_RE = re.compile(
    r"\b(?:Fig(?:ure)?s?\.?\s*S?\d+[A-Za-z]?|Tables?\s+[IVXLCDM0-9]+|TABLE\s+[IVXLCDM0-9]+|"
    r"Eq(?:uation)?s?\.?\s*\(?\d+\)?)\b|(?:图\s*\d+|表\s*\d+|公式\s*\(?\d+\)?)"
)
CITATION_RE = re.compile(
    r"(?:\[\s*\d+(?:\s*[,–\-]\s*\d+)*\s*\]|\([A-Z][A-Za-z\-]+\s+et\s+al\.?,?\s*(?:19|20)\d{2}[a-z]?\))"
)


def clean_scientific_text(raw: str) -> tuple[str, int, list[str]]:
    """Normalize ligatures, recover PUA Symbol glyphs, and collapse irregular whitespace."""
    text = raw
    for k, v in LIGATURE_MAP.items():
        if k in text:
            text = text.replace(k, v)
    pua_count = 0
    unmapped: set[str] = set()
    out_chars: list[str] = []
    for ch in text:
        code = ord(ch)
        if 0xE000 <= code <= 0xF8FF:
            if ch in PUA_SYMBOL_MAP:
                out_chars.append(PUA_SYMBOL_MAP[ch])
                pua_count += 1
            else:
                unmapped.add(f"U+{code:04X}")
                out_chars.append(ch)
        else:
            out_chars.append(ch)
    cleaned = "".join(out_chars)
    # Rejoin line-break hyphenated words (e.g., "electro-\nstatic" -> "electrostatic")
    cleaned = re.sub(r"([A-Za-z]{2,})-\s*\n\s*([a-z]{2,})", r"\1\2", cleaned)
    cleaned = re.sub(r"[ \t]+", " ", cleaned)
    return cleaned.strip(), pua_count, sorted(unmapped)


def split_sentences(text: str) -> list[str]:
    """Split scientific paragraph into sentences without breaking common abbreviations or decimals."""
    if not text.strip():
        return []
    protected = text.strip()
    placeholder_map: dict[str, str] = {}
    for idx, abbr in enumerate(ABBREV_PROTECT):
        token = f"__ABBR{idx}__"
        if abbr in protected:
            protected = protected.replace(abbr, token)
            placeholder_map[token] = abbr
    # Protect single uppercase initials like "R. Liu"
    protected = re.sub(r"\b([A-Z])\.\s+(?=[A-Z][a-z])", r"\1__INITDOT__ ", protected)
    # Split on sentence-ending punctuation followed by whitespace + capital/CJK/number/quote
    parts = re.split(r"(?<=[.!?。！？])\s+(?=[A-Z0-9(\[\"\'“\u4e00-\u9fff])|(?<=[。！？])", protected)
    sentences: list[str] = []
    for part in parts:
        restored = part.replace("__INITDOT__", ".")
        for token, abbr in placeholder_map.items():
            restored = restored.replace(token, abbr)
        restored = re.sub(r"\s+", " ", restored).strip()
        if restored:
            sentences.append(restored)
    return sentences if sentences else [re.sub(r"\s+", " ", text).strip()]


def analyze_claim_signals(text: str) -> dict[str, Any]:
    """Detect scientific claim patterns requiring atomic decomposition or special evidence handling."""
    signals: list[str] = []
    if QUANT_RE.search(text):
        signals.append("quantitative_metric")
    if COMPARATIVE_RE.search(text):
        signals.append("comparative")
    if CAUSAL_RE.search(text):
        signals.append("causal")
    if CONDITIONAL_RE.search(text):
        signals.append("conditional_scope")
    if COMPOUND_RE.search(text):
        signals.append("coordination_compound")
    if FAILURE_NEG_RE.search(text):
        signals.append("negation_or_failure_boundary")
    if CROSS_MODAL_RE.search(text):
        signals.append("cross_figure_or_table_ref")
    if CITATION_RE.search(text):
        signals.append("citation_marker")

    clause_breaks = len(COMPOUND_RE.findall(text))
    quant_matches = len(QUANT_RE.findall(text))
    recommended_splits = 1
    if "coordination_compound" in signals:
        recommended_splits = max(2, min(4, 1 + clause_breaks))
    elif quant_matches >= 3 and (" and " in text.lower() or "," in text):
        recommended_splits = 2

    high_value = any(
        s in signals
        for s in (
            "quantitative_metric",
            "comparative",
            "causal",
            "negation_or_failure_boundary",
        )
    )
    return {
        "signals": signals,
        "is_high_value_claim_candidate": high_value,
        "recommended_atomic_split_count": recommended_splits,
    }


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
        else:
            w += fs * 0.43
    return max(w, fs * 0.3)


def _group_spans_to_lines(spans: list[dict[str, Any]], page_width: float) -> list[dict[str, Any]]:
    """Group positioned spans into column-respecting horizontal text lines."""
    valid = [s for s in spans if not s.get("rotated") and s["text"].strip()]
    if not valid:
        return []
    valid.sort(key=lambda s: (round(s["y0"] / 3.0), s["x0"]))
    lines: list[dict[str, Any]] = []
    mid_x = page_width * 0.5
    for sp in valid:
        placed = False
        for ln in reversed(lines[-8:]):
            same_y = abs(sp["y0"] - ln["y0"]) <= max(3.8, min(sp["fs"], ln["fs"]) * 0.48)
            gap = sp["x0"] - ln["x1"]
            crosses_center_gap = (ln["x1"] < mid_x - 6.0 and sp["x0"] > mid_x + 6.0 and gap > 14.0)
            if same_y and -6.0 <= gap <= max(28.0, ln["fs"] * 2.8) and not crosses_center_gap:
                need_space = gap > max(1.4, ln["fs"] * 0.14) and not ln["text"].endswith((" ", "-", "/"))
                ln["text"] += (" " if need_space else "") + sp["text"].strip()
                ln["x1"] = max(ln["x1"], sp["x1"])
                ln["y0"] = min(ln["y0"], sp["y0"])
                ln["y1"] = max(ln["y1"], sp["y1"])
                placed = True
                break
        if not placed:
            lines.append(
                {
                    "x0": sp["x0"],
                    "y0": sp["y0"],
                    "x1": sp["x1"],
                    "y1": sp["y1"],
                    "fs": sp["fs"],
                    "text": sp["text"].strip(),
                }
            )
    return lines


def _order_lines_into_paragraphs(
    lines: list[dict[str, Any]], page_width: float, page_height: float
) -> tuple[list[dict[str, Any]], str | None]:
    """Order page lines in reading order (full-width header/title -> left col -> right col) and merge paragraphs."""
    if not lines:
        return [], None
    printed_page: str | None = None
    body_lines: list[dict[str, Any]] = []
    for ln in lines:
        low = ln["text"].lower().strip()
        if any(w in low for w in WATERMARK_FRAGMENTS):
            continue
        # Detect top/bottom page numbers or running headers
        if (ln["y0"] < page_height * 0.065 or ln["y1"] > page_height * 0.935) and len(ln["text"]) <= 120:
            m_pg = re.search(r"\b(\d{1,4})\b", ln["text"])
            if m_pg and printed_page is None and len(ln["text"].strip()) <= 18:
                printed_page = m_pg.group(1)
            if len(ln["text"]) < 95:
                continue
        body_lines.append(ln)

    if not body_lines:
        return [], printed_page

    mid_x = page_width * 0.5
    left_cnt = sum(1 for ln in body_lines if ln["x1"] <= mid_x + 12.0 and (ln["x1"] - ln["x0"]) < page_width * 0.48)
    right_cnt = sum(1 for ln in body_lines if ln["x0"] >= mid_x - 12.0 and (ln["x1"] - ln["x0"]) < page_width * 0.48)
    is_two_col = left_cnt >= 5 and right_cnt >= 5

    if not is_two_col:
        ordered_groups = [("single", sorted(body_lines, key=lambda l: (l["y0"], l["x0"])))]
    else:
        # Partition by full-width spanning lines (titles, wide abstracts, wide captions)
        full_lines = [
            ln for ln in body_lines
            if ln["x0"] < mid_x - 35.0 and ln["x1"] > mid_x + 35.0
        ]
        col_lines = [ln for ln in body_lines if ln not in full_lines]
        full_lines.sort(key=lambda l: l["y0"])
        # Band split around full-width elements
        ordered_groups = []
        cursor_y = -1.0
        for fl in full_lines:
            band = [ln for ln in col_lines if cursor_y < ln["y0"] < fl["y0"] - 2.0]
            if band:
                left_b = sorted([ln for ln in band if (ln["x0"] + ln["x1"]) * 0.5 <= mid_x], key=lambda l: l["y0"])
                right_b = sorted([ln for ln in band if (ln["x0"] + ln["x1"]) * 0.5 > mid_x], key=lambda l: l["y0"])
                if left_b:
                    ordered_groups.append(("left", left_b))
                if right_b:
                    ordered_groups.append(("right", right_b))
            ordered_groups.append(("full", [fl]))
            cursor_y = fl["y0"]
        rem = [ln for ln in col_lines if ln["y0"] >= cursor_y - 2.0]
        if rem:
            left_b = sorted([ln for ln in rem if (ln["x0"] + ln["x1"]) * 0.5 <= mid_x], key=lambda l: l["y0"])
            right_b = sorted([ln for ln in rem if (ln["x0"] + ln["x1"]) * 0.5 > mid_x], key=lambda l: l["y0"])
            if left_b:
                ordered_groups.append(("left", left_b))
            if right_b:
                ordered_groups.append(("right", right_b))

    paragraphs: list[dict[str, Any]] = []
    for col_tag, grp in ordered_groups:
        cur: dict[str, Any] | None = None
        for ln in grp:
            txt = ln["text"].strip()
            if not txt:
                continue
            is_heading = bool(HEADING_PDF_RE.match(txt)) and len(txt) <= 95
            is_caption = bool(CAPTION_RE.match(txt))
            if cur is None:
                cur = {
                    "text": txt,
                    "x0": ln["x0"], "y0": ln["y0"], "x1": ln["x1"], "y1": ln["y1"],
                    "fs": ln["fs"], "col": col_tag,
                    "kind": "heading" if is_heading else ("caption" if is_caption else "paragraph"),
                }
                if is_heading:
                    paragraphs.append(cur)
                    cur = None
                continue

            v_gap = ln["y0"] - cur["y1"]
            fs_diff = abs(ln["fs"] - cur["fs"])
            indent_jump = (ln["x0"] - cur["x0"]) > max(10.0, cur["fs"] * 1.1) and cur["text"].endswith((".", ":", "。"))
            new_para = (
                is_heading
                or is_caption
                or (cur["kind"] == "caption" and v_gap > cur["fs"] * 0.85)
                or v_gap > max(8.5, cur["fs"] * 0.95)
                or fs_diff > 1.6
                or indent_jump
            )
            if new_para:
                paragraphs.append(cur)
                cur = {
                    "text": txt,
                    "x0": ln["x0"], "y0": ln["y0"], "x1": ln["x1"], "y1": ln["y1"],
                    "fs": ln["fs"], "col": col_tag,
                    "kind": "heading" if is_heading else ("caption" if is_caption else "paragraph"),
                }
                if is_heading:
                    paragraphs.append(cur)
                    cur = None
            else:
                if cur["text"].endswith("-") and txt and txt[0].islower():
                    cur["text"] = cur["text"][:-1] + txt
                else:
                    cur["text"] = cur["text"] + " " + txt
                cur["x0"] = min(cur["x0"], ln["x0"])
                cur["y0"] = min(cur["y0"], ln["y0"])
                cur["x1"] = max(cur["x1"], ln["x1"])
                cur["y1"] = max(cur["y1"], ln["y1"])
        if cur is not None:
            paragraphs.append(cur)

    return paragraphs, printed_page


def extract_from_pdf(pdf_path: Path) -> tuple[dict[str, Any], list[dict[str, Any]], list[dict[str, Any]], str]:
    """Extract metadata, passages, and honest boundaries from a PDF using fitz or pypdf."""
    boundaries: list[dict[str, Any]] = []
    passages_raw: list[dict[str, Any]] = []
    meta: dict[str, Any] = {
        "title": None,
        "authors": [],
        "year": None,
        "doi": None,
        "venue_or_journal": None,
        "page_count": 0,
    }
    backend = "none"
    total_pua_recovered = 0
    unmapped_pua_all: set[str] = set()

    # Try PyMuPDF (fitz) first
    fitz_mod = None
    try:
        import fitz  # type: ignore
        fitz_mod = fitz
    except ImportError:
        fitz_mod = None

    fitz_failed_non_lock = False
    if fitz_mod is not None:
        backend = "pymupdf_fitz"
        try:
            doc = fitz_mod.open(str(pdf_path))
            if doc.is_encrypted and not doc.authenticate(""):
                boundaries.append({
                    "type": "encrypted_pdf_locked",
                    "severity": "high",
                    "detail": f"PDF '{pdf_path.name}' is password-encrypted and could not be unlocked with empty password.",
                })
                return meta, [], boundaries, backend
            meta["page_count"] = len(doc)
            pdf_meta = doc.metadata or {}
            if pdf_meta.get("title") and len(str(pdf_meta["title"]).strip()) > 4:
                meta["title"] = str(pdf_meta["title"]).strip()
            if pdf_meta.get("author"):
                meta["authors"] = [a.strip() for a in re.split(r"[;,]| and ", str(pdf_meta["author"])) if a.strip()]

            current_section = "Front Matter"
            for p_idx in range(len(doc)):
                page = doc[p_idx]
                pw, ph = float(page.rect.width), float(page.rect.height)
                spans: list[dict[str, Any]] = []
                d = page.get_text("dict")
                img_count = 0
                for blk in d.get("blocks", []):
                    if blk.get("type") == 1:
                        img_count += 1
                        continue
                    if blk.get("type") != 0:
                        continue
                    for line in blk.get("lines", []):
                        ldir = line.get("dir", (1.0, 0.0))
                        rot = abs(float(ldir[1])) > 0.25
                        for sp in line.get("spans", []):
                            t = sp.get("text", "")
                            if not t or not t.strip():
                                continue
                            bb = sp.get("bbox", [0, 0, 0, 0])
                            spans.append({
                                "x0": float(bb[0]), "y0": float(bb[1]),
                                "x1": float(bb[2]), "y1": float(bb[3]),
                                "fs": float(sp.get("size", 10.0)),
                                "rotated": rot,
                                "text": t,
                            })
                lines = _group_spans_to_lines(spans, pw)
                paras, printed_pg = _order_lines_into_paragraphs(lines, pw, ph)
                char_total = sum(len(p["text"]) for p in paras)
                if char_total < 40:
                    boundaries.append({
                        "type": "scanned_or_low_text_page",
                        "severity": "high" if img_count > 0 else "medium",
                        "pdf_page": p_idx + 1,
                        "detail": f"Page {p_idx + 1} yielded only {char_total} text characters (images={img_count}); possible scanned/non-text layer.",
                    })
                para_counter = 0
                for p in paras:
                    cleaned, pua_n, unmapped = clean_scientific_text(p["text"])
                    total_pua_recovered += pua_n
                    unmapped_pua_all.update(unmapped)
                    if not cleaned:
                        continue
                    if p["kind"] == "heading":
                        current_section = cleaned
                        continue
                    para_counter += 1
                    fig_tab_m = CAPTION_RE.match(cleaned)
                    passages_raw.append({
                        "text": cleaned,
                        "kind": p["kind"],
                        "locator": {
                            "source_file": pdf_path.name,
                            "locator_type": "pdf_page_paragraph",
                            "pdf_page": p_idx + 1,
                            "printed_page": printed_pg,
                            "section": current_section,
                            "paragraph_index": para_counter,
                            "figure_or_table": fig_tab_m.group(0) if fig_tab_m else None,
                            "bbox": [round(p["x0"], 1), round(p["y0"], 1), round(p["x1"], 1), round(p["y1"], 1)],
                        },
                    })
            doc.close()
        except Exception as exc:
            fitz_failed_non_lock = True
            passages_raw = []
            boundaries.append({
                "type": "fitz_fallback_to_pypdf",
                "severity": "medium",
                "detail": f"PyMuPDF failed on '{pdf_path.name}' ({type(exc).__name__}: {exc}); attempting pypdf fallback.",
            })

    if fitz_mod is None or fitz_failed_non_lock:
        try:
            import pypdf  # type: ignore
        except ImportError:
            boundaries.append({
                "type": "missing_pdf_dependency",
                "severity": "high",
                "detail": "Neither 'fitz' (PyMuPDF) nor 'pypdf' is installed in this Python runtime.",
            })
            return meta, [], boundaries, "unavailable"

        backend = "pypdf_positioned"
        try:
            reader = pypdf.PdfReader(str(pdf_path))
            if reader.is_encrypted:
                try:
                    res = reader.decrypt("")
                    if res == 0:
                        boundaries.append({
                            "type": "encrypted_pdf_locked",
                            "severity": "high",
                            "detail": f"PDF '{pdf_path.name}' is encrypted and requires a non-empty password.",
                        })
                        return meta, [], boundaries, backend
                except Exception as exc:
                    boundaries.append({
                        "type": "encrypted_pdf_missing_crypto_dep",
                        "severity": "high",
                        "detail": f"Encrypted PDF '{pdf_path.name}' could not be decrypted ({type(exc).__name__}: {exc}).",
                    })
                    return meta, [], boundaries, backend

            meta["page_count"] = len(reader.pages)
            rmeta = reader.metadata
            if rmeta:
                t_val = getattr(rmeta, "title", None)
                a_val = getattr(rmeta, "author", None)
                if t_val and len(str(t_val).strip()) > 4 and not str(t_val).lower().startswith("untitled"):
                    meta["title"] = str(t_val).strip()
                if a_val and len(str(a_val).strip()) > 1:
                    meta["authors"] = [a.strip() for a in re.split(r"[;,]| and ", str(a_val)) if a.strip()]

            current_section = "Front Matter"
            for p_idx, page in enumerate(reader.pages):
                mb = page.mediabox
                pw = float(mb.width)
                ph = float(mb.height)
                spans: list[dict[str, Any]] = []
                last_state: dict[str, Any] = {"x1": 0.0, "y_pdf": ph, "fs": 10.0, "rot": False}
                acc_len = 0

                def visitor(text: str, cm: list[float], tm: list[float], _fd: Any, fs: float) -> None:
                    nonlocal acc_len
                    if not text:
                        return
                    st = text.strip("\r\n")
                    if not st or not st.strip():
                        return
                    is_origin = (
                        abs(tm[4]) < 1e-6 and abs(tm[5]) < 1e-6
                        and abs(cm[4]) < 1e-6 and abs(cm[5]) < 1e-6
                        and abs(tm[0] - 1.0) < 1e-6 and abs(tm[1]) < 1e-6
                    )
                    if is_origin:
                        if ("\n" in st and len(st) > 80) or (acc_len > 150 and len(st) >= acc_len * 0.6):
                            return
                        x0 = float(last_state["x1"])
                        y_pdf = float(last_state["y_pdf"])
                        eff_fs = float(last_state["fs"])
                        rot = bool(last_state["rot"])
                    else:
                        mat = _mult_mat(tm, cm)
                        eff_fs = round(abs(fs * math.hypot(mat[2], mat[3])), 2)
                        if eff_fs < 1.5:
                            eff_fs = float(last_state["fs"])
                        x0 = float(mat[4])
                        y_pdf = float(mat[5])
                        rot = abs(mat[1]) > 0.25 or abs(mat[2]) > 0.25

                    chunk = st.replace("\n", " ")
                    w = _est_width(chunk, eff_fs)
                    y_top = ph - y_pdf
                    y0 = y_top - eff_fs * 0.85
                    y1 = max(y0 + 1.0, y_top + eff_fs * 0.2)
                    x1 = min(pw, x0 + w)
                    spans.append({
                        "x0": x0, "y0": y0, "x1": x1, "y1": y1,
                        "fs": eff_fs, "rotated": rot, "text": chunk,
                    })
                    acc_len += len(chunk)
                    last_state["x1"] = x1
                    last_state["y_pdf"] = y_pdf
                    last_state["fs"] = eff_fs
                    last_state["rot"] = rot

                try:
                    page.extract_text(visitor_text=visitor)
                except Exception as exc:
                    boundaries.append({
                        "type": "page_extract_error",
                        "severity": "medium",
                        "pdf_page": p_idx + 1,
                        "detail": f"Page {p_idx + 1} extraction error: {type(exc).__name__}: {exc}",
                    })
                    continue

                lines = _group_spans_to_lines(spans, pw)
                paras, printed_pg = _order_lines_into_paragraphs(lines, pw, ph)
                char_total = sum(len(p["text"]) for p in paras)
                if char_total < 40:
                    boundaries.append({
                        "type": "scanned_or_low_text_page",
                        "severity": "medium",
                        "pdf_page": p_idx + 1,
                        "detail": f"Page {p_idx + 1} has minimal extractable text ({char_total} chars); check for scanned page or full-page figure.",
                    })
                para_counter = 0
                for p in paras:
                    cleaned, pua_n, unmapped = clean_scientific_text(p["text"])
                    total_pua_recovered += pua_n
                    unmapped_pua_all.update(unmapped)
                    if not cleaned:
                        continue
                    if p["kind"] == "heading":
                        current_section = cleaned
                        continue
                    para_counter += 1
                    fig_tab_m = CAPTION_RE.match(cleaned)
                    passages_raw.append({
                        "text": cleaned,
                        "kind": p["kind"],
                        "locator": {
                            "source_file": pdf_path.name,
                            "locator_type": "pdf_page_paragraph",
                            "pdf_page": p_idx + 1,
                            "printed_page": printed_pg,
                            "section": current_section,
                            "paragraph_index": para_counter,
                            "figure_or_table": fig_tab_m.group(0) if fig_tab_m else None,
                            "bbox": [round(p["x0"], 1), round(p["y0"], 1), round(p["x1"], 1), round(p["y1"], 1)],
                        },
                    })
        except Exception as exc:
            boundaries.append({
                "type": "pdf_read_error",
                "severity": "high",
                "detail": f"Failed reading PDF '{pdf_path.name}': {type(exc).__name__}: {exc}",
            })
            return meta, passages_raw, boundaries, backend

    if unmapped_pua_all:
        boundaries.append({
            "type": "unmapped_pua_glyphs",
            "severity": "low",
            "detail": f"Encountered unmapped Private Use Area codepoints: {', '.join(sorted(unmapped_pua_all))}",
        })

    # Escalate if a substantial share of pages have no extractable text layer
    low_text_pages = [b.get("pdf_page") for b in boundaries if b.get("type") == "scanned_or_low_text_page" and b.get("pdf_page") is not None]
    page_cnt = int(meta.get("page_count") or 0)
    if page_cnt > 0 and not passages_raw:
        boundaries.append({
            "type": "scanned_pdf_no_text_layer",
            "severity": "high",
            "detail": f"PDF '{pdf_path.name}' ({page_cnt} pages) yielded 0 extractable text passages; OCR or manual inspection required.",
        })
    elif page_cnt > 0 and len(low_text_pages) > page_cnt * 0.5:
        boundaries.append({
            "type": "majority_scanned_pdf",
            "severity": "high",
            "detail": f"{len(low_text_pages)}/{page_cnt} pages ({low_text_pages}) had minimal extractable text.",
        })

    # Heuristic metadata enrichment from first 2 pages without inventing facts
    front_Sample = "\n".join(p["text"] for p in passages_raw[:15])
    if not meta.get("doi"):
        m_doi = DOI_RE.search(front_Sample)
        if m_doi:
            meta["doi"] = m_doi.group(1).rstrip(".,;)")
    if not meta.get("year"):
        m_yr = YEAR_RE.search(front_Sample)
        if m_yr:
            meta["year"] = int(m_yr.group(1))
    if not meta.get("title") and passages_raw:
        for cand in passages_raw[:5]:
            t = cand["text"]
            if 15 <= len(t) <= 240 and not t.lower().startswith(("abstract", "citation", "open access", "regular paper", "review")):
                meta["title"] = t
                break
    meta["pua_symbols_recovered"] = total_pua_recovered
    return meta, passages_raw, boundaries, backend


def _local_tag(tag: str) -> str:
    return tag.split("}", 1)[-1] if "}" in tag else tag


def _elem_text(elem: ET.Element) -> str:
    return re.sub(r"\s+", " ", "".join(elem.itertext())).strip()


def extract_from_jats_xml(xml_path: Path) -> tuple[dict[str, Any], list[dict[str, Any]], list[dict[str, Any]], str]:
    """Parse JATS / NLM XML preserving exact paragraph IDs and section hierarchy."""
    boundaries: list[dict[str, Any]] = []
    passages_raw: list[dict[str, Any]] = []
    meta: dict[str, Any] = {
        "title": None,
        "authors": [],
        "year": None,
        "doi": None,
        "venue_or_journal": None,
    }
    try:
        tree = ET.parse(str(xml_path))
        root = tree.getroot()
    except Exception as exc:
        boundaries.append({
            "type": "xml_parse_error",
            "severity": "high",
            "detail": f"Failed parsing XML '{xml_path.name}': {type(exc).__name__}: {exc}",
        })
        return meta, [], boundaries, "xml_etree"

    for el in root.iter():
        lt = _local_tag(el.tag)
        if lt == "article-id" and el.attrib.get("pub-id-type") == "doi" and not meta["doi"]:
            meta["doi"] = _elem_text(el)
        elif lt == "article-title" and not meta["title"]:
            meta["title"] = _elem_text(el)
        elif lt == "journal-title" and not meta["venue_or_journal"]:
            meta["venue_or_journal"] = _elem_text(el)
        elif lt == "contrib" and el.attrib.get("contrib-type", "author") == "author":
            surname = ""
            given = ""
            for sub in el.iter():
                slt = _local_tag(sub.tag)
                if slt == "surname":
                    surname = _elem_text(sub)
                elif slt == "given-names":
                    given = _elem_text(sub)
            full_name = f"{given} {surname}".strip()
            if full_name and full_name not in meta["authors"]:
                meta["authors"].append(full_name)
        elif lt == "pub-date" and not meta["year"]:
            for sub in el.iter():
                if _local_tag(sub.tag) == "year":
                    y_txt = _elem_text(sub)
                    if y_txt.isdigit():
                        meta["year"] = int(y_txt)
                        break

    p_seq = 0

    def walk_container(node: ET.Element, section_title: str, path_prefix: str) -> None:
        nonlocal p_seq
        local_p = 0
        local_sec = 0
        for child in list(node):
            ct = _local_tag(child.tag)
            if ct in ("sec", "abstract"):
                local_sec += 1
                sec_name = "Abstract" if ct == "abstract" else section_title
                for sub in list(child):
                    if _local_tag(sub.tag) == "title":
                        t_str = _elem_text(sub)
                        if t_str:
                            sec_name = t_str
                        break
                sec_id = child.attrib.get("id") or f"{path_prefix}/sec-{local_sec}"
                walk_container(child, sec_name, sec_id)
            elif ct == "p":
                local_p += 1
                p_seq += 1
                pid = (
                    child.attrib.get("id")
                    or child.attrib.get("{http://www.w3.org/XML/1998/namespace}id")
                    or f"{path_prefix}/p-{local_p}"
                )
                cleaned, _, _ = clean_scientific_text(_elem_text(child))
                if cleaned:
                    passages_raw.append({
                        "text": cleaned,
                        "kind": "paragraph",
                        "locator": {
                            "source_file": xml_path.name,
                            "locator_type": "jats_xml_paragraph",
                            "pdf_page": None,
                            "paragraph_id": pid,
                            "section": section_title,
                            "paragraph_index": p_seq,
                            "figure_or_table": None,
                        },
                    })
            elif ct in ("fig", "table-wrap"):
                obj_id = child.attrib.get("id") or f"{path_prefix}/{ct}-{local_p + 1}"
                label_txt = ""
                cap_txt = ""
                for sub in list(child):
                    st = _local_tag(sub.tag)
                    if st == "label":
                        label_txt = _elem_text(sub)
                    elif st == "caption":
                        cap_txt = _elem_text(sub)
                combined = f"{label_txt}: {cap_txt}".strip(": ").strip()
                cleaned, _, _ = clean_scientific_text(combined)
                if cleaned:
                    p_seq += 1
                    passages_raw.append({
                        "text": cleaned,
                        "kind": "caption",
                        "locator": {
                            "source_file": xml_path.name,
                            "locator_type": "jats_xml_paragraph",
                            "pdf_page": None,
                            "paragraph_id": obj_id,
                            "section": section_title,
                            "paragraph_index": p_seq,
                            "figure_or_table": label_txt or obj_id,
                        },
                    })

    for top in list(root):
        tt = _local_tag(top.tag)
        if tt == "front":
            for fm in top.iter():
                if _local_tag(fm.tag) == "abstract":
                    walk_container(fm, "Abstract", "front/abstract")
        elif tt == "body":
            walk_container(top, "Body", "body")

    return meta, passages_raw, boundaries, "xml_etree"


def extract_from_markdown_or_text(txt_path: Path) -> tuple[dict[str, Any], list[dict[str, Any]], list[dict[str, Any]], str]:
    """Parse Markdown or plain text with optional YAML frontmatter and exact line-range locators."""
    boundaries: list[dict[str, Any]] = []
    passages_raw: list[dict[str, Any]] = []
    meta: dict[str, Any] = {
        "title": None,
        "authors": [],
        "year": None,
        "doi": None,
        "venue_or_journal": None,
        "version": None,
        "source_id": None,
    }
    raw_content = txt_path.read_text(encoding="utf-8-sig")
    if is_task_instruction_markdown(raw_content, txt_path.name):
        boundaries.append({
            "type": "input_contamination_error",
            "severity": "high",
            "detail": f"Input '{txt_path.name}' appears to be Harbor task instructions/spec rather than a scientific paper.",
        })
        return {
            "title": None, "authors": [], "year": None, "doi": None,
            "venue_or_journal": None, "version": None, "source_id": None,
        }, [], boundaries, "contamination_rejected"
    lines = raw_content.splitlines()
    idx = 0

    # Parse simple YAML frontmatter if present
    if lines and lines[0].strip() == "---":
        end_fm = None
        for i in range(1, min(len(lines), 45)):
            if lines[i].strip() == "---":
                end_fm = i
                break
        if end_fm is not None:
            for fm_line in lines[1:end_fm]:
                if ":" not in fm_line:
                    continue
                k, v = fm_line.split(":", 1)
                key = k.strip().lower()
                val = v.strip().strip("\"'")
                if key == "title" and val:
                    meta["title"] = val
                elif key == "doi" and val and val.lower() != "null":
                    meta["doi"] = val
                elif key in ("year", "date") and YEAR_RE.search(val):
                    meta["year"] = int(YEAR_RE.search(val).group(1))  # type: ignore
                elif key == "authors" and val:
                    val_clean = val.strip("[]")
                    meta["authors"] = [a.strip().strip("\"'") for a in val_clean.split(",") if a.strip()]
                elif key in ("journal", "venue", "venue_or_journal") and val:
                    meta["venue_or_journal"] = val
                elif key == "version" and val:
                    meta["version"] = val
                elif key == "source_id" and val:
                    meta["source_id"] = val
            idx = end_fm + 1

    current_section = "Document Root"
    buf: list[str] = []
    buf_start_line = idx + 1
    p_seq = 0

    def flush_buf(end_line: int) -> None:
        nonlocal buf, p_seq
        if not buf:
            return
        joined = " ".join(s.strip() for s in buf if s.strip())
        cleaned, _, _ = clean_scientific_text(joined)
        buf = []
        if not cleaned:
            return
        p_seq += 1
        fig_tab_m = CAPTION_RE.match(cleaned)
        passages_raw.append({
            "text": cleaned,
            "kind": "caption" if fig_tab_m else "paragraph",
            "locator": {
                "source_file": txt_path.name,
                "locator_type": "text_section_lines",
                "pdf_page": None,
                "section": current_section,
                "paragraph_index": p_seq,
                "line_range": f"L{buf_start_line}-L{end_line}",
                "line_start": buf_start_line,
                "line_end": end_line,
                "figure_or_table": fig_tab_m.group(0) if fig_tab_m else None,
            },
        })

    for line_no in range(idx + 1, len(lines) + 1):
        raw_ln = lines[line_no - 1]
        stripped = raw_ln.strip()
        if not stripped:
            flush_buf(line_no - 1)
            buf_start_line = line_no + 1
            continue
        m_hdr = re.match(r"^(#{1,6})\s+(.+)$", stripped)
        if m_hdr:
            flush_buf(line_no - 1)
            hdr_level = len(m_hdr.group(1))
            hdr_text = m_hdr.group(2).strip()
            if hdr_level == 1 and not meta["title"]:
                meta["title"] = hdr_text
            current_section = hdr_text
            buf_start_line = line_no + 1
            continue
        if not buf:
            buf_start_line = line_no
        buf.append(stripped)
    flush_buf(len(lines))

    sample_text = "\n".join(p["text"] for p in passages_raw[:8])
    if not meta.get("doi"):
        m_doi = DOI_RE.search(sample_text)
        if m_doi:
            meta["doi"] = m_doi.group(1).rstrip(".,;)")
    if not meta.get("year"):
        m_yr = YEAR_RE.search(sample_text)
        if m_yr:
            meta["year"] = int(m_yr.group(1))
    return meta, passages_raw, boundaries, "text_line_indexer"


def extract_from_json(json_path: Path) -> tuple[dict[str, Any], list[dict[str, Any]], list[dict[str, Any]], str]:
    """Parse structured paper JSON without fabricating absent page numbers."""
    boundaries: list[dict[str, Any]] = []
    passages_raw: list[dict[str, Any]] = []
    data = json.loads(json_path.read_text(encoding="utf-8-sig"))
    if is_case_wrapper_json(data):
        boundaries.append({
            "type": "input_contamination_error",
            "severity": "high",
            "detail": f"Input '{json_path.name}' is a Harbor case wrapper JSON rather than a scientific paper.",
        })
        return {
            "title": None, "authors": [], "year": None, "doi": None,
            "venue_or_journal": None, "version": None, "source_id": None,
        }, [], boundaries, "contamination_rejected"
    if not isinstance(data, dict):
        boundaries.append({
            "type": "invalid_json_paper_root",
            "severity": "high",
            "detail": f"Expected JSON object at root of '{json_path.name}', got {type(data).__name__}.",
        })
        return {
            "title": None, "authors": [], "year": None, "doi": None,
            "venue_or_journal": None, "version": None, "source_id": None,
        }, [], boundaries, "json_structured_reader"

    raw_meta = data.get("metadata") or data.get("source_document") or {}
    meta: dict[str, Any] = {
        "title": raw_meta.get("title") or data.get("title"),
        "authors": raw_meta.get("authors") or data.get("authors") or [],
        "year": raw_meta.get("year") or data.get("year"),
        "doi": raw_meta.get("doi") or data.get("doi"),
        "venue_or_journal": raw_meta.get("venue_or_journal") or raw_meta.get("journal"),
        "version": raw_meta.get("version") or data.get("version"),
        "source_id": raw_meta.get("source_id") or data.get("source_id"),
    }
    if isinstance(data.get("paragraphs"), list):
        items_key = "paragraphs"
        items = data["paragraphs"]
    elif isinstance(data.get("passages"), list):
        items_key = "passages"
        items = data["passages"]
    else:
        items_key = "paragraphs"
        items = []
        if isinstance(data.get("abstract"), str) and data["abstract"].strip():
            cleaned_abs, _, _ = clean_scientific_text(data["abstract"])
            if cleaned_abs:
                passages_raw.append({
                    "text": cleaned_abs,
                    "kind": "paragraph",
                    "locator": {
                        "source_file": data.get("source_file") or json_path.name,
                        "locator_type": "json_field_path",
                        "pdf_page": None,
                        "json_path": "$.abstract",
                        "section": "Abstract",
                        "paragraph_index": 1,
                        "figure_or_table": None,
                    },
                })
        for s_idx, sec in enumerate(data.get("sections") or []):
            if not isinstance(sec, dict):
                continue
            sec_title = sec.get("title") or sec.get("heading") or f"Section {s_idx + 1}"
            sec_paras = sec.get("paragraphs") or ([sec["text"]] if sec.get("text") else [])
            for p_i, sp in enumerate(sec_paras):
                p_txt = sp if isinstance(sp, str) else (sp.get("text") or sp.get("content") or "" if isinstance(sp, dict) else "")
                cleaned_p, _, _ = clean_scientific_text(str(p_txt))
                if cleaned_p:
                    passages_raw.append({
                        "text": cleaned_p,
                        "kind": "paragraph",
                        "locator": {
                            "source_file": data.get("source_file") or json_path.name,
                            "locator_type": "json_field_path",
                            "pdf_page": None,
                            "json_path": f"$.sections[{s_idx}].paragraphs[{p_i}]",
                            "section": sec_title,
                            "paragraph_index": len(passages_raw) + 1,
                            "figure_or_table": None,
                        },
                    })

    for idx, item in enumerate(items, start=1):
        if isinstance(item, str):
            cleaned, _, _ = clean_scientific_text(item)
            if cleaned:
                passages_raw.append({
                    "text": cleaned,
                    "kind": "paragraph",
                    "locator": {
                        "source_file": json_path.name,
                        "locator_type": "json_field_path",
                        "pdf_page": None,
                        "json_path": f"$.{items_key}[{idx - 1}]",
                        "section": "Body",
                        "paragraph_index": idx,
                        "figure_or_table": None,
                    },
                })
        elif isinstance(item, dict):
            txt = item.get("text") or item.get("content") or ""
            cleaned, _, _ = clean_scientific_text(str(txt))
            if not cleaned:
                continue
            pdf_pg = item.get("pdf_page") if item.get("pdf_page") is not None else item.get("page")
            loc_type = "pdf_page_paragraph" if pdf_pg is not None else "json_field_path"
            passages_raw.append({
                "text": cleaned,
                "kind": item.get("kind", "paragraph"),
                "locator": {
                    "source_file": data.get("source_file") or json_path.name,
                    "locator_type": loc_type,
                    "pdf_page": int(pdf_pg) if isinstance(pdf_pg, int) or (isinstance(pdf_pg, str) and pdf_pg.isdigit()) else None,
                    "printed_page": item.get("printed_page"),
                    "json_path": f"$.{items_key}[{idx - 1}]",
                    "section": item.get("section") or item.get("heading") or "Body",
                    "paragraph_index": idx,
                    "figure_or_table": item.get("figure_or_table"),
                },
            })

    # Also index extracted tables if present in parsed_document.json format
    for t_idx, tbl in enumerate(data.get("tables", []), start=1):
        if not isinstance(tbl, dict):
            continue
        cap = tbl.get("caption") or f"Table {t_idx}"
        rows = tbl.get("rows") or []
        row_strs = [" | ".join(str(c) for c in r) for r in rows if isinstance(r, list)]
        combined = (cap + " :: " + " ; ".join(row_strs)).strip(" :")
        cleaned, _, _ = clean_scientific_text(combined)
        if cleaned:
            pdf_pg = tbl.get("pdf_page")
            passages_raw.append({
                "text": cleaned,
                "kind": "table",
                "locator": {
                    "source_file": data.get("source_file") or json_path.name,
                    "locator_type": "pdf_page_paragraph" if pdf_pg is not None else "json_field_path",
                    "pdf_page": pdf_pg,
                    "json_path": f"$.tables[{t_idx - 1}]",
                    "section": tbl.get("section") or "Tables",
                    "paragraph_index": len(passages_raw) + 1,
                    "figure_or_table": tbl.get("table_id") or cap[:30],
                },
            })

    for b in data.get("boundaries_and_uncertainty", []):
        if isinstance(b, dict):
            boundaries.append(b)
    return meta, passages_raw, boundaries, "json_structured_reader"


def detect_format(path: Path, explicit_fmt: str | None) -> str:
    if explicit_fmt and explicit_fmt != "auto":
        return explicit_fmt
    suf = path.suffix.lower()
    if suf == ".pdf":
        return "pdf"
    if suf in (".xml", ".nxml", ".jats"):
        return "jats_xml"
    if suf == ".json":
        return "json"
    if suf in (".md", ".markdown"):
        return "markdown"
    return "text"


def render_markdown_index(doc: dict[str, Any]) -> str:
    """Create a concise human/Agent-readable passage index Markdown view."""
    sd = doc["source_document"]
    lines = [
        f"# Source Passages Index: {sd.get('title') or sd.get('source_file')}",
        "",
        f"- **Source File**: `{sd.get('source_file')}` (`{sd.get('source_format')}`, backend=`{doc.get('extraction_backend')}`)",
        f"- **Source ID / DOI**: `{sd.get('source_id')}` | DOI: `{sd.get('doi')}`",
        f"- **Authors**: {', '.join(sd.get('authors') or []) or 'Unreported'}",
        f"- **Year / Version**: `{sd.get('year')}` / `{sd.get('version')}`",
        f"- **Passages**: `{doc['summary_stats']['total_passages']}` | **Sentences**: `{doc['summary_stats']['total_sentences']}` | **High-Value Claim Sentences**: `{doc['summary_stats']['high_value_claim_sentences']}`",
        "",
    ]
    if doc.get("document_boundaries"):
        lines.append("## Document Boundaries & Warnings")
        for b in doc["document_boundaries"]:
            lines.append(f"- **[{b.get('severity', 'info').upper()}] {b.get('type')}**: {b.get('detail')}")
        lines.append("")

    lines.append("## Addressable Passages")
    for pas in doc["passages"]:
        loc = pas["locator"]
        loc_badge = (
            f"pdf_page={loc['pdf_page']}"
            if loc.get("pdf_page") is not None
            else (loc.get("paragraph_id") or loc.get("line_range") or loc.get("json_path") or "loc")
        )
        sig_str = ", ".join(pas["claim_signals"]["signals"]) or "none"
        lines.append(
            f"### `{pas['passage_id']}` [{loc_badge} | {loc.get('section', 'Section')}] "
            f"(signals: `{sig_str}`, split_hint={pas['claim_signals']['recommended_atomic_split_count']})"
        )
        for sent in pas["sentences"]:
            s_sigs = ",".join(sent["signals"])
            tag = f" `[{s_sigs}]`" if s_sigs else ""
            lines.append(f"- **`{sent['sentence_id']}`**{tag}: {sent['text']}")
        lines.append("")
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Index scientific paper (PDF/JATS XML/JSON/MD/TXT) into addressable passages and sentences."
    )
    parser.add_argument("--input", required=True, help="Path to source paper file.")
    parser.add_argument(
        "--format",
        choices=["auto", "pdf", "jats_xml", "json", "markdown", "text"],
        default="auto",
        help="Input file format (default: auto-detect by extension).",
    )
    parser.add_argument("--case-json", default=None, help="Optional path to Harbor /input/case.json (never overwrites source paper metadata).")
    parser.add_argument("--meta-json", default=None, help="Optional JSON file providing paper metadata (case wrappers are never allowed to overwrite source paper metadata).")
    parser.add_argument("--source-id", default=None, help="Explicit source identifier (e.g., doi:... or case-doc-1).")
    parser.add_argument("--doi", default=None, help="Explicit DOI if known.")
    parser.add_argument("--title", default=None, help="Explicit paper title override.")
    parser.add_argument("--authors", default=None, help="Comma-separated author list override.")
    parser.add_argument("--year", type=int, default=None, help="Publication year override.")
    parser.add_argument("--venue", default=None, help="Journal or venue override.")
    parser.add_argument("--version", default=None, help="Document version label (e.g. published-v1, preprint-v2).")
    parser.add_argument("--out", required=True, help="Output path for source_passages.json.")
    parser.add_argument("--out-md", default=None, help="Optional output path for readable source_passages.md.")
    args = parser.parse_args()

    in_path = Path(args.input)
    if not in_path.exists():
        err_doc: dict[str, Any] = {
            "schema_version": SCHEMA_VERSION,
            "extraction_backend": "missing_input",
            "source_document": {
                "source_id": f"file:{in_path.name}",
                "doi": None,
                "title": None,
                "authors": [],
                "year": None,
                "venue_or_journal": None,
                "version": "source-v1",
                "source_file": in_path.name,
                "source_format": "unknown",
                "page_count": None,
            },
            "summary_stats": {
                "total_passages": 0,
                "total_sentences": 0,
                "high_value_claim_sentences": 0,
                "compound_multi_claim_sentences": 0,
                "boundary_warnings": 1,
            },
            "document_boundaries": [
                {
                    "type": "missing_input_file",
                    "severity": "high",
                    "detail": f"Input file not found: {in_path.as_posix()}",
                }
            ],
            "passages": [],
        }
        out_p = Path(args.out)
        out_p.parent.mkdir(parents=True, exist_ok=True)
        out_p.write_text(json.dumps(err_doc, ensure_ascii=False, indent=2), encoding="utf-8")
        print(json.dumps({"status": "missing_input", "error": f"Input file not found: {in_path.as_posix()}"}, ensure_ascii=False), file=sys.stderr)
        return 2

    fmt = detect_format(in_path, args.format)
    if fmt == "pdf":
        meta, raw_passages, boundaries, backend = extract_from_pdf(in_path)
    elif fmt == "jats_xml":
        meta, raw_passages, boundaries, backend = extract_from_jats_xml(in_path)
    elif fmt == "json":
        meta, raw_passages, boundaries, backend = extract_from_json(in_path)
    else:
        meta, raw_passages, boundaries, backend = extract_from_markdown_or_text(in_path)

    case_id: str | None = None
    case_ref_meta: dict[str, Any] | None = None

    def _inspect_case_wrapper(ext_meta: dict[str, Any]) -> None:
        nonlocal case_id, case_ref_meta
        case_id = ext_meta.get("case_id") or ext_meta.get("id") or case_id
        case_ref = {
            k: ext_meta.get(k)
            for k in ("case_id", "title", "doi", "authors", "year", "venue_or_journal", "source_id")
            if ext_meta.get(k) not in (None, "", [])
        }
        if case_ref:
            case_ref_meta = case_ref
        # Never overwrite paper-extracted provenance with case wrapper labels; flag explicit conflicts
        src_doi = (meta.get("doi") or "").strip().lower()
        case_doi = str(ext_meta.get("doi") or "").strip().lower()
        if src_doi and case_doi and src_doi != case_doi:
            boundaries.append({
                "type": "case_vs_source_metadata_conflict",
                "severity": "medium",
                "field": "doi",
                "detail": f"Case metadata DOI '{ext_meta.get('doi')}' disagrees with source paper DOI '{meta.get('doi')}'; preserving source paper DOI.",
            })
        src_title = (meta.get("title") or "").strip().lower()
        case_title = str(ext_meta.get("title") or "").strip().lower()
        if src_title and case_title and src_title != case_title:
            boundaries.append({
                "type": "case_vs_source_metadata_conflict",
                "severity": "info",
                "field": "title",
                "detail": f"Case metadata title '{ext_meta.get('title')}' differs from source paper title '{meta.get('title')}'; preserving source paper title.",
            })

    if args.case_json and Path(args.case_json).exists():
        try:
            ext_case = json.loads(Path(args.case_json).read_text(encoding="utf-8-sig"))
            if isinstance(ext_case, dict):
                _inspect_case_wrapper(ext_case)
        except Exception as exc:
            boundaries.append({
                "type": "case_json_parse_error",
                "severity": "medium",
                "detail": f"Failed parsing --case-json '{args.case_json}': {type(exc).__name__}: {exc}",
            })

    # Apply non-case metadata JSON only for fields NOT already extracted from the paper
    if args.meta_json and Path(args.meta_json).exists():
        try:
            ext_meta = json.loads(Path(args.meta_json).read_text(encoding="utf-8-sig"))
            if isinstance(ext_meta, dict):
                if is_case_wrapper_json(ext_meta):
                    _inspect_case_wrapper(ext_meta)
                else:
                    for k in ("title", "authors", "year", "doi", "venue_or_journal", "version", "source_id"):
                        if not meta.get(k) and ext_meta.get(k) not in (None, "", []):
                            meta[k] = ext_meta[k]
        except Exception as exc:
            boundaries.append({
                "type": "meta_json_parse_error",
                "severity": "medium",
                "detail": f"Failed parsing --meta-json '{args.meta_json}': {type(exc).__name__}: {exc}",
            })

    # Apply CLI overrides
    if args.title:
        meta["title"] = args.title
    if args.doi:
        meta["doi"] = args.doi
    if args.authors:
        meta["authors"] = [a.strip() for a in args.authors.split(",") if a.strip()]
    if args.year is not None:
        meta["year"] = args.year
    if args.venue:
        meta["venue_or_journal"] = args.venue
    if args.version:
        meta["version"] = args.version

    doi_val = meta.get("doi")
    source_id = (
        args.source_id
        or meta.get("source_id")
        or (f"doi:{doi_val}" if doi_val else f"file:{in_path.name}")
    )
    version_val = meta.get("version") or "source-v1"

    passages: list[dict[str, Any]] = []
    total_sentences = 0
    high_value_sentences = 0
    compound_sentences = 0

    for idx, rp in enumerate(raw_passages, start=1):
        pid = f"PAS-{idx:04d}"
        sents_raw = split_sentences(rp["text"])
        sent_objs: list[dict[str, Any]] = []
        for s_idx, s_txt in enumerate(sents_raw, start=1):
            sig = analyze_claim_signals(s_txt)
            total_sentences += 1
            if sig["is_high_value_claim_candidate"]:
                high_value_sentences += 1
            if "coordination_compound" in sig["signals"]:
                compound_sentences += 1
            sent_objs.append({
                "sentence_id": f"{pid}.S{s_idx}",
                "text": s_txt,
                "signals": sig["signals"],
                "is_high_value_claim_candidate": sig["is_high_value_claim_candidate"],
                "recommended_atomic_split_count": sig["recommended_atomic_split_count"],
            })
        pas_sig = analyze_claim_signals(rp["text"])
        passages.append({
            "passage_id": pid,
            "kind": rp.get("kind", "paragraph"),
            "text": rp["text"],
            "char_length": len(rp["text"]),
            "locator": rp["locator"],
            "claim_signals": pas_sig,
            "sentences": sent_objs,
        })

    if not passages and not boundaries:
        boundaries.append({
            "type": "empty_source_passages",
            "severity": "high",
            "detail": f"No extractable text passages were found in '{in_path.name}'.",
        })

    output_doc: dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "case_id": case_id,
        "extraction_backend": backend,
        "source_document": {
            "source_id": source_id,
            "doi": doi_val,
            "title": meta.get("title"),
            "authors": meta.get("authors") or [],
            "year": meta.get("year"),
            "venue_or_journal": meta.get("venue_or_journal"),
            "version": version_val,
            "source_file": in_path.name,
            "source_format": fmt,
            "page_count": meta.get("page_count"),
        },
        "case_reference_metadata": case_ref_meta,
        "summary_stats": {
            "total_passages": len(passages),
            "total_sentences": total_sentences,
            "high_value_claim_sentences": high_value_sentences,
            "compound_multi_claim_sentences": compound_sentences,
            "boundary_warnings": len(boundaries),
        },
        "document_boundaries": boundaries,
        "passages": passages,
    }

    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(output_doc, ensure_ascii=False, indent=2), encoding="utf-8")

    if args.out_md:
        md_path = Path(args.out_md)
        md_path.parent.mkdir(parents=True, exist_ok=True)
        md_path.write_text(render_markdown_index(output_doc), encoding="utf-8")

    print(
        json.dumps(
            {
                "status": "ok" if passages else "empty_or_blocked",
                "out": out_path.as_posix(),
                "source_format": fmt,
                "backend": backend,
                "total_passages": len(passages),
                "total_sentences": total_sentences,
                "high_value_claim_sentences": high_value_sentences,
                "boundary_warnings": len(boundaries),
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    if backend == "contamination_rejected":
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
