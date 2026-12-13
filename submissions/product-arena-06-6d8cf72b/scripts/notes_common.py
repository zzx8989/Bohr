#!/usr/bin/env python3
"""Shared Single Source of Truth (SSOT) helpers for structured-literature-notes."""

from __future__ import annotations

import sys

sys.dont_write_bytecode = True

import json
import math
import os
import re
import tempfile
from pathlib import Path
from typing import Any

ALLOWED_VERIFICATION_STATUSES = ("machine_verified", "needs_manual_check", "not_reported")

VERIFICATION_STATUS_ALIASES: dict[str, str] = {
    "manual": "needs_manual_check",
    "manual_check": "needs_manual_check",
    "needs_check": "needs_manual_check",
    "uncertain": "needs_manual_check",
    "ambiguous": "needs_manual_check",
    "unreported": "not_reported",
    "unreported_in_source": "not_reported",
    "missing": "not_reported",
    "na": "not_reported",
    "n/a": "not_reported",
}

UNIT_TYPE_ALIAS_MAP: dict[str, str] = {
    "concept": "concept",
    "term": "concept",
    "definition": "concept",
    "variable": "variable",
    "parameter": "variable",
    "metric": "metric",
    "method": "method",
    "model": "method",
    "algorithm": "method",
    "finding": "finding",
    "result": "finding",
    "conclusion": "finding",
    "claim": "finding",
    "limitation": "limitation",
    "boundary": "limitation",
    "failure": "limitation",
    "dataset": "dataset",
    "material": "material",
    "specimen": "material",
}


class NotesDataError(Exception):
    """Structured error raised on invalid JSON, encoding, or schema inputs."""

    def __init__(self, code: str, message: str, source: str = "<input>") -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.source = source

    def to_dict(self) -> dict[str, str]:
        return {"code": self.code, "source": self.source, "message": self.message}


def _reject_nonfinite(token: str) -> Any:
    raise ValueError(f"Non-finite JSON constant '{token}' is not allowed.")


def strict_json_loads(raw_text: str, *, source: str = "<input>") -> Any:
    """Parse JSON while strictly rejecting NaN/Infinity and malformed syntax."""
    try:
        return json.loads(raw_text, parse_constant=_reject_nonfinite)
    except (json.JSONDecodeError, ValueError) as exc:
        raise NotesDataError("INVALID_JSON", f"Invalid JSON in {source}: {exc}", source=source) from exc


def strict_json_read(path: str | Path, *, source: str | None = None) -> Any:
    """Read and strictly decode a UTF-8/UTF-8-SIG JSON file."""
    p = Path(path)
    src = source or p.as_posix()
    if not p.exists():
        raise NotesDataError("FILE_NOT_FOUND", f"JSON file not found: {src}", source=src)
    try:
        raw_bytes = p.read_bytes()
    except OSError as exc:
        raise NotesDataError("IO_READ_ERROR", f"Cannot read {src}: {exc}", source=src) from exc
    if not raw_bytes.strip():
        raise NotesDataError("EMPTY_JSON", f"JSON file is empty: {src}", source=src)
    try:
        text = raw_bytes.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise NotesDataError("INVALID_ENCODING", f"Non-UTF-8 bytes in {src}: {exc}", source=src) from exc
    return strict_json_loads(text, source=src)


def strict_json_dumps(obj: Any, *, indent: int | None = 2) -> str:
    """Serialize JSON strictly rejecting NaN/Infinity."""
    return json.dumps(obj, ensure_ascii=False, indent=indent, allow_nan=False)


def read_text_loss_checked(path: Path) -> tuple[str, int]:
    """Read UTF-8-SIG text and report count of U+FFFD replacement characters if bytes were invalid."""
    raw_bytes = path.read_bytes()
    try:
        return raw_bytes.decode("utf-8-sig"), 0
    except UnicodeDecodeError:
        text = raw_bytes.decode("utf-8-sig", errors="replace")
        return text, text.count("\ufffd")


def atomic_write_bytes(path: Path, data: bytes) -> None:
    """Atomically write bytes via a sibling temporary file + os.replace."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".stage", dir=str(path.parent))
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp_path, path)
    except Exception:
        try:
            if tmp_path.exists():
                tmp_path.unlink()
        except OSError:
            pass
        raise


def atomic_write_text(path: Path, text: str) -> None:
    """Atomically write UTF-8 text with LF newlines."""
    atomic_write_bytes(path, text.encode("utf-8"))


def require_dict(val: Any, name: str, *, source: str = "<input>") -> dict[str, Any]:
    if not isinstance(val, dict):
        raise NotesDataError(
            "INVALID_ROOT_TYPE",
            f"Expected JSON object for '{name}', got {type(val).__name__}.",
            source=source,
        )
    return val


def norm_key(s: str) -> str:
    """Normalize a term across all Unicode scripts (Latin, CJK, Cyrillic, Greek, etc.)."""
    return "".join(ch for ch in (s or "").lower() if ch.isalnum())


def normalize_ver_status(raw: Any, *, default_when_empty: str = "machine_verified") -> str:
    """Normalize known status aliases while preserving unknown non-empty statuses for strict audit rejection."""
    if raw is None:
        return default_when_empty
    text = str(raw).strip()
    if not text:
        return default_when_empty
    low = text.lower()
    if low in ALLOWED_VERIFICATION_STATUSES:
        return low
    if low in VERIFICATION_STATUS_ALIASES:
        return VERIFICATION_STATUS_ALIASES[low]
    return text


def normalize_unit_type(raw: Any) -> str:
    s = str(raw or "").strip().lower().replace("-", "_").replace(" ", "_")
    return UNIT_TYPE_ALIAS_MAP.get(s, s or "finding")


def normalize_str_list(raw: Any) -> list[str]:
    if isinstance(raw, str):
        return [x.strip() for x in raw.split(",") if x.strip()]
    if isinstance(raw, list):
        return [str(x).strip() for x in raw if x is not None and str(x).strip()]
    return []


# ---------------------------------------------------------------------------
# Scientific Number, Unit & Comparator Grounding SSOT
# ---------------------------------------------------------------------------

STRUCTURAL_POINTER_RE = re.compile(
    r"(?:"
    r"\b(?:Section|Sections|Sec\.?|Fig\.?|Figures?|Table|Tables|Tab\.?|Eq\.?|Eqs\.?|Equation|Equations|Appendix|Ref\.?|Refs\.?|p\.|pp\.|pdf\s+p\.)\s*\(?[S]?\d+(?:[.\-]\d+)*[a-zA-Z]?\)?|"
    r"\b(?:DOC\d+:)?(?:P|SEC|FIG|TAB|KU)-\d+\b|"
    r"\bL\d+(?:-L\d+)?\b|"
    r"(?:第\s*\d+(?:\.\d+)*\s*[章节]|(?:图|表|公式|式)\s*\(?\d+(?:[.\-]\d+)*[a-zA-Z]?\)?)"
    r")",
    re.IGNORECASE,
)

NUMBER_TOKEN_RE = re.compile(
    r"(?<![A-Za-z0-9_])[-−+]?\d+(?:,\d{3})*(?:\.\d+)?(?:[eE][-+]?\d+)?(?![0-9.])"
)

# Longest-first unit tokens; case-sensitive where SI prefixes differ (e.g., MPa vs mPa, kV vs mV).
_SYMBOL_UNITS = r"°C|℃|degC|°c|°F|℉|degF|%|percent|°"
_COMPOUND_UNITS = r"mm/s|cm/s|m/s|km/h|N/cm\^?2|N/cm²|W/kg|J/g|body\s+lengths?(?:\s*/\s*s|\s+per\s+second)?"
_MULTI_ALPHA_UNITS = (
    r"kPa|MPa|GPa|mPa|Pa|kV|mV|uV|μV|µV|kHz|MHz|GHz|Hz|mm|cm|um|μm|µm|nm|km|"
    r"kg|mg|ug|μg|µg|ms|us|μs|µs|sec|secs|seconds|second|min|hrs|hr|"
    r"kN|mN|uN|μN|µN|kW|mW|uW|μW|µW|MW|GW|kA|mA|uA|μA|µA|"
    r"kJ|MJ|eV|keV|MeV|pF|nF|uF|μF|µF|MΩ|kΩ|Mohm|kohm|ohm|dB|rpm|rad|"
    r"mL|uL|μL|µL|mM|uM|μM|µM|mol|Ω"
)
_SINGLE_ALPHA_UNITS = r"[VsAmghNWJKLF]"

UNIT_FOLLOW_RE = re.compile(
    rf"^(?:(?:\s*({_SYMBOL_UNITS}))|(?:\s+({_COMPOUND_UNITS}|{_MULTI_ALPHA_UNITS}|{_SINGLE_ALPHA_UNITS}))|(\s*{_MULTI_ALPHA_UNITS}))(?![A-Za-z_])"
)

CANONICAL_UNIT_ALIASES: dict[str, str] = {
    "℃": "°C",
    "degC": "°C",
    "°c": "°C",
    "℉": "°F",
    "degF": "°F",
    "μm": "um",
    "µm": "um",
    "μs": "us",
    "µs": "us",
    "μA": "uA",
    "µA": "uA",
    "μV": "uV",
    "µV": "uV",
    "μN": "uN",
    "µN": "uN",
    "μW": "uW",
    "µW": "uW",
    "μF": "uF",
    "µF": "uF",
    "μM": "uM",
    "µM": "uM",
    "μL": "uL",
    "µL": "uL",
    "μg": "ug",
    "µg": "ug",
    "sec": "s",
    "secs": "s",
    "second": "s",
    "seconds": "s",
    "hr": "h",
    "hrs": "h",
    "percent": "%",
    "Ω": "ohm",
    "kΩ": "kohm",
    "MΩ": "Mohm",
    "°": "deg",
}

_CONNECTOR_BEFORE_NUM_RE = re.compile(
    r"^\s*(?:to|and|or|vs\.?|versus|±|\+/-|–|—|-|~|,)\s*$",
    re.IGNORECASE,
)

_GT_COMP_RE = re.compile(
    r"(?:>=|≥|>|\babove\b|\bover\b|\bexceed(?:s|ing)?\b|\bgreater\s+than\b|\bmore\s+than\b|\bat\s+least\b|高于|大于|超过|不少于|不低于)\s*$",
    re.IGNORECASE,
)
_LT_COMP_RE = re.compile(
    r"(?:<=|≤|<|\bbelow\b|\bunder\b|\bless\s+than\b|\bfewer\s+than\b|\bat\s+most\b|低于|小于|不超过|少于)\s*$",
    re.IGNORECASE,
)


def normalize_number_token(raw: str) -> str | None:
    cleaned = (raw or "").replace(",", "").replace("−", "-").lstrip("+")
    try:
        val = float(cleaned)
    except ValueError:
        return None
    if not math.isfinite(val):
        return None
    if val == 0.0:
        return "0"
    if val.is_integer() and abs(val) < 1e15:
        return str(int(val))
    return f"{val:g}"


def canonicalize_unit(raw_unit: str | None) -> str | None:
    if not raw_unit:
        return None
    u = re.sub(r"\s+", " ", raw_unit.strip())
    return CANONICAL_UNIT_ALIASES.get(u, u)


def extract_numbers(text: str, strip_structural: bool = False) -> set[str]:
    target = STRUCTURAL_POINTER_RE.sub(" ", text or "") if strip_structural else (text or "")
    out: set[str] = set()
    for m in NUMBER_TOKEN_RE.finditer(target):
        norm = normalize_number_token(m.group(0))
        if norm is not None:
            out.add(norm)
    return out


def extract_numeric_mentions(text: str, strip_structural: bool = True) -> list[tuple[str, str | None, str | None]]:
    """Extract (normalized_number, canonical_unit_or_None, comparator_or_None) tuples with shared-unit propagation."""
    target = STRUCTURAL_POINTER_RE.sub(" ", text or "") if strip_structural else (text or "")
    matches = list(NUMBER_TOKEN_RE.finditer(target))
    if not matches:
        return []

    raw_items: list[dict[str, Any]] = []
    for idx, m in enumerate(matches):
        norm = normalize_number_token(m.group(0))
        if norm is None:
            continue
        after_end = matches[idx + 1].start() if idx + 1 < len(matches) else len(target)
        tail = target[m.end() : after_end]
        um = UNIT_FOLLOW_RE.match(tail)
        raw_unit = next((g for g in um.groups() if g), None) if um else None
        unit = canonicalize_unit(raw_unit)

        clause_start = max(
            target.rfind(".", 0, m.start()),
            target.rfind(",", 0, m.start()),
            target.rfind(";", 0, m.start()),
            target.rfind("。", 0, m.start()),
            target.rfind("，", 0, m.start()),
            target.rfind("；", 0, m.start()),
            m.start() - 24,
        )
        prefix = target[max(0, clause_start + 1) : m.start()]
        # If connector like "to"/"from" sits right before number, do not inherit an unrelated prefix comparator.
        if re.search(r"(?:\bfrom\b|\bto\b|\band\b|\bvs\.?\b)\s*$", prefix, re.IGNORECASE):
            comp = None
        elif _GT_COMP_RE.search(prefix):
            comp = "gt"
        elif _LT_COMP_RE.search(prefix):
            comp = "lt"
        else:
            comp = None

        raw_items.append(
            {
                "num": norm,
                "unit": unit,
                "comp": comp,
                "start": m.start(),
                "end": m.end(),
            }
        )

    # Propagate trailing unit across tight range/conjunction lists (e.g., "15.8 and 11.4 kPa", "1.95 to 0.18 s")
    for idx in range(len(raw_items) - 2, -1, -1):
        cur = raw_items[idx]
        nxt = raw_items[idx + 1]
        if cur["unit"] is None and nxt["unit"] is not None:
            between = target[cur["end"] : nxt["start"]]
            if _CONNECTOR_BEFORE_NUM_RE.match(between):
                cur["unit"] = nxt["unit"]

    return [(it["num"], it["unit"], it["comp"]) for it in raw_items]


def build_anchor_locator_map(skeletons: dict[str, Any] | list[dict[str, Any]] | None) -> dict[str, str]:
    """Map canonical/qualified anchor IDs to human-readable locators across 1 or more skeletons."""
    loc_map: dict[str, str] = {}
    if not skeletons:
        return loc_map
    skel_list = [skeletons] if isinstance(skeletons, dict) else list(skeletons)
    multi = len(skel_list) > 1
    for idx, skel in enumerate(skel_list, start=1):
        if not isinstance(skel, dict):
            continue
        doc_tag = f"DOC{idx}"
        fname = str(skel.get("source_file") or doc_tag)
        for coll_key, id_key in (("paragraphs", "anchor_id"), ("sections", "section_id"), ("figures_and_tables", "anchor_id")):
            for item in skel.get(coll_key) or []:
                if not isinstance(item, dict):
                    continue
                aid = item.get(id_key)
                loc = item.get("locator")
                if aid and loc:
                    loc_s = str(loc)
                    if multi:
                        loc_map[f"{doc_tag}:{aid}"] = f"{fname} {loc_s}"
                        loc_map[f"{fname}::{aid}"] = f"{fname} {loc_s}"
                    else:
                        loc_map[str(aid)] = loc_s
                        loc_map[f"{doc_tag}:{aid}"] = loc_s
                        loc_map[f"{fname}::{aid}"] = loc_s
    return loc_map


def build_anchor_lookup(
    skeletons: dict[str, Any] | list[dict[str, Any]],
) -> tuple[dict[str, set[str]], dict[str, str], dict[str, set[tuple[str, str]]], dict[str, dict[tuple[str, str | None], set[str]]]]:
    """Build anchor lookup indices for numbers, (number, unit) pairs, and comparators across 1..N skeletons."""
    skel_list = [skeletons] if isinstance(skeletons, dict) else list(skeletons)
    multi = len(skel_list) > 1

    anchor_nums: dict[str, set[str]] = {}
    anchor_units: dict[str, set[tuple[str, str]]] = {}
    anchor_comps: dict[str, dict[tuple[str, str | None], set[str]]] = {}
    alias_to_canon: dict[str, str] = {}
    ambiguous_unqualified: set[str] = set()

    def _reg_alias(alias: str, canon: str) -> None:
        if not alias:
            return
        if not multi:
            alias_to_canon[alias] = canon
            return
        if alias in ambiguous_unqualified:
            return
        if alias in alias_to_canon and alias_to_canon[alias] != canon:
            del alias_to_canon[alias]
            ambiguous_unqualified.add(alias)
        else:
            alias_to_canon[alias] = canon

    def _absorb_text(canon: str, text: str, *, strip_structural: bool = True) -> None:
        nums = anchor_nums.setdefault(canon, set())
        units = anchor_units.setdefault(canon, set())
        comps = anchor_comps.setdefault(canon, {})
        for num, unit, comp in extract_numeric_mentions(text, strip_structural=strip_structural):
            nums.add(num)
            if unit is not None:
                units.add((num, unit))
            if comp is not None:
                comps.setdefault((num, unit), set()).add(comp)
                comps.setdefault((num, None), set()).add(comp)

    for idx, skel in enumerate(skel_list, start=1):
        if not isinstance(skel, dict):
            continue
        doc_tag = f"DOC{idx}"
        fname = str(skel.get("source_file") or doc_tag)

        def _qual(raw_id: str) -> str:
            return f"{doc_tag}:{raw_id}" if multi else raw_id

        for p in skel.get("paragraphs") or []:
            if not isinstance(p, dict):
                continue
            aid = p.get("anchor_id")
            if aid:
                canon = _qual(str(aid))
                anchor_nums.setdefault(canon, set())
                anchor_units.setdefault(canon, set())
                anchor_comps.setdefault(canon, {})
                ptxt = p.get("text")
                if ptxt:
                    _absorb_text(canon, str(ptxt), strip_structural=True)
                else:
                    for x in p.get("numbers_in_text") or []:
                        n = normalize_number_token(str(x))
                        if n is not None:
                            anchor_nums[canon].add(n)
                alias_to_canon[canon] = canon
                alias_to_canon[f"{doc_tag}:{aid}"] = canon
                alias_to_canon[f"{fname}::{aid}"] = canon
                if not multi:
                    alias_to_canon[str(aid)] = canon
            spid = p.get("source_paragraph_id")
            if spid:
                target = _qual(str(aid)) if aid else _qual(str(spid))
                alias_to_canon[f"{doc_tag}:{spid}"] = target
                alias_to_canon[f"{fname}::{spid}"] = target
                _reg_alias(str(spid), target)
                if not aid:
                    _absorb_text(target, str(p.get("text") or ""), strip_structural=True)

        for s in skel.get("sections") or []:
            if not isinstance(s, dict):
                continue
            sid = s.get("section_id")
            if not sid:
                continue
            canon = _qual(str(sid))
            alias_to_canon[canon] = canon
            alias_to_canon[f"{doc_tag}:{sid}"] = canon
            alias_to_canon[f"{fname}::{sid}"] = canon
            if not multi:
                alias_to_canon[str(sid)] = canon
            # Intentionally DO NOT pull numbers from section titles (e.g. "3. Results") into anchor_nums[sid].
            sec_nums = anchor_nums.setdefault(canon, set())
            sec_units = anchor_units.setdefault(canon, set())
            sec_comps = anchor_comps.setdefault(canon, {})
            for pid in s.get("paragraph_ids") or []:
                pcanon = _qual(str(pid))
                sec_nums |= anchor_nums.get(pcanon, set())
                sec_units |= anchor_units.get(pcanon, set())
                for ck, cv in anchor_comps.get(pcanon, {}).items():
                    sec_comps.setdefault(ck, set()).update(cv)

        for ft in skel.get("figures_and_tables") or []:
            if not isinstance(ft, dict):
                continue
            fid = ft.get("anchor_id")
            if not fid:
                continue
            canon = _qual(str(fid))
            anchor_nums.setdefault(canon, set())
            anchor_units.setdefault(canon, set())
            anchor_comps.setdefault(canon, {})
            _absorb_text(canon, str(ft.get("caption") or ""), strip_structural=True)
            for row in ft.get("rows") or []:
                row_txt = " ".join(str(c) for c in row) if isinstance(row, list) else str(row)
                _absorb_text(canon, row_txt, strip_structural=True)
            alias_to_canon[canon] = canon
            alias_to_canon[f"{doc_tag}:{fid}"] = canon
            alias_to_canon[f"{fname}::{fid}"] = canon
            if not multi:
                alias_to_canon[str(fid)] = canon
            for al in ft.get("aliases") or []:
                al_s = str(al)
                alias_to_canon[f"{doc_tag}:{al_s}"] = canon
                alias_to_canon[f"{fname}::{al_s}"] = canon
                _reg_alias(al_s, canon)

        v_idx = skel.get("valid_anchor_index") or {}
        for al, target in (v_idx.get("figure_and_table_aliases") or {}).items():
            t_canon = _qual(str(target))
            alias_to_canon[f"{doc_tag}:{al}"] = t_canon
            alias_to_canon[f"{fname}::{al}"] = t_canon
            _reg_alias(str(al), t_canon)
        for pid in v_idx.get("paragraph_anchors") or []:
            p_canon = _qual(str(pid))
            alias_to_canon.setdefault(p_canon, p_canon)
            alias_to_canon.setdefault(f"{doc_tag}:{pid}", p_canon)
            alias_to_canon.setdefault(f"{fname}::{pid}", p_canon)
            anchor_nums.setdefault(p_canon, set())
            anchor_units.setdefault(p_canon, set())
            anchor_comps.setdefault(p_canon, {})
        for sid in v_idx.get("section_anchors") or []:
            s_canon = _qual(str(sid))
            alias_to_canon.setdefault(s_canon, s_canon)
            alias_to_canon.setdefault(f"{doc_tag}:{sid}", s_canon)
            alias_to_canon.setdefault(f"{fname}::{sid}", s_canon)
            anchor_nums.setdefault(s_canon, set())
            anchor_units.setdefault(s_canon, set())
            anchor_comps.setdefault(s_canon, {})

    return anchor_nums, alias_to_canon, anchor_units, anchor_comps
