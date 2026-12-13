#!/usr/bin/env python3
"""Layout-aware, provenance-preserving Research PDF Parser.

Supports:
- Dual text extraction backend: PyMuPDF (`fitz`) preferred, pure-Python `pypdf`
  (`cm @ tm` `visitor_text`) fallback with zero mandatory third-party deps beyond `pypdf`.
- Encrypted PDF detection & empty-password auto-unlock (when cryptography/fitz available).
- Cover-page & printed-page-number offset mapping.
- Repeating running header/footer & rotated watermark detection and isolation.
- Multi-column gutter detection & reading-order reconstruction (XY-cut bands).
- Structural extraction: metadata, section hierarchy, paragraphs, text tables
  (including single-line key-value tables), non-text/vector-outlined/image table
  detection, equations, figures, and references.
- PUA Symbol glyph recovery, ligature normalization, de-hyphenation, and honest
  boundary/uncertainty logging (never fabricating unreadable text or table cells).
"""

from __future__ import annotations

import argparse
import json
import math
import re
import statistics
import subprocess
import sys
import tempfile
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from contract_guard import (  # noqa: E402
    assert_safe_io_paths,
    compute_file_sha256,
    dump_strict_json,
    dump_text_atomic,
)
from text_clean import (  # noqa: E402
    clean_scientific_text,
    has_kerning_corruption,
    join_wrapped_lines,
)

SECTION_HEADING_RE = re.compile(
    r"^(?:"
    r"(?:[IVXLCDM]+\.\s+[A-Z])|"
    r"(?:[A-Z]\.\s+[A-Z])|"
    r"(?:\d+(?:\.\d+){0,3}\.?\s+[A-Z\u4e00-\u9fff])|"
    r"(?:Abstract|ABSTRACT|Introduction|INTRODUCTION|Background|BACKGROUND|"
    r"Materials and Methods|MATERIALS AND METHODS|Methods|METHODS|"
    r"Experimental(?:\s+Setup|\s+Results)?|Results(?:\s+and\s+Discussion)?|"
    r"RESULTS(?:\s+AND\s+DISCUSSION)?|Discussion|DISCUSSION|"
    r"Conclusion(?:s)?|CONCLUSION(?:S)?|Acknowledgments?|ACKNOWLEDGMENTS?|"
    r"References(?:\s+and\s+Notes)?|REFERENCES(?:\s+AND\s+NOTES)?|"
    r"Appendix|APPENDIX|摘\s*要|引\s*言|结\s*论|参考文献)\b"
    r")"
)
POST_REF_HEADING_RE = re.compile(
    r"^(?:Appendix|APPENDIX|Acknowledgments?|ACKNOWLEDGMENTS?|Author\s+Biograph|Biograph|Supplementary)\b",
    re.IGNORECASE,
)
CAPTION_RE = re.compile(
    r"^(?:"
    r"(Fig(?:ure)?\.?\s*[SA]?\d+[A-Za-z]?)|"
    r"(TABLE\s+(?:[IVXLCDM]+|[SA]?\d+[A-Za-z]?)(?:\.\d+)?|Table\s+(?:[IVXLCDM]+|[SA]?\d+[A-Za-z]?)(?:\.\d+)?)|"
    r"(图\s*[SA]?\d+|表\s*[SA]?\d+)"
    r")\b"
)
EQ_NUM_RE = re.compile(r"(?:\s|^)\((\d{1,3}[a-z]?)\)\s*$")
REF_START_RE = re.compile(r"^(?:\[(\d{1,4})\]|(\d{1,4})\s*\.)\s+\S")
COVER_KEYWORDS = (
    "citation (version of record)",
    "open access books",
    "terms of service",
    "use of this article",
    "use of this article is subject",
)
WATERMARK_KEYWORDS = (
    "downloaded from https://",
    "downloaded from http://",
    "authorized licensed use limited to",
)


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
    """Parse `/ImX Do` placements from page content stream so shared XObjects are not overcounted."""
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
            w = abs(a)
            h = abs(d)
            if w < 12 or h < 12:
                continue
            y0_top = page_height - (f + (h if d > 0 else 0.0))
            y1_top = y0_top + h
            boxes.append([round(e, 1), round(y0_top, 1), round(e + w, 1), round(y1_top, 1)])
        except Exception:
            continue
    return boxes


def _extract_page_spans_pypdf(
    page: Any, page_width: float, page_height: float
) -> tuple[list[Span], list[list[float]], str | None]:
    """Extract positioned spans using pypdf visitor_text with CTM*TM and continuation recovery."""
    spans: list[Span] = []
    last_pos: dict[str, Any] = {"x0": 0.0, "x1": 0.0, "y_pdf": page_height, "fs": 10.0, "rot": False}
    accumulated_len = 0
    pending_origin_idx: int | None = None

    def visitor(text: str, cm: list[float], tm: list[float], font_dict: Any, font_size: float) -> None:
        nonlocal accumulated_len, pending_origin_idx

        is_origin_call = (
            abs(tm[4]) < 1e-6
            and abs(tm[5]) < 1e-6
            and abs(cm[4]) < 1e-6
            and abs(cm[5]) < 1e-6
            and abs(tm[0] - 1.0) < 1e-6
            and abs(tm[1]) < 1e-6
        )

        # pypdf 6.x often emits synthetic gap text at tm=(0,0) immediately followed by
        # an empty-string callback carrying the true target (cm, tm) coordinates.
        if not text:
            if not is_origin_call and pending_origin_idx is not None:
                mat = _mult_mat(tm, cm)
                nx0 = float(mat[4])
                ny_pdf = float(mat[5])
                if abs(nx0) > 1e-6 or abs(ny_pdf) > 1e-6:
                    sp = spans[pending_origin_idx]
                    eff_fs = round(abs(font_size * math.hypot(mat[2], mat[3])), 2)
                    if eff_fs < 1.5:
                        eff_fs = sp.font_size
                    is_rot = abs(mat[1]) > 0.25 or abs(mat[2]) > 0.25
                    trimmed = sp.text.lstrip() or sp.text
                    est_w = _est_text_width(trimmed, eff_fs)
                    y_top_base = page_height - ny_pdf
                    sp.text = trimmed
                    sp.x0 = nx0
                    sp.y0 = y_top_base - eff_fs * 0.85
                    sp.y1 = max(sp.y0 + 1.0, y_top_base + eff_fs * 0.2)
                    sp.x1 = min(page_width, nx0 + est_w)
                    sp.font_size = eff_fs
                    sp.is_rotated = is_rot
                    last_pos["x0"] = nx0
                    last_pos["x1"] = sp.x1
                    last_pos["y_pdf"] = ny_pdf
                    last_pos["fs"] = eff_fs
                    last_pos["rot"] = is_rot
                pending_origin_idx = None
            return

        stripped = text.strip("\r\n")
        if not stripped:
            pending_origin_idx = None
            return

        font_name = ""
        if font_dict:
            try:
                font_name = str(font_dict.get("/BaseFont", ""))
            except Exception:
                font_name = ""

        if is_origin_call:
            if ("\n" in stripped and len(stripped) > 80) or (
                accumulated_len > 150 and len(stripped) >= accumulated_len * 0.6
            ):
                pending_origin_idx = None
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
            pending_origin_idx = None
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
                x0=x0,
                y0=y0,
                x1=x1,
                y1=y1,
                font_size=eff_fs,
                font_name=font_name,
                is_bold=is_bold,
                is_italic=is_italic,
                is_rotated=is_rotated,
                text=clean_chunk,
            )
        )
        pending_origin_idx = len(spans) - 1 if is_origin_call else None
        accumulated_len += len(clean_chunk)
        last_pos["x0"] = x0
        last_pos["x1"] = x1
        last_pos["y_pdf"] = y_pdf
        last_pos["fs"] = eff_fs
        last_pos["rot"] = is_rotated

    try:
        page.extract_text(visitor_text=visitor)
    except Exception as exc:
        return [], [], f"{type(exc).__name__}: {exc}"

    # Repair pypdf 6.x upward tm[5] coordinate-reset collisions within the same column:
    # In some PDFs (e.g., InTech / Word exports), pypdf visitor_text jumps tm[5] upward mid-column
    # so a subsequent paragraph collides onto the exact y-lines of an earlier paragraph in the same column.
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
                # Same column jumped sharply upward onto an already-occupied line y-band
                line_occupied = sum(1 for oy in col_y_counts[col] if abs(raw_y - oy) <= max(4.0, sp.font_size * 0.45)) >= 2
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
    """Extract exact span bboxes and image rects via PyMuPDF (fitz)."""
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
                            x0=float(bbox[0]),
                            y0=float(bbox[1]),
                            x1=float(bbox[2]),
                            y1=float(bbox[3]),
                            font_size=round(float(sp.get("size", 10.0)), 2),
                            font_name=font_name,
                            is_bold=is_bold,
                            is_italic=is_italic,
                            is_rotated=is_rotated,
                            text=txt,
                        )
                    )
        for im in page.get_image_info(xrefs=True):
            bbox = im.get("bbox")
            if bbox and (bbox[2] - bbox[0]) >= 12 and (bbox[3] - bbox[1]) >= 12:
                rb = [round(float(v), 1) for v in bbox]
                if rb not in img_boxes:
                    img_boxes.append(rb)
    except Exception as exc:
        return [], [], f"{type(exc).__name__}: {exc}"
    return spans, img_boxes, None


def _estimate_page_gutter(spans: list[Span], page_width: float) -> float | None:
    """Estimate two-column split gutter x from span start positions before line merging."""
    left_starts = [s.x0 for s in spans if not s.is_rotated and s.x0 < page_width * 0.25 and len(s.text.strip()) >= 4]
    right_starts = [s.x0 for s in spans if not s.is_rotated and page_width * 0.46 <= s.x0 <= page_width * 0.62 and len(s.text.strip()) >= 4]
    if len(left_starts) >= 8 and len(right_starts) >= 8:
        # Mode/median of right column starts gives a sharp left edge of column 2
        right_edge = min(statistics.median(right_starts), sorted(right_starts)[max(0, len(right_starts) // 6)])
        return right_edge - 8.0
    return None


def _merge_spans_to_line_segments(
    spans: list[Span], page_width: float
) -> list[LineSegment]:
    """Cluster spans into visual line segments, strictly respecting column gutters."""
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
            # Keep rotated spans isolated
            y_bands.append([sp])
            continue
        ym = 0.5 * (sp.y0 + sp.y1)
        placed = False
        for band in reversed(y_bands[-5:]):
            if band[0].is_rotated:
                continue
            band_ym = statistics.mean(0.5 * (b.y0 + b.y1) for b in band)
            if abs(ym - band_ym) <= y_tol:
                # Only split true full-line overwrites (two substantial spans starting at nearly identical x0),
                # never adjacent words whose estimated widths slightly overlap
                x_collides = any(
                    abs(sp.x0 - b.x0) <= 3.5
                    and min(len(sp.text.strip()), len(b.text.strip())) >= 5
                    and abs(sp.font_size - b.font_size) <= 1.5
                    for b in band
                )
                if not x_collides:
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
            # Split across estimated two-column gutter unless large title/heading
            crosses_gutter = (
                est_gutter_x is not None
                and grp_x0 < est_gutter_x - 20.0
                and sp.x0 >= est_gutter_x - 2.0
                and sp.font_size < median_fs * 1.35
                and sub_groups[-1][0].font_size < median_fs * 1.35
            )
            # Split if x jumps backward past segment start (not small-caps kerning jitter) or exceeds gap threshold
            prev_is_sub = sp.font_size <= sub_groups[-1][0].font_size * 0.85
            if crosses_gutter or (sp.x0 - prev.x1 > x_gap_split) or (sp.x0 < grp_x0 - 5.0 and not prev_is_sub):
                sub_groups.append([sp])
            else:
                sub_groups[-1].append(sp)

        for grp in sub_groups:
            normal_fs = max(s.font_size for s in grp)
            normal_ym_list = [
                0.5 * (s.y0 + s.y1) for s in grp if s.font_size >= normal_fs * 0.82
            ]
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
                    kerning_flagged=has_kerning_corruption(cleaned),
                    pua_replaced=stats["pua_replaced"],
                    unmapped_pua=stats["unmapped_pua"],
                    sub_super_reconstructed=sub_sup_count,
                )
            )

    segments.sort(key=lambda seg: (round(seg.y0, 1), seg.x0))
    return segments


def _normalize_hf_pattern(text: str) -> str:
    s = re.sub(r"\d+", "#", text.strip())
    s = re.sub(r"\s+", " ", s)
    return s.lower()


def _detect_headers_footers_and_page_map(
    pages_segments: list[list[LineSegment]],
    page_dims: list[tuple[float, float]],
) -> tuple[list[dict[str, Any]], set[tuple[int, int]]]:
    """Identify repeating running headers/footers, rotated watermarks, cover pages, and printed page offsets."""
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
        if count >= threshold:
            return True
        if pat == "#":
            return True
        if any(k in pat for k in ("copyright", "issn", "all rights reserved", "authorized licensed use")):
            return True
        if n_pages == 1 and any(k in pat for k in ("journal", "vol.", "transactions", "proceedings")):
            return True
        if count >= 2 and any(k in pat for k in ("transactions", "vol.", "www.", "http", "journal", "proceedings")):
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

    # Filter rotated watermarks & repeating side-margin watermarks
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
    _year_cue_re = re.compile(
        r"(?:©|copyright|vol\.|no\.|issn|published|\b(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)\b)",
        re.IGNORECASE,
    )
    for pidx, segs in enumerate(pages_segments):
        w, h = page_dims[pidx]
        full_lower = " ".join(s.text.lower() for s in segs[:25])
        is_cover = any(k in full_lower for k in COVER_KEYWORDS)
        dim_mismatch = abs(w - median_w) > 15 or abs(h - median_h) > 15
        if pidx == 0 and dim_mismatch and len(segs) < 40:
            is_cover = True

        printed_page: int | None = None
        for item in page_hf[pidx]:
            if item["kind"] == "watermark":
                continue
            m_of = re.search(r"\b(\d{1,4})\s*o\s*f\s*\d(?:\s*\d){0,3}\b", item["text"])
            if m_of:
                printed_page = int(m_of.group(1))
                break
            # Lookahead prevents adjacent numbers (e.g. "2026 101") from swallowing the delimiter space
            nums = [int(x) for x in re.findall(r"(?:^|\s)(\d{1,4})(?=\s|$)", item["text"])]
            valid_nums = [v for v in nums if 1 <= v <= 9999]
            if not valid_nums:
                continue
            has_year_cue = bool(_year_cue_re.search(item["text"]))
            cand_order = list(reversed(valid_nums)) if item["kind"] == "header" else valid_nums
            chosen: int | None = None
            for val in cand_order:
                if 1990 <= val <= 2035 and (len(valid_nums) > 1 or has_year_cue):
                    continue
                chosen = val
                break
            if chosen is not None:
                printed_page = chosen
                break

        page_map.append(
            {
                "pdf_page": pidx + 1,
                "printed_page": printed_page,
                "is_cover_or_terms_page": is_cover,
                "headers_footers": page_hf[pidx],
            }
        )

    # Interpolate missing printed_page numbers as int BEFORE downstream block extraction
    anchor_offsets: list[int] = []
    for pm in page_map:
        if not pm.get("is_cover_or_terms_page") and pm.get("printed_page") is not None:
            anchor_offsets.append(int(pm["printed_page"]) - int(pm["pdf_page"]))
    if anchor_offsets:
        mode_offset = max(set(anchor_offsets), key=anchor_offsets.count)
        if anchor_offsets.count(mode_offset) >= 2:
            for pm in page_map:
                if not pm.get("is_cover_or_terms_page") and pm.get("printed_page") is None:
                    est_pp = int(pm["pdf_page"]) + mode_offset
                    if est_pp >= 1:
                        pm["printed_page"] = int(est_pp)
                        pm["printed_page_inferred"] = True

    return page_map, hf_indices


def _detect_columns_and_order(
    segs: list[LineSegment], page_width: float
) -> tuple[list[LineSegment], str, float | None]:
    """Reorder line segments into true reading order (spanning bands + multi-column XY-cut)."""
    if not segs:
        return [], "empty", None

    center_min = page_width * 0.42
    center_max = page_width * 0.58

    left_only = [s for s in segs if s.x1 <= center_max and s.x0 < page_width * 0.48]
    right_only = [s for s in segs if s.x0 >= page_width * 0.48 or (s.x0 >= center_min and len(s.text.strip()) >= 6)]
    spanning = [s for s in segs if s.x0 < center_min and s.x1 > center_max]

    is_two_col = len(left_only) >= 5 and len(right_only) >= 5 and (len(left_only) + len(right_only)) >= len(segs) * 0.55
    if not is_two_col:
        ordered = sorted(segs, key=lambda s: (round(s.y0, 1), s.x0))
        return ordered, "single_column", None

    left_edge = max((s.x1 for s in left_only if s.x1 <= page_width * 0.52), default=page_width * 0.48)
    right_edge = min((s.x0 for s in right_only if len(s.text.strip()) >= 4), default=page_width * 0.52)
    gutter_x = 0.5 * (left_edge + right_edge)
    if not (page_width * 0.38 <= gutter_x <= page_width * 0.62):
        gutter_x = page_width * 0.5

    # Only treat lines as spanning bands if they are genuinely wide (titles, abstracts, wide captions)
    wide_spanning = [
        s for s in spanning if (s.x1 - s.x0) >= page_width * 0.45 or s.font_size >= 11.5
    ]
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
    """Reject math fragments, author-byline markers, reference entries, and single-char drop caps."""
    if not re.search(r"[A-Za-z\u4e00-\u9fff]{2,}", txt):
        return False
    if any(ch in txt for ch in ("=", "∂", "∫", "≤", "≥", "{", "}", "→", "†", "*")):
        return False
    if txt.startswith("[") and REF_START_RE.match(txt):
        return False
    # Reject numbered reference items like "61. L. Qin, ..." while keeping "6. Conclusion" / "8. References"
    if re.match(r"^\d{1,3}\.\s+[A-Z]\.\s*[A-Z]", txt) or ("," in txt and len(txt) > 50):
        return False
    return True


def _classify_line(seg: LineSegment, body_fs: float, in_references: bool) -> str:
    """Classify a single LineSegment into heading, caption, equation, figure_label, or body."""
    txt = seg.text.strip()
    if CAPTION_RE.match(txt):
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
        # Unnumbered bold subheadings: must be at least ~body size (not smaller bold Abstract/captions),
        # start with uppercase/CJK, and not look like a wrapped sentence or plot legend
        if (
            seg.is_bold
            and seg.font_size >= body_fs * 0.94
            and (txt[0].isupper() or "\u4e00" <= txt[0] <= "\u9fff")
            and 6 <= len(txt) <= 85
            and not txt.endswith((".", ",", ";", ":"))
            and not txt.startswith(("Abstract", "Index Terms", "("))
            and not any(w in txt for w in ("Top view", "Front view", "Side view", "Cross-sectional view"))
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
    """Split compact single-line key-value table rows like 'Self-weight 700g' or 'velocity 0.2mm/s'."""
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


from html import escape as _html_escape


def _render_table_html(
    rows: list[list[str]],
    cell_spans: list[list[dict[str, Any]]] | None = None,
    header_row_count: int = 1,
) -> str:
    """Render structured table rows (with optional colspan/rowspan metadata) into clean HTML."""
    if not rows:
        return ""
    out = ["<table>"]
    for r_idx, row in enumerate(rows):
        if r_idx == 0:
            out.append("  <thead>")
        elif r_idx == header_row_count:
            out.append("  </thead>")
            out.append("  <tbody>")
        tag = "th" if r_idx < header_row_count else "td"
        if cell_spans and r_idx < len(cell_spans) and cell_spans[r_idx]:
            cells_html = []
            for c in cell_spans[r_idx]:
                attrs = ""
                cs = int(c.get("colspan") or 1)
                rs = int(c.get("rowspan") or 1)
                if cs > 1:
                    attrs += f' colspan="{cs}"'
                if rs > 1:
                    attrs += f' rowspan="{rs}"'
                cells_html.append(f"<{tag}{attrs}>{_html_escape(str(c.get('text') or ''))}</{tag}>")
            out.append("    <tr>" + "".join(cells_html) + "</tr>")
        else:
            out.append("    <tr>" + "".join(f"<{tag}>{_html_escape(str(val or ''))}</{tag}>" for val in row) + "</tr>")
    if len(rows) <= header_row_count:
        out.append("  </thead>")
    else:
        out.append("  </tbody>")
    out.append("</table>")
    return "\n".join(out)


def _build_aligned_table_grid(
    multi_rows: list[list[LineSegment]],
) -> tuple[list[list[str]], list[list[dict[str, Any]]], list[dict[str, Any]]]:
    """Align geometrically separated table segments into true columns, preserving empty cells and colspan headers."""
    max_cols = max(len(r) for r in multi_rows)
    # Estimate canonical column [x0, x1] intervals from rows with full/near-full column counts
    anchor_rows = [r for r in multi_rows if len(r) == max_cols] or multi_rows
    col_bounds: list[list[float]] = []
    for c_idx in range(max_cols):
        xs0 = [r[c_idx].x0 for r in anchor_rows if c_idx < len(r)]
        xs1 = [r[c_idx].x1 for r in anchor_rows if c_idx < len(r)]
        if xs0 and xs1:
            col_bounds.append([min(xs0), max(xs1)])
    if not col_bounds:
        plain = [[c.text for c in r] + [""] * (max_cols - len(r)) for r in multi_rows]
        return plain, [], []

    col_bounds.sort(key=lambda b: b[0])
    ncols = len(col_bounds)
    col_centers = [0.5 * (b[0] + b[1]) for b in col_bounds]
    col_mids = [0.5 * (col_bounds[i][1] + col_bounds[i + 1][0]) for i in range(ncols - 1)]

    grid_rows: list[list[str]] = []
    span_rows: list[list[dict[str, Any]]] = []
    merged_records: list[dict[str, Any]] = []

    for r_idx, row in enumerate(multi_rows):
        row_cells = [""] * ncols
        row_span_entries: list[dict[str, Any]] = []
        used_cols: set[int] = set()
        sorted_row = sorted(row, key=lambda z: z.x0)
        for seg_idx, seg in enumerate(sorted_row):
            # Find all canonical columns substantially overlapped by this segment
            overlapped = [
                ci
                for ci, (cx0, cx1) in enumerate(col_bounds)
                if min(seg.x1, cx1) - max(seg.x0, cx0) > 2.0
                or (seg.x0 <= col_centers[ci] <= seg.x1)
            ]
            if not overlapped:
                seg_mid = 0.5 * (seg.x0 + seg.x1)
                best_ci = min(range(ncols), key=lambda ci: abs(col_centers[ci] - seg_mid))
                overlapped = [best_ci]
            # Detect centered multi-column headers spanning across column midpoints
            if len(row) < ncols:
                next_seg_x0 = sorted_row[seg_idx + 1].x0 if seg_idx + 1 < len(sorted_row) else float("inf")
                base_c = min(overlapped)
                for ci in range(base_c + 1, ncols):
                    mid = col_mids[ci - 1]
                    if seg.x0 < mid and (seg.x1 - mid) >= 10.0 and col_bounds[ci][0] < next_seg_x0 - 4.0:
                        if ci not in overlapped:
                            overlapped.append(ci)
                    else:
                        break
            start_c, end_c = min(overlapped), max(overlapped)
            # Avoid colliding with already occupied columns when single-column rows are tight
            while start_c in used_cols and start_c < ncols - 1:
                start_c += 1
            if end_c < start_c:
                end_c = start_c
            cspan = (end_c - start_c + 1) if len(row) < ncols else 1
            if cspan > 1:
                merged_records.append(
                    {"row": r_idx, "start_col": start_c, "colspan": cspan, "text": seg.text}
                )
            if row_cells[start_c]:
                row_cells[start_c] = (row_cells[start_c] + " " + seg.text).strip()
            else:
                row_cells[start_c] = seg.text
            for ci in range(start_c, min(ncols, start_c + cspan)):
                used_cols.add(ci)
            row_span_entries.append({"col": start_c, "colspan": cspan, "rowspan": 1, "text": seg.text})

        # Fill gaps in span_rows for clean HTML rendering
        ordered_spans: list[dict[str, Any]] = []
        c_cursor = 0
        by_col = {e["col"]: e for e in sorted(row_span_entries, key=lambda x: x["col"])}
        while c_cursor < ncols:
            if c_cursor in by_col:
                e = by_col[c_cursor]
                ordered_spans.append(e)
                c_cursor += max(1, int(e["colspan"]))
            else:
                ordered_spans.append({"col": c_cursor, "colspan": 1, "rowspan": 1, "text": ""})
                c_cursor += 1
        grid_rows.append(row_cells)
        span_rows.append(ordered_spans)

    return grid_rows, span_rows, merged_records


def _extract_fitz_tables_on_page(fitz_page: Any) -> list[dict[str, Any]]:
    """Use PyMuPDF native `find_tables()` when available to capture ruled/booktabs grids and merged cells."""
    if not hasattr(fitz_page, "find_tables"):
        return []
    extracted: list[dict[str, Any]] = []
    seen_bboxes: list[list[float]] = []
    for strategy in ("lines_strict", "lines"):
        try:
            finder = fitz_page.find_tables(vertical_strategy=strategy, horizontal_strategy=strategy)
            tabs = getattr(finder, "tables", None) or []
        except Exception:
            continue
        for t in tabs:
            try:
                raw_rows = t.extract() or []
                bbox = [round(float(v), 1) for v in t.bbox]
            except Exception:
                continue
            clean_rows = [
                [re.sub(r"\s+", " ", (c or "")).strip() for c in r]
                for r in raw_rows
                if any((c or "").strip() for c in r)
            ]
            if len(clean_rows) < 2 or max(len(r) for r in clean_rows) < 2:
                continue
            if any(abs(bbox[1] - sb[1]) < 12 and abs(bbox[3] - sb[3]) < 12 for sb in seen_bboxes):
                continue
            seen_bboxes.append(bbox)
            ncols = max(len(r) for r in clean_rows)
            norm_rows = [r + [""] * (ncols - len(r)) for r in clean_rows]
            extracted.append(
                {
                    "bbox": bbox,
                    "rows": norm_rows,
                    "html": _render_table_html(norm_rows, header_row_count=1),
                    "strategy": f"fitz_{strategy}",
                }
            )
    return extracted


CONTINUED_TABLE_RE = re.compile(
    r"(?:\(\s*(?:cont(?:inued|\.)?|续)\s*\)|（\s*续\s*）|\bcontinued\b|续表)",
    re.IGNORECASE,
)
TABLE_NUM_RE = re.compile(
    r"\b(?:TABLE|Table)\s+([IVXLC]+|[SA]?\d+[A-Za-z]?(?:\.\d+)?)\b|表\s*([SA]?\d+)"
)


def _table_number_key(caption: str) -> str | None:
    m = TABLE_NUM_RE.search(caption or "")
    if not m:
        return None
    return (m.group(1) or m.group(2) or "").strip().upper()


def _stitch_continued_tables(tables: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Stitch cross-page continued tables while preserving per-row page provenance, colspan spans, and deduplicating repeated headers."""
    if len(tables) < 2:
        return tables
    stitched: list[dict[str, Any]] = []
    for tab in tables:
        if stitched:
            prev = stitched[-1]
            same_num = (
                _table_number_key(prev.get("caption", "")) is not None
                and _table_number_key(prev.get("caption", "")) == _table_number_key(tab.get("caption", ""))
            )
            is_cont_cap = bool(CONTINUED_TABLE_RE.search(tab.get("caption", "")))
            consec_page = int(tab.get("pdf_page", 0)) == int(prev.get("end_pdf_page", prev.get("pdf_page", 0))) + 1
            if consec_page and (is_cont_cap or same_num) and prev.get("rows") and tab.get("rows"):
                prev_rows = prev["rows"]
                cur_rows = tab["rows"]
                # Skip duplicated header row on continuation page if identical or matching leaf header row
                start_r = 0
                if len(cur_rows) >= 2:
                    if cur_rows[0] == prev_rows[0] or (len(prev_rows) >= 2 and cur_rows[0] == prev_rows[1]):
                        start_r = 1
                prev_ncols = max(len(r) for r in prev_rows)
                added = [r + [""] * max(0, prev_ncols - len(r)) for r in cur_rows[start_r:]]
                row_offset = len(prev_rows)
                prev.setdefault("row_pages", [prev["pdf_page"]] * len(prev_rows))
                prev["rows"] = prev_rows + added
                prev["row_pages"].extend([tab["pdf_page"]] * len(added))
                prev["end_pdf_page"] = tab["pdf_page"]
                prev["is_continued_table"] = True
                prev["continued_pages"] = sorted(set(prev.get("continued_pages") or [prev["pdf_page"]]) | {tab["pdf_page"]})

                # Preserve and merge cell_spans + merged_cells across stitched tables
                prev_spans = list(prev.get("cell_spans") or [])
                cur_spans = list(tab.get("cell_spans") or [])
                if prev_spans:
                    if cur_spans and len(cur_spans) > start_r:
                        prev_spans.extend(cur_spans[start_r:])
                    else:
                        for row_vals in added:
                            prev_spans.append(
                                [{"col": ci, "colspan": 1, "rowspan": 1, "text": v} for ci, v in enumerate(row_vals)]
                            )
                    prev["cell_spans"] = prev_spans

                if tab.get("merged_cells"):
                    prev.setdefault("merged_cells", [])
                    for mc in tab["merged_cells"]:
                        if int(mc.get("row", 0)) >= start_r:
                            shifted = dict(mc)
                            shifted["row"] = int(mc["row"]) - start_r + row_offset
                            prev["merged_cells"].append(shifted)

                header_cnt = 2 if (len(prev_rows) >= 2 and prev.get("merged_cells") and any(int(m.get("row", -1)) == 0 for m in prev["merged_cells"])) else 1
                prev["html"] = _render_table_html(
                    prev["rows"],
                    cell_spans=prev.get("cell_spans") or None,
                    header_row_count=header_cnt,
                )
                continue
        stitched.append(tab)
    return stitched


def _detect_text_table_around_caption(
    raw_page_segs: list[LineSegment],
    caption_seg: LineSegment,
    gutter_x: float | None,
    page_width: float,
    body_fs: float,
) -> dict[str, Any] | None:
    """Extract multi-column or compact key-value text table rows immediately above/below a Table caption."""
    in_left = caption_seg.x1 <= (gutter_x + 15 if gutter_x else page_width)
    in_right = caption_seg.x0 >= (gutter_x - 15 if gutter_x else 0.0)
    col_segs = [
        s
        for s in raw_page_segs
        if s is not caption_seg
        and (
            (gutter_x is None)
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

        # Case A: true multi-cell x-separated rows
        multi_rows: list[list[LineSegment]] = []
        for row in ordered_rows:
            if len(row) >= 2:
                multi_rows.append(sorted(row, key=lambda z: z.x0))
            elif multi_rows:
                break

        # Case B: compact single-line key-value rows (smaller font than body)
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
            return {
                "rows": str_rows,
                "html": _render_table_html(str_rows, header_row_count=1),
                "merged_cells": [],
                "bbox": [
                    round(min(c.x0 for c in all_cells), 1),
                    round(min(c.y0 for c in all_cells), 1),
                    round(max(c.x1 for c in all_cells), 1),
                    round(max(c.y1 for c in all_cells), 1),
                ],
                "direction_from_caption": direction,
                "cell_segments": [id(c) for c in all_cells],
            }

        if len(multi_rows) >= 2:
            if direction == "above":
                multi_rows.reverse()
            str_rows, span_rows, merged_cells = _build_aligned_table_grid(multi_rows)
            all_cells = [c for r in multi_rows for c in r]
            header_cnt = 2 if (len(str_rows) >= 2 and any(int(m.get("row", -1)) == 0 for m in merged_cells)) else 1
            return {
                "rows": str_rows,
                "cell_spans": span_rows,
                "html": _render_table_html(str_rows, cell_spans=span_rows, header_row_count=header_cnt),
                "merged_cells": merged_cells,
                "bbox": [
                    round(min(c.x0 for c in all_cells), 1),
                    round(min(c.y0 for c in all_cells), 1),
                    round(max(c.x1 for c in all_cells), 1),
                    round(max(c.y1 for c in all_cells), 1),
                ],
                "direction_from_caption": direction,
                "cell_segments": [id(c) for c in all_cells],
            }
    return None


def _detect_non_text_table_gap(
    raw_page_segs: list[LineSegment],
    caption_seg: LineSegment,
    img_boxes: list[list[float]],
    gutter_x: float | None,
) -> dict[str, Any] | None:
    """Detect empty text gap or overlapping raster image under a TABLE caption."""
    col_segs = [
        s
        for s in raw_page_segs
        if s is not caption_seg
        and (
            gutter_x is None
            or (caption_seg.x0 < gutter_x and s.x0 < gutter_x)
            or (caption_seg.x0 >= gutter_x and s.x0 >= gutter_x)
        )
    ]
    below = [s for s in col_segs if s.y0 > caption_seg.y1 + 2]
    next_y = min((s.y0 for s in below), default=caption_seg.y1 + 120.0)
    gap_pt = round(next_y - caption_seg.y1, 1)

    overlapping_img = any(
        abs(ib[1] - caption_seg.y1) < 60 or (ib[1] <= caption_seg.y0 <= ib[3])
        for ib in img_boxes
    )
    if gap_pt >= 65.0 or overlapping_img:
        return {
            "gap_height_pt": gap_pt,
            "overlapping_raster_image": overlapping_img,
            "estimated_bbox": [
                round(caption_seg.x0 - 40, 1),
                round(caption_seg.y0, 1),
                round(caption_seg.x1 + 80, 1),
                round(next_y, 1),
            ],
        }
    return None


def _clean_ocr_text(raw: str) -> str:
    """Post-process OCR output: de-hyphenate line breaks, clean stray control chars, preserve lines."""
    s = raw.replace("\r\n", "\n").replace("\r", "\n")
    s = re.sub(r"([A-Za-z])-\n([a-z])", r"\1\2", s)
    lines = [re.sub(r"[ \t]+", " ", ln).strip() for ln in s.splitlines()]
    return "\n".join(ln for ln in lines if ln).strip()


def _render_visual_crop(
    pdf_path: Path,
    fitz_doc: Any,
    page_num: int,
    bbox: list[float],
    page_width: float,
    page_height: float,
    out_png: Path,
) -> str | None:
    """Persist a high-DPI PNG crop of a table/equation/scanned region when fitz or pdftoppm+PIL is available."""
    out_png.parent.mkdir(parents=True, exist_ok=True)
    x0 = max(0.0, float(bbox[0]) - 6.0)
    y0 = max(0.0, float(bbox[1]) - 6.0)
    x1 = min(page_width, float(bbox[2]) + 6.0)
    y1 = min(page_height, float(bbox[3]) + 6.0)
    if x1 <= x0 + 4 or y1 <= y0 + 4:
        return None
    if fitz_doc is not None:
        try:
            import fitz  # type: ignore

            page = fitz_doc[page_num - 1]
            clip = fitz.Rect(x0, y0, x1, y1)
            pix = page.get_pixmap(dpi=220, clip=clip)
            pix.save(str(out_png))
            return out_png.as_posix()
        except Exception:
            pass
    import shutil

    if not shutil.which("pdftoppm"):
        return None
    try:
        from PIL import Image  # type: ignore
    except Exception:
        return None
    with tempfile.TemporaryDirectory() as tmpdir:
        tmp = Path(tmpdir)
        prefix = tmp / "page"
        try:
            proc = subprocess.run(
                ["pdftoppm", "-png", "-r", "220", "-f", str(page_num), "-l", str(page_num), "-singlefile", str(pdf_path), str(prefix)],
                capture_output=True,
                text=True,
                timeout=30,
            )
            img_path = tmp / "page.png"
            if proc.returncode != 0 or not img_path.exists():
                return None
            im = Image.open(img_path)
            sx = im.width / max(page_width, 1.0)
            sy = im.height / max(page_height, 1.0)
            im.crop((int(x0 * sx), int(y0 * sy), int(x1 * sx), int(y1 * sy))).save(out_png)
            return out_png.as_posix()
        except Exception:
            return None


_TESS_LANG_CACHE: dict[str, str | None] = {"checked": None, "lang": None}


def _detect_tesseract_lang() -> str | None:
    """Detect installed tesseract language packs once (prefer chi_sim+eng, fallback eng)."""
    if _TESS_LANG_CACHE["checked"] is not None:
        return _TESS_LANG_CACHE["lang"]
    _TESS_LANG_CACHE["checked"] = "1"
    try:
        proc = subprocess.run(
            ["tesseract", "--list-langs"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=5,
        )
        if proc.returncode == 0:
            langs = {ln.strip() for ln in proc.stdout.splitlines() if ln.strip() and not ln.startswith("List of")}
            if "chi_sim" in langs and "eng" in langs:
                _TESS_LANG_CACHE["lang"] = "chi_sim+eng"
            elif "eng" in langs:
                _TESS_LANG_CACHE["lang"] = "eng"
            elif langs:
                _TESS_LANG_CACHE["lang"] = sorted(langs)[0]
    except Exception:
        _TESS_LANG_CACHE["lang"] = None
    return _TESS_LANG_CACHE["lang"]


def _try_ocr_region(
    pdf_path: Path, page_num: int, bbox: list[float], page_width: float, page_height: float, fitz_doc: Any = None
) -> tuple[str | None, str | None, str | None]:
    """Attempt cropped OCR using fitz/pdftoppm + tesseract; never raises on timeout/OSError.

    Returns (cleaned_text, ocr_lang, error_detail).
    """
    import shutil

    if not shutil.which("tesseract"):
        return None, None, "tesseract_not_installed"
    lang = _detect_tesseract_lang()
    with tempfile.TemporaryDirectory() as tmpdir:
        crop_file = Path(tmpdir) / "crop.png"
        rendered = _render_visual_crop(pdf_path, fitz_doc, page_num, bbox, page_width, page_height, crop_file)
        if not rendered:
            return None, lang, "ocr_render_failed_or_timed_out"
        cmd = ["tesseract", str(crop_file), "stdout", "--psm", "6"]
        if lang:
            cmd.extend(["-l", lang])
        try:
            ocr_proc = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=30,
            )
            if ocr_proc.returncode == 0 and ocr_proc.stdout.strip():
                return _clean_ocr_text(ocr_proc.stdout), lang, None
            err = (ocr_proc.stderr or "").strip() or f"tesseract_exit_{ocr_proc.returncode}"
            return None, lang, err[:240]
        except subprocess.TimeoutExpired:
            return None, lang, "tesseract_timeout_30s"
        except Exception as exc:
            return None, lang, f"{type(exc).__name__}: {exc}"


def _empty_failed_result(
    source_name: str,
    backend: str,
    kind: str,
    detail: str,
    *,
    page_count: int = 0,
    encryption: dict[str, Any] | None = None,
    source_sha256: str | None = None,
    source_size_bytes: int | None = None,
) -> dict[str, Any]:
    """Return a uniform schema-complete failed result envelope instead of crashing."""
    return {
        "source_file": source_name,
        "source_sha256": source_sha256,
        "source_size_bytes": source_size_bytes,
        "backend": backend,
        "status": "failed",
        "page_count": page_count,
        "body_font_size_pt": None,
        "encryption": encryption or {"is_encrypted": False, "decrypted": False},
        "metadata": {"title": "", "doi": None, "abstract": ""},
        "page_map": [],
        "pages": [],
        "sections": [],
        "paragraphs": [],
        "tables": [],
        "equations": [],
        "figures": [],
        "references": [],
        "visual_crops": [],
        "repair_stats": {
            "pua_replaced": 0,
            "unmapped_pua": {},
            "dehyphenations": 0,
            "sub_super_reconstructed": 0,
            "kerning_flagged_lines": 0,
            "headers_footers_filtered": 0,
        },
        "boundaries_and_uncertainty": [
            {
                "kind": kind,
                "severity": "high",
                "detail": detail,
            }
        ],
    }


def parse_pdf(
    pdf_path: Path,
    password: str = "",
    enable_ocr: bool = False,
    crop_dir: Path | None = None,
) -> dict[str, Any]:
    """Parse a scientific PDF into structured, provenance-backed JSON."""
    if not pdf_path.exists() or not pdf_path.is_file():
        return _empty_failed_result(
            pdf_path.name or pdf_path.as_posix(),
            "none",
            "missing_file",
            f"Input PDF not found or not a regular file: {pdf_path.as_posix()}",
        )
    try:
        source_size_bytes = int(pdf_path.stat().st_size)
        source_sha256 = compute_file_sha256(pdf_path)
    except Exception as exc:
        return _empty_failed_result(
            pdf_path.name,
            "none",
            "unreadable_file",
            f"Cannot read input PDF '{pdf_path.name}': {type(exc).__name__}: {exc}",
        )
    if source_size_bytes == 0:
        return _empty_failed_result(
            pdf_path.name,
            "none",
            "corrupt_or_empty_pdf",
            f"Input PDF is empty (0 bytes): {pdf_path.name}",
            source_sha256=source_sha256,
            source_size_bytes=0,
        )

    backend = "none"
    pages_raw_spans: list[list[Span]] = []
    pages_img_boxes: list[list[list[float]]] = []
    pages_fitz_tables: list[list[dict[str, Any]]] = []
    page_dims: list[tuple[float, float]] = []
    boundaries: list[dict[str, Any]] = []
    visual_crops: list[dict[str, Any]] = []
    encryption_info: dict[str, Any] = {"is_encrypted": False, "decrypted": True}
    fitz_doc: Any = None

    def _fail(
        kind: str,
        detail: str,
        *,
        backend_name: str,
        page_count: int = 0,
        encryption: dict[str, Any] | None = None,
        extra_boundaries: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        if fitz_doc is not None:
            try:
                fitz_doc.close()
            except Exception:
                pass
        res = _empty_failed_result(
            pdf_path.name,
            backend_name,
            kind,
            detail,
            page_count=page_count,
            encryption=encryption,
            source_sha256=source_sha256,
            source_size_bytes=source_size_bytes,
        )
        if extra_boundaries:
            res["boundaries_and_uncertainty"] = extra_boundaries
        return res

    fitz_mod = None
    try:
        import fitz  # type: ignore

        fitz_mod = fitz
    except Exception:
        fitz_mod = None

    if fitz_mod is not None:
        backend = "fitz"
        try:
            doc = fitz_mod.open(str(pdf_path))
        except Exception as exc:
            return _fail(
                "corrupt_or_unreadable_pdf",
                f"PyMuPDF failed to open '{pdf_path.name}': {type(exc).__name__}: {exc}",
                backend_name=backend,
            )
        fitz_doc = doc
        if doc.is_encrypted:
            encryption_info["is_encrypted"] = True
            ok = doc.authenticate(password)
            if not ok:
                encryption_info["decrypted"] = False
                return _fail(
                    "encrypted_pdf",
                    "PDF requires a user password to decrypt.",
                    backend_name=backend,
                    page_count=len(doc),
                    encryption=encryption_info,
                )
        for pidx, page in enumerate(doc):
            rect = page.rect
            page_dims.append((float(rect.width), float(rect.height)))
            spans, imgs, err = _extract_page_spans_fitz(page)
            if err:
                boundaries.append({"kind": "page_extract_error", "severity": "medium", "pdf_page": pidx + 1, "detail": err})
            pages_raw_spans.append(spans)
            pages_img_boxes.append(imgs)
            pages_fitz_tables.append(_extract_fitz_tables_on_page(page))
    else:
        try:
            import pypdf
        except Exception as exc:
            return _fail(
                "missing_pdf_backend",
                f"Neither PyMuPDF (fitz) nor pypdf is available in runtime: {type(exc).__name__}: {exc}",
                backend_name="none",
            )

        backend = "pypdf_layout"
        try:
            reader = pypdf.PdfReader(str(pdf_path))
        except Exception as exc:
            return _fail(
                "corrupt_or_unreadable_pdf",
                f"pypdf failed to read '{pdf_path.name}': {type(exc).__name__}: {exc}",
                backend_name=backend,
            )
        # Check and decrypt BEFORE accessing reader.pages (some encrypted PDFs error on page count before decrypt)
        if reader.is_encrypted:
            encryption_info["is_encrypted"] = True
            try:
                enc_obj = reader.trailer.get("/Encrypt")
                if enc_obj:
                    enc_dict = enc_obj.get_object()
                    encryption_info["algorithm"] = str(enc_dict.get("/CF", enc_dict.get("/Filter", "")))
                dec_res = reader.decrypt(password)
                if not dec_res:
                    encryption_info["decrypted"] = False
                    return _fail(
                        "encrypted_pdf",
                        "PDF is encrypted and empty password did not unlock it.",
                        backend_name=backend,
                        encryption=encryption_info,
                    )
            except Exception as exc:
                encryption_info["decrypted"] = False
                encryption_info["error"] = f"{type(exc).__name__}: {exc}"
                return _fail(
                    "encrypted_pdf_missing_crypto_dep",
                    (
                        f"PDF is encrypted ({encryption_info.get('algorithm', 'AES')}) "
                        f"and decryption failed in current runtime: {type(exc).__name__}: {exc}"
                    ),
                    backend_name=backend,
                    encryption=encryption_info,
                )

        try:
            total_pages = len(reader.pages)
        except Exception as exc:
            return _fail(
                "corrupt_or_unreadable_pdf",
                f"pypdf failed to inspect pages of '{pdf_path.name}': {type(exc).__name__}: {exc}",
                backend_name=backend,
                encryption=encryption_info,
            )

        for pidx, page in enumerate(reader.pages):
            mb = page.mediabox
            pw = float(mb.width)
            ph = float(mb.height)
            page_dims.append((pw, ph))
            spans, imgs, err = _extract_page_spans_pypdf(page, pw, ph)
            if err:
                encryption_info["error"] = err
                is_crypto = "cryptography" in err or "DependencyError" in err
                kind = "encrypted_pdf_missing_crypto_dep" if is_crypto else "page_extract_error"
                boundaries.append({"kind": kind, "severity": "high" if is_crypto else "medium", "pdf_page": pidx + 1, "detail": err})
                if is_crypto:
                    encryption_info["decrypted"] = False
                    return _fail(
                        kind,
                        err,
                        backend_name=backend,
                        page_count=total_pages,
                        encryption=encryption_info,
                        extra_boundaries=boundaries,
                    )
            pages_raw_spans.append(spans)
            pages_img_boxes.append(imgs)

    if not page_dims:
        return _fail(
            "zero_page_pdf",
            "PDF contains 0 pages.",
            backend_name=backend,
            page_count=0,
            encryption={"is_encrypted": encryption_info["is_encrypted"], "decrypted": True},
        )

    pages_segments: list[list[LineSegment]] = [
        _merge_spans_to_line_segments(sp_list, page_dims[i][0])
        for i, sp_list in enumerate(pages_raw_spans)
    ]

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
        boundaries.append(
            {
                "kind": "page_number_offset_or_cover",
                "severity": "info",
                "cover_or_terms_pdf_pages": cover_pages,
                "detail": "Detected publisher cover/terms pages; printed page numbers mapped separately from PDF page index.",
            }
        )

    sections: list[dict[str, Any]] = []
    paragraphs: list[dict[str, Any]] = []
    tables: list[dict[str, Any]] = []
    equations: list[dict[str, Any]] = []
    figures: list[dict[str, Any]] = []
    references: list[dict[str, Any]] = []
    pages_summary: list[dict[str, Any]] = []

    repair_totals: dict[str, Any] = {
        "pua_replaced": 0,
        "unmapped_pua": {},
        "dehyphenations": 0,
        "sub_super_reconstructed": 0,
        "kerning_flagged_lines": 0,
        "headers_footers_filtered": len(hf_indices),
    }

    current_section = "Front Matter"
    in_references = False
    scanned_pages: list[int] = []
    pending_dropcap = ""

    for pidx, segs in enumerate(pages_segments):
        pdf_page = pidx + 1
        printed_page = page_map[pidx]["printed_page"]
        is_cover = page_map[pidx]["is_cover_or_terms_page"]
        pw, ph = page_dims[pidx]
        img_boxes = pages_img_boxes[pidx]

        body_segs = [s for sidx, s in enumerate(segs) if (pidx, sidx) not in hf_indices]
        total_chars = sum(len(s.text) for s in body_segs)
        if total_chars < 40 and img_boxes:
            scanned_pages.append(pdf_page)
            crop_png = None
            if crop_dir:
                crop_png = _render_visual_crop(
                    pdf_path, fitz_doc, pdf_page, [0.0, 0.0, pw, ph], pw, ph, crop_dir / f"PAGE_{pdf_page:03d}_scanned.png"
                )
                if crop_png:
                    visual_crops.append({"kind": "scanned_page", "id": f"PAGE-{pdf_page:03d}", "pdf_page": pdf_page, "path": crop_png})
            ocr_text, ocr_lang, ocr_err = (
                _try_ocr_region(pdf_path, pdf_page, [0, 0, pw, ph], pw, ph, fitz_doc=fitz_doc)
                if enable_ocr
                else (None, None, None)
            )
            boundaries.append(
                {
                    "kind": "scanned_or_no_text_layer_page",
                    "severity": "high",
                    "pdf_page": pdf_page,
                    "printed_page": printed_page,
                    "ocr_attempted": enable_ocr,
                    "ocr_succeeded": bool(ocr_text),
                    "ocr_lang": ocr_lang,
                    "ocr_error": ocr_err,
                    "visual_crop_png": crop_png,
                    "detail": "Page has almost no extractable text layer alongside raster image(s).",
                }
            )
            if ocr_text:
                paragraphs.append(
                    {
                        "id": f"P-{len(paragraphs)+1:04d}",
                        "pdf_page": pdf_page,
                        "printed_page": printed_page,
                        "section": current_section,
                        "extraction_method": "ocr_full_page",
                        "text": ocr_text,
                    }
                )
            pages_summary.append(
                {
                    "pdf_page": pdf_page,
                    "printed_page": printed_page,
                    "layout": "scanned_no_text_layer",
                    "char_count": total_chars,
                    "image_count": len(img_boxes),
                }
            )
            continue

        ordered, layout_kind, gutter_x = _detect_columns_and_order(body_segs, pw)

        for s in ordered:
            repair_totals["pua_replaced"] += s.pua_replaced
            repair_totals["sub_super_reconstructed"] += s.sub_super_reconstructed
            if s.kerning_flagged:
                repair_totals["kerning_flagged_lines"] += 1
            for code, cnt in s.unmapped_pua.items():
                repair_totals["unmapped_pua"][code] = repair_totals["unmapped_pua"].get(code, 0) + cnt

        consumed_seg_ids: set[int] = set()
        for seg in ordered:
            if id(seg) in consumed_seg_ids:
                continue
            m_cap = CAPTION_RE.match(seg.text)
            if not m_cap:
                continue

            is_table_cap = bool(m_cap.group(2) or (m_cap.group(3) and m_cap.group(3).startswith("表")))
            cap_lines = [seg]
            seg_pos = ordered.index(seg)
            for nxt in ordered[seg_pos + 1 :]:
                x_tol = 60 if is_table_cap else 25
                same_y_siblings = sum(1 for bs in body_segs if abs(bs.y0 - nxt.y0) <= 4.5)
                if is_table_cap and (
                    same_y_siblings >= 2
                    or _split_kv_table_line(nxt.text) is not None
                    or (seg.is_bold and not nxt.is_bold and len(nxt.text) <= 30)
                ):
                    break
                if (
                    abs(nxt.x0 - seg.x0) <= x_tol
                    and 0 < nxt.y0 - cap_lines[-1].y1 <= seg.font_size * 1.4
                    and nxt.font_size <= max(seg.font_size + 0.5, body_fs * 0.92)
                    and not CAPTION_RE.match(nxt.text)
                    and not (SECTION_HEADING_RE.match(nxt.text) and not nxt.text.isupper())
                ):
                    cap_lines.append(nxt)
                    # Table title subtitle usually spans 1-2 lines
                    if is_table_cap and nxt.text.isupper():
                        break
                else:
                    break

            cap_text, dehy = join_wrapped_lines([c.text for c in cap_lines])
            repair_totals["dehyphenations"] += dehy
            cap_bbox = [
                round(min(c.x0 for c in cap_lines), 1),
                round(min(c.y0 for c in cap_lines), 1),
                round(max(c.x1 for c in cap_lines), 1),
                round(max(c.y1 for c in cap_lines), 1),
            ]
            for c in cap_lines:
                consumed_seg_ids.add(id(c))

            if is_table_cap:
                # Prefer PyMuPDF native table grid if matched near caption in the same horizontal span/column
                fitz_tab_match = None
                if pidx < len(pages_fitz_tables):
                    for ft in pages_fitz_tables[pidx]:
                        tb = ft["bbox"]
                        vert_near = (0 <= tb[1] - cap_bbox[3] <= 120) or (0 <= cap_bbox[1] - tb[3] <= 120)
                        horiz_overlap = min(tb[2], cap_bbox[2]) - max(tb[0], cap_bbox[0]) > -25.0
                        if vert_near and horiz_overlap:
                            fitz_tab_match = ft
                            break

                text_tab = _detect_text_table_around_caption(body_segs, seg, gutter_x, pw, body_fs)
                if fitz_tab_match:
                    tb = fitz_tab_match["bbox"]
                    for s_body in body_segs:
                        if s_body.x0 >= tb[0] - 4 and s_body.x1 <= tb[2] + 4 and s_body.y0 >= tb[1] - 4 and s_body.y1 <= tb[3] + 4:
                            consumed_seg_ids.add(id(s_body))
                    tables.append(
                        {
                            "id": f"TAB-{len(tables)+1:03d}",
                            "pdf_page": pdf_page,
                            "end_pdf_page": pdf_page,
                            "printed_page": printed_page,
                            "caption": cap_text,
                            "caption_bbox": cap_bbox,
                            "table_bbox": tb,
                            "extraction_status": "extracted_fitz_table",
                            "extraction_strategy": fitz_tab_match["strategy"],
                            "rows": fitz_tab_match["rows"],
                            "html": fitz_tab_match["html"],
                            "merged_cells": [],
                        }
                    )
                elif text_tab:
                    for cid in text_tab["cell_segments"]:
                        consumed_seg_ids.add(cid)
                    tables.append(
                        {
                            "id": f"TAB-{len(tables)+1:03d}",
                            "pdf_page": pdf_page,
                            "end_pdf_page": pdf_page,
                            "printed_page": printed_page,
                            "caption": cap_text,
                            "caption_bbox": cap_bbox,
                            "table_bbox": text_tab["bbox"],
                            "extraction_status": "extracted_text_table",
                            "rows": text_tab["rows"],
                            "cell_spans": text_tab.get("cell_spans", []),
                            "html": text_tab.get("html", ""),
                            "merged_cells": text_tab.get("merged_cells", []),
                        }
                    )
                else:
                    gap_info = _detect_non_text_table_gap(body_segs, cap_lines[-1], img_boxes, gutter_x)
                    tab_id = f"TAB-{len(tables)+1:03d}"
                    crop_png = None
                    if crop_dir and gap_info:
                        crop_png = _render_visual_crop(
                            pdf_path, fitz_doc, pdf_page, gap_info["estimated_bbox"], pw, ph, crop_dir / f"{tab_id}_p{pdf_page}.png"
                        )
                        if crop_png:
                            visual_crops.append({"kind": "non_text_table", "id": tab_id, "pdf_page": pdf_page, "path": crop_png})
                    ocr_txt, ocr_lang, ocr_err = (
                        _try_ocr_region(pdf_path, pdf_page, gap_info["estimated_bbox"], pw, ph, fitz_doc=fitz_doc)
                        if (enable_ocr and gap_info)
                        else (None, None, None)
                    )
                    tab_entry = {
                        "id": tab_id,
                        "pdf_page": pdf_page,
                        "end_pdf_page": pdf_page,
                        "printed_page": printed_page,
                        "caption": cap_text,
                        "caption_bbox": cap_bbox,
                        "extraction_status": "ocr_extracted_table" if ocr_txt else "unparsed_non_text_table",
                        "rows": [],
                        "ocr_raw_text": ocr_txt,
                        "ocr_lang": ocr_lang,
                        "ocr_error": ocr_err,
                        "visual_crop_png": crop_png,
                        "gap_diagnostics": gap_info,
                    }
                    tables.append(tab_entry)
                    if not ocr_txt:
                        boundaries.append(
                            {
                                "kind": "unparsed_non_text_table",
                                "severity": "medium",
                                "pdf_page": pdf_page,
                                "printed_page": printed_page,
                                "table_id": tab_entry["id"],
                                "caption": cap_text,
                                "visual_crop_png": crop_png,
                                "detail": (
                                    "Table caption found with no extractable text-layer rows; "
                                    "table body is rendered as vector path outlines or raster image."
                                ),
                                "gap_diagnostics": gap_info,
                            }
                        )
            else:
                figures.append(
                    {
                        "id": f"FIG-{len(figures)+1:03d}",
                        "pdf_page": pdf_page,
                        "printed_page": printed_page,
                        "caption": cap_text,
                        "caption_bbox": cap_bbox,
                    }
                )

        para_buf: list[LineSegment] = []

        def _flush_para() -> None:
            nonlocal para_buf, pending_dropcap
            if not para_buf:
                return
            joined, dehy = join_wrapped_lines([x.text for x in para_buf])
            repair_totals["dehyphenations"] += dehy
            if pending_dropcap:
                if joined and joined[0].isupper():
                    joined = pending_dropcap + joined
                pending_dropcap = ""

            bbox = [
                round(min(x.x0 for x in para_buf), 1),
                round(min(x.y0 for x in para_buf), 1),
                round(max(x.x1 for x in para_buf), 1),
                round(max(x.y1 for x in para_buf), 1),
            ]
            kerning_warn = any(x.kerning_flagged for x in para_buf)
            if in_references and not is_cover:
                if references and not REF_START_RE.match(joined):
                    prev_ref = references[-1]["text"]
                    if prev_ref.endswith("-") and joined and joined[0].islower():
                        references[-1]["text"] = prev_ref[:-1] + joined
                    else:
                        references[-1]["text"] = (prev_ref + " " + joined).strip()
                    references[-1]["end_pdf_page"] = pdf_page
                else:
                    references.append(
                        {
                            "id": f"REF-{len(references)+1:04d}",
                            "pdf_page": pdf_page,
                            "end_pdf_page": pdf_page,
                            "printed_page": printed_page,
                            "bbox": bbox,
                            "text": joined,
                        }
                    )
            else:
                if (
                    paragraphs
                    and not is_cover
                    and paragraphs[-1]["section"] == current_section
                    and not paragraphs[-1].get("is_cover")
                    and paragraphs[-1]["text"]
                    and paragraphs[-1]["text"][-1] not in ".!?。！？:：]"
                    and joined
                    and (joined[0].islower() or joined[0] in "([,;0123456789")
                ):
                    prev_text = paragraphs[-1]["text"]
                    if prev_text.endswith("-") and joined[0].islower():
                        paragraphs[-1]["text"] = prev_text[:-1] + joined
                        repair_totals["dehyphenations"] += 1
                    else:
                        paragraphs[-1]["text"] = prev_text + " " + joined
                    paragraphs[-1]["end_pdf_page"] = pdf_page
                    paragraphs[-1]["kerning_warning"] = paragraphs[-1].get("kerning_warning", False) or kerning_warn
                else:
                    paragraphs.append(
                        {
                            "id": f"P-{len(paragraphs)+1:04d}",
                            "pdf_page": pdf_page,
                            "end_pdf_page": pdf_page,
                            "printed_page": printed_page,
                            "section": current_section,
                            "is_cover": is_cover,
                            "bbox": bbox,
                            "kerning_warning": kerning_warn,
                            "text": joined,
                        }
                    )
            para_buf = []

        for seg in ordered:
            if id(seg) in consumed_seg_ids:
                continue
            cls = _classify_line(seg, body_fs, in_references)
            if cls == "dropcap":
                pending_dropcap = seg.text.strip()
                continue
            if cls == "figure_label":
                continue
            if cls == "heading" and not is_cover:
                _flush_para()
                # Split "Abstract—Electroadhesion..." or "Abstract Electrostatic adhesion..." cleanly
                m_abs = re.match(r"^(Abstract|ABSTRACT|摘要)(?:\s*[—:\-–]+\s*|\s+(?=[A-Z\u4e00-\u9fff].{15,}))(.+)$", seg.text)
                if m_abs:
                    current_section = m_abs.group(1)
                    sections.append(
                        {
                            "id": f"SEC-{len(sections)+1:03d}",
                            "title": current_section,
                            "pdf_page": pdf_page,
                            "printed_page": printed_page,
                            "font_size": seg.font_size,
                            "bbox": [seg.x0, seg.y0, seg.x1, seg.y1],
                        }
                    )
                    seg_body = LineSegment(
                        x0=seg.x0,
                        y0=seg.y0,
                        x1=seg.x1,
                        y1=seg.y1,
                        font_size=seg.font_size,
                        is_bold=seg.is_bold,
                        is_italic=seg.is_italic,
                        is_rotated=seg.is_rotated,
                        text=m_abs.group(2),
                        raw_text=m_abs.group(2),
                    )
                    para_buf.append(seg_body)
                    continue

                current_section = seg.text
                # Merge adjacent same-y small-caps heading fragments (e.g. "II. EA WORKING P" + "RINCIPLE")
                if (
                    sections
                    and sections[-1]["pdf_page"] == pdf_page
                    and abs(sections[-1]["bbox"][1] - seg.y0) <= 3.5
                    and (
                        gutter_x is None
                        or (sections[-1]["bbox"][0] < gutter_x and seg.x0 < gutter_x)
                        or (sections[-1]["bbox"][0] >= gutter_x and seg.x0 >= gutter_x)
                    )
                ):
                    merged_title = sections[-1]["title"] + seg.text
                    sections[-1]["title"] = merged_title
                    sections[-1]["bbox"][2] = max(sections[-1]["bbox"][2], seg.x1)
                    current_section = merged_title
                    continue

                if re.match(r"^(?:\d+\.?\s*)?(?:References|REFERENCES|参考文献)\b", current_section):
                    in_references = True
                elif in_references and POST_REF_HEADING_RE.match(current_section):
                    in_references = False
                sections.append(
                    {
                        "id": f"SEC-{len(sections)+1:03d}",
                        "title": current_section,
                        "pdf_page": pdf_page,
                        "printed_page": printed_page,
                        "font_size": seg.font_size,
                        "bbox": [seg.x0, seg.y0, seg.x1, seg.y1],
                    }
                )
            elif cls == "equation" and not is_cover:
                m_eq = EQ_NUM_RE.search(seg.text)
                eq_num = m_eq.group(1) if m_eq else ""
                eq_text = seg.text
                eq_raw = seg.raw_text
                has_degraded_2d = seg.pua_replaced > 0 or bool(seg.unmapped_pua) or "{" in seg.text
                siblings: list[LineSegment] = []
                # If equation number "(1)" sits in its own right-aligned segment, pull sibling math segments at same y
                if eq_text.strip() == f"({eq_num})":
                    siblings = [
                        s
                        for s in ordered
                        if s is not seg
                        and id(s) not in consumed_seg_ids
                        and abs(s.y0 - seg.y0) <= 6.5
                        and len(s.text) <= 65
                        and not re.search(r"\b[a-z]{5,}\s+[a-z]{4,}\s+[a-z]{4,}\b", s.text)
                        and (
                            gutter_x is None
                            or (seg.x0 < gutter_x and s.x0 < gutter_x)
                            or (seg.x0 >= gutter_x and s.x0 >= gutter_x)
                        )
                    ]
                    if siblings:
                        siblings.sort(key=lambda s: (round(s.y0, 1), s.x0))
                        sibling_ids = {id(s) for s in siblings}
                        para_buf = [x for x in para_buf if id(x) not in sibling_ids]
                        eq_text = " ".join(s.text for s in siblings) + " " + eq_text
                        eq_raw = " ".join(s.raw_text for s in siblings) + " " + eq_raw
                        has_degraded_2d = has_degraded_2d or any(
                            s.pua_replaced > 0 or bool(s.unmapped_pua) or "{" in s.text for s in siblings
                        )
                        for s in siblings:
                            consumed_seg_ids.add(id(s))
                _flush_para()
                eq_bbox_segs = [*siblings, seg] if siblings else [seg]
                equations.append(
                    {
                        "id": f"EQ-{len(equations)+1:03d}",
                        "equation_number": eq_num,
                        "pdf_page": pdf_page,
                        "printed_page": printed_page,
                        "section": current_section,
                        "bbox": [
                            round(min(s.x0 for s in eq_bbox_segs), 1),
                            round(min(s.y0 for s in eq_bbox_segs), 1),
                            round(max(s.x1 for s in eq_bbox_segs), 1),
                            round(max(s.y1 for s in eq_bbox_segs), 1),
                        ],
                        "text": eq_text,
                        "raw_text": eq_raw,
                        "layout_fidelity": "degraded_2d_linearized" if has_degraded_2d else "linear_text",
                    }
                )
            else:
                # Merge wrapped second line of a bold/large section heading instead of creating a 2-word orphan paragraph
                if (
                    not para_buf
                    and not in_references
                    and not is_cover
                    and sections
                    and sections[-1]["pdf_page"] == pdf_page
                    and abs(seg.y0 - sections[-1]["bbox"][3]) <= seg.font_size * 1.6
                    and abs(seg.font_size - sections[-1]["font_size"]) <= 0.6
                    and (seg.is_bold or seg.font_size >= body_fs * 1.08)
                    and len(seg.text) <= 55
                    and not seg.text.endswith((".", "!", "?", "。"))
                    and not sections[-1]["title"].endswith((".", "!", "?", "。"))
                    and sections[-1]["title"].lower() not in {"abstract", "keywords", "regular paper", "article"}
                ):
                    sections[-1]["title"] = (sections[-1]["title"] + " " + seg.text).strip()
                    sections[-1]["bbox"][2] = max(sections[-1]["bbox"][2], seg.x1)
                    sections[-1]["bbox"][3] = max(sections[-1]["bbox"][3], seg.y1)
                    current_section = sections[-1]["title"]
                    continue
                if in_references and REF_START_RE.match(seg.text):
                    _flush_para()
                elif para_buf:
                    prev = para_buf[-1]
                    dy = seg.y0 - prev.y1
                    col_jump = gutter_x is not None and (
                        (prev.x0 < gutter_x <= seg.x0) or (seg.x0 < gutter_x <= prev.x0)
                    )
                    # Guard against pypdf T* double-scaled y jumps when continuing mid-sentence at same x0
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
        pages_summary.append(
            {
                "pdf_page": pdf_page,
                "printed_page": printed_page,
                "is_cover_or_terms_page": is_cover,
                "layout": layout_kind,
                "gutter_x": gutter_x,
                "line_count": len(ordered),
                "image_count": len(img_boxes),
            }
        )

    if repair_totals["unmapped_pua"]:
        boundaries.append(
            {
                "kind": "unmapped_pua_glyphs",
                "severity": "medium",
                "unmapped_codepoints": repair_totals["unmapped_pua"],
                "detail": "Private Use Area glyphs without exact Unicode mapping remain in text.",
            }
        )
    if repair_totals["kerning_flagged_lines"] > 0:
        boundaries.append(
            {
                "kind": "kerning_split_lines",
                "severity": "low",
                "count": repair_totals["kerning_flagged_lines"],
                "detail": "Some spans had PDF kerning space artifacts; conservative repair applied and flagged.",
            }
        )

    # Extract title from largest-font front-matter headings on first non-cover page
    first_content_page = next(
        (pm["pdf_page"] for pm in page_map if not pm["is_cover_or_terms_page"]), 1
    )
    front_secs = [
        s for s in sections
        if s["pdf_page"] == first_content_page
        and not re.match(r"^(?:Abstract|ABSTRACT|Introduction|I\.\s|1\.\s)", s["title"])
    ]
    if front_secs:
        max_fs = max(s["font_size"] for s in front_secs)
        title = " ".join(s["title"] for s in front_secs if s["font_size"] >= max_fs * 0.88)
    else:
        title = ""
    if not title:
        for p in paragraphs[:5]:
            if not p.get("is_cover") and len(p["text"]) > 15:
                title = p["text"][:180]
                break

    abstract_text = ""
    for p in paragraphs:
        if not p.get("is_cover") and (p["section"].lower().startswith("abstract") or p["text"].startswith("Abstract")):
            abstract_text = p["text"]
            break

    doi_match = None
    for p in paragraphs[:15]:
        m_doi = re.search(r"10\.\d{4,9}/[-._;()/:A-Za-z0-9]+", p["text"])
        if m_doi:
            doi_match = m_doi.group(0).rstrip(".")
            break

    tables = _stitch_continued_tables(tables)

    # Strip internal HTML span helper before JSON output so schema remains clean & compact
    for tab in tables:
        tab.pop("cell_spans", None)

    no_extracted_content = not (paragraphs or tables or equations or figures or references or sections)
    if no_extracted_content:
        boundaries.append(
            {
                "kind": "empty_or_no_extractable_content",
                "severity": "high",
                "detail": "No text blocks, tables, equations, figures, or references could be extracted from any page.",
            }
        )

    has_high_blocker = (bool(scanned_pages) and len(scanned_pages) == len(page_dims)) or no_extracted_content
    has_partial = any(b.get("severity") in {"high", "medium"} for b in boundaries)
    status = "failed" if has_high_blocker and not paragraphs else ("partial" if has_partial else "completed")

    if fitz_doc is not None:
        try:
            fitz_doc.close()
        except Exception:
            pass

    return {
        "source_file": pdf_path.name,
        "source_sha256": source_sha256,
        "source_size_bytes": source_size_bytes,
        "backend": backend,
        "status": status,
        "page_count": len(page_dims),
        "body_font_size_pt": round(body_fs, 2),
        "encryption": encryption_info,
        "metadata": {
            "title": title,
            "doi": doi_match,
            "abstract": abstract_text,
        },
        "page_map": page_map,
        "pages": pages_summary,
        "sections": sections,
        "paragraphs": paragraphs,
        "tables": tables,
        "equations": equations,
        "figures": figures,
        "references": references,
        "visual_crops": visual_crops,
        "repair_stats": repair_totals,
        "boundaries_and_uncertainty": boundaries,
    }


def render_markdown(doc: dict[str, Any]) -> str:
    """Render parsed_document.json into an auditable Markdown document with page anchors."""
    lines: list[str] = []
    lines.append(f"# Parsed PDF Document: `{doc.get('source_file', 'unknown')}`\n")
    lines.append(f"- **Run Status**: `{doc.get('status')}` | **Backend**: `{doc.get('backend')}` | **Pages**: `{doc.get('page_count', 0)}`")
    meta = doc.get("metadata", {})
    if meta.get("title"):
        lines.append(f"- **Detected Title**: {meta['title']}")
    if meta.get("doi"):
        lines.append(f"- **DOI**: `{meta['doi']}`")

    stats = doc.get("repair_stats", {})
    lines.append(
        f"- **Repair Stats**: de-hyphenations=`{stats.get('dehyphenations', 0)}`, "
        f"PUA symbols recovered=`{stats.get('pua_replaced', 0)}`, "
        f"sub/superscripts=`{stats.get('sub_super_reconstructed', 0)}`, "
        f"headers/footers isolated=`{stats.get('headers_footers_filtered', 0)}`\n"
    )

    boundaries = doc.get("boundaries_and_uncertainty", [])
    if boundaries:
        lines.append("## Extraction Boundaries & Uncertainties\n")
        for b in boundaries:
            lines.append(f"- **[{b.get('severity', 'info').upper()}] `{b.get('kind')}`** (page `{b.get('pdf_page', '-')}`): {b.get('detail', '')}")
        lines.append("")

    if doc.get("sections"):
        lines.append("## Section Outline\n")
        for s in doc["sections"]:
            pp = f" | paper p.{s['printed_page']}" if s.get("printed_page") else ""
            lines.append(f"- `{s['id']}` [p.{s['pdf_page']}{pp}] {s['title']}")
        lines.append("")

    if doc.get("tables"):
        lines.append("## Extracted & Flagged Tables\n")
        for tab in doc["tables"]:
            pp = f" | paper p.{tab['printed_page']}" if tab.get("printed_page") else ""
            cont = f" (continued across pages {tab['continued_pages']})" if tab.get("is_continued_table") else ""
            lines.append(f"### {tab['id']} [p.{tab['pdf_page']}{pp}] — `{tab['extraction_status']}`{cont}\n")
            lines.append(f"**Caption**: {tab['caption']}\n")
            if tab.get("rows"):
                ncols = max(len(r) for r in tab["rows"])
                header = tab["rows"][0]
                lines.append("| " + " | ".join(header) + " |")
                lines.append("| " + " | ".join(["---"] * ncols) + " |")
                for row in tab["rows"][1:]:
                    lines.append("| " + " | ".join(row) + " |")
                lines.append("")
                if tab.get("merged_cells") and tab.get("html"):
                    lines.append("<details><summary>Structure-Preserving HTML (Merged Cells / Colspan)</summary>\n\n" + tab["html"] + "\n\n</details>\n")
            elif tab.get("ocr_raw_text"):
                lines.append("```text\n" + tab["ocr_raw_text"] + "\n```\n")
            else:
                crop_note = f" Visual crop saved: `{tab['visual_crop_png']}`." if tab.get("visual_crop_png") else ""
                lines.append(f"> **[UNPARSED NON-TEXT TABLE]**: Table body is rendered as raster image or vector curves; not fabricated.{crop_note}\n")

    if doc.get("equations"):
        lines.append("## Numbered Equations\n")
        for eq in doc["equations"]:
            pp = f" | paper p.{eq['printed_page']}" if eq.get("printed_page") else ""
            lines.append(f"- **{eq['id']} (`({eq['equation_number']})`)** [p.{eq['pdf_page']}{pp}, `{eq['layout_fidelity']}`]: `{eq['text']}`")
        lines.append("")

    lines.append("## Reading-Order Content\n")
    last_sec = None
    for p in doc.get("paragraphs", []):
        if p.get("is_cover"):
            continue
        if p["section"] != last_sec:
            lines.append(f"\n### {p['section']}\n")
            last_sec = p["section"]
        pp = f" | paper p.{p['printed_page']}" if p.get("printed_page") else ""
        warn = " `[KERNING_CHECK]`" if p.get("kerning_warning") else ""
        lines.append(f"[{p['id']} | p.{p['pdf_page']}{pp}]{warn} {p['text']}\n")

    if doc.get("references"):
        lines.append(f"\n## References ({len(doc['references'])} entries)\n")
        for ref in doc["references"]:
            pp = f" | paper p.{ref['printed_page']}" if ref.get("printed_page") else ""
            lines.append(f"- [{ref['id']} | p.{ref['pdf_page']}{pp}] {ref['text']}")

    return "\n".join(lines).strip() + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(description="Parse a scientific PDF into structured JSON and Markdown.")
    parser.add_argument("--pdf", required=True, help="Path to input PDF file.")
    parser.add_argument("--out-json", required=True, help="Output path for parsed_document.json.")
    parser.add_argument("--out-md", default=None, help="Optional output path for parsed_document.md.")
    parser.add_argument("--password", default="", help="Optional decryption password.")
    parser.add_argument("--ocr", action="store_true", help="Attempt OCR via fitz/pdftoppm+tesseract on scanned pages / image tables.")
    parser.add_argument("--ocr-auto", action="store_true", help="Auto-enable OCR when tesseract is installed in environment.")
    parser.add_argument("--crop-dir", default=None, help="Optional directory to save high-DPI PNG crops of non-text tables/scanned regions.")
    args = parser.parse_args()

    import shutil
    use_ocr = bool(args.ocr or (args.ocr_auto and shutil.which("tesseract")))
    crop_path = Path(args.crop_dir) if args.crop_dir else None
    out_json = Path(args.out_json)
    out_md = Path(args.out_md) if args.out_md else None
    assert_safe_io_paths([Path(args.pdf)], [out_json, out_md])

    doc = parse_pdf(Path(args.pdf), password=args.password, enable_ocr=use_ocr, crop_dir=crop_path)
    dump_strict_json(out_json, doc)

    if out_md is not None:
        dump_text_atomic(out_md, render_markdown(doc))

    print(
        json.dumps(
            {
                "source_file": doc.get("source_file"),
                "backend": doc.get("backend"),
                "status": doc.get("status"),
                "page_count": doc.get("page_count", 0),
                "sections": len(doc.get("sections", [])),
                "paragraphs": len(doc.get("paragraphs", [])),
                "tables": len(doc.get("tables", [])),
                "equations": len(doc.get("equations", [])),
                "figures": len(doc.get("figures", [])),
                "references": len(doc.get("references", [])),
                "boundaries": len(doc.get("boundaries_and_uncertainty", [])),
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
