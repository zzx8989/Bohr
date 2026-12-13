#!/usr/bin/env python3
"""Single Source of Truth (SSOT) guards for strict JSON I/O, path safety, content digests,
status monotonicity, case-sensitive SI/compound unit lexicon, and recursive Harbor output contract validation.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
import tempfile
from pathlib import Path
from typing import Any

STATUS_RANK: dict[str, int] = {
    "failed": 1,
    "partial": 2,
    "completed": 3,
}

META_FILENAMES: frozenset[str] = frozenset(
    {
        "skill.md",
        "submission.md",
        "task.md",
        "challenge.json",
        "config.json",
        "case.json",
        "result.json",
        "translation_audit.json",
        "translation_audit.md",
        "translation_pack.json",
        "bilingual_segments.json",
        "bilingual_translation.md",
        "translated_manuscript.md",
        "glossary_candidates.json",
        "segments.json",
        "github_url.txt",
    }
)

# Unified case-sensitive SI & scientific unit table (shared by extraction AND verification).
# Keys are exact-case Latin/Unicode symbols -> ((exact-case ASCII/symbol aliases), (Chinese equivalents)).
SI_UNIT_SPEC: dict[str, tuple[tuple[str, ...], tuple[str, ...]]] = {
    # Compound units (must precede simple atoms when compiled into regex)
    "kV/mm": (("kV/mm",), ()),
    "V/μm": (("V/μm", "V/µm", "V/um"), ()),
    "V/µm": (("V/µm", "V/μm", "V/um"), ()),
    "V/um": (("V/um", "V/μm", "V/µm"), ()),
    "V/m": (("V/m",), ()),
    "N/cm^2": (("N/cm^2", "N/cm²"), ()),
    "N/cm²": (("N/cm²", "N/cm^2"), ()),
    "mN/cm²": (("mN/cm²", "mN/cm^2"), ()),
    "mN/cm^2": (("mN/cm^2", "mN/cm²"), ()),
    "N/m²": (("N/m²", "N/m^2"), ()),
    "N/m^2": (("N/m^2", "N/m²"), ()),
    "mm/s": (("mm/s",), ()),
    "cm/s": (("cm/s",), ()),
    "m/s²": (("m/s²", "m/s^2"), ()),
    "m/s^2": (("m/s^2", "m/s²"), ()),
    "m/s": (("m/s",), ()),
    "rad/s": (("rad/s",), ()),
    "mol/L": (("mol/L", "mol/l"), ()),
    "Ω·cm": (("Ω·cm", "ω·cm"), ()),
    "wt%": (("wt%", "wt％"), ("质量百分比", "质量分数")),
    "vol%": (("vol%", "vol％"), ("体积百分比", "体积分数")),
    # Simple units
    "kV": (("kV",), ("千伏",)),
    "MV": (("MV",), ("兆伏",)),
    "mV": (("mV",), ("毫伏",)),
    "V": (("V",), ("伏特", "伏")),
    "mA": (("mA",), ("毫安",)),
    "MA": (("MA",), ("兆安",)),
    "μA": (("μA", "µA", "uA"), ("微安",)),
    "µA": (("µA", "μA", "uA"), ("微安",)),
    "uA": (("uA", "μA", "µA"), ("微安",)),
    "A": (("A",), ("安培", "安")),
    "GW": (("GW",), ("吉瓦",)),
    "MW": (("MW",), ("兆瓦",)),
    "kW": (("kW",), ("千瓦",)),
    "mW": (("mW",), ("毫瓦",)),
    "W": (("W",), ("瓦特", "瓦")),
    "GHz": (("GHz",), ("吉赫",)),
    "MHz": (("MHz",), ("兆赫",)),
    "kHz": (("kHz",), ("千赫",)),
    "Hz": (("Hz",), ("赫兹", "赫")),
    "nm": (("nm",), ("纳米",)),
    "μm": (("μm", "µm", "um"), ("微米",)),
    "µm": (("µm", "μm", "um"), ("微米",)),
    "um": (("um", "μm", "µm"), ("微米",)),
    "mm": (("mm",), ("毫米",)),
    "cm": (("cm",), ("厘米",)),
    "km": (("km",), ("千米", "公里")),
    "m": (("m",), ("米",)),
    "mg": (("mg",), ("毫克",)),
    "kg": (("kg",), ("千克", "公斤")),
    "g": (("g",), ("克",)),
    "μL": (("μL", "µL", "uL"), ("微升",)),
    "µL": (("µL", "μL", "uL"), ("微升",)),
    "uL": (("uL", "μL", "µL"), ("微升",)),
    "mL": (("mL", "ml"), ("毫升",)),
    "ml": (("ml", "mL"), ("毫升",)),
    "L": (("L",), ("升",)),
    "mN": (("mN",), ("毫牛",)),
    "kN": (("kN",), ("千牛",)),
    "MN": (("MN",), ("兆牛",)),
    "N": (("N",), ("牛顿", "牛")),
    "GPa": (("GPa",), ("吉帕",)),
    "MPa": (("MPa",), ("兆帕",)),
    "kPa": (("kPa",), ("千帕",)),
    "mPa": (("mPa",), ("毫帕",)),
    "Pa": (("Pa",), ("帕斯卡", "帕")),
    "μF": (("μF", "µF", "uF"), ("微法",)),
    "µF": (("µF", "μF", "uF"), ("微法",)),
    "uF": (("uF", "μF", "µF"), ("微法",)),
    "nF": (("nF",), ("纳法",)),
    "pF": (("pF",), ("皮法",)),
    "F": (("F",), ("法拉",)),
    "MΩ": (("MΩ", "Mω"), ("兆欧",)),
    "kΩ": (("kΩ", "kω"), ("千欧",)),
    "Ω": (("Ω", "ω"), ("欧姆", "欧")),
    "ω": (("ω", "Ω"), ("欧姆", "欧")),
    "°C": (("°C", "℃"), ("摄氏度",)),
    "℃": (("℃", "°C"), ("摄氏度",)),
    "K": (("K",), ("开尔文", "开")),
    "deg": (("deg", "°"), ("度",)),
    "°": (("°",), ("度",)),
    "%": (("%", "％"), ("百分之",)),
    "％": (("％", "%"), ("百分之",)),
    "RH": (("RH",), ("相对湿度",)),
    "rpm": (("rpm", "r/min"), ("转每分", "转/分")),
    "ms": (("ms",), ("毫秒",)),
    "μs": (("μs", "µs", "us"), ("微秒",)),
    "µs": (("µs", "μs", "us"), ("微秒",)),
    "us": (("us", "μs", "µs"), ("微秒",)),
    "ns": (("ns",), ("纳秒",)),
    "min": (("min",), ("分钟", "分")),
    "hr": (("hr", "h"), ("小时",)),
    "h": (("h",), ("小时",)),
    "s": (("s",), ("秒",)),
    "dB": (("dB",), ("分贝",)),
}

_SORTED_UNIT_ATOMS = sorted(SI_UNIT_SPEC.keys(), key=len, reverse=True)
UNIT_PATTERN_SSOT = "(?:" + "|".join(re.escape(k) for k in _SORTED_UNIT_ATOMS) + ")"

# Strictly forbid trailing exponent/superscript/slash/letters on right boundary so m/s never matches m/s² or m/s^2
_RIGHT_UNIT_BOUNDARY = r"(?![A-Za-z/0-9²³^·])"
UNIT_EXTRACT_RE = re.compile(
    rf"(?<![A-Za-z]){UNIT_PATTERN_SSOT}{_RIGHT_UNIT_BOUNDARY}"
)


def unit_match_pattern(unit_token: str) -> re.Pattern[str]:
    """Build a case-sensitive regex matching an exact unit (simple or compound) with strict exponent/denominator boundaries."""
    spec = SI_UNIT_SPEC.get(unit_token)
    if spec is None:
        # Fallback for dynamically detected compound units (e.g. a/b)
        return re.compile(rf"(?<![A-Za-z]){re.escape(unit_token)}{_RIGHT_UNIT_BOUNDARY}")
    ascii_alts, cn_alts = spec
    parts: list[str] = []
    for a in ascii_alts:
        if re.fullmatch(r"[A-Za-z]+", a):
            parts.append(rf"(?<![A-Za-z]){re.escape(a)}{_RIGHT_UNIT_BOUNDARY}")
        else:
            parts.append(rf"{re.escape(a)}{_RIGHT_UNIT_BOUNDARY}")
    for cn in cn_alts:
        parts.append(re.escape(cn))
    return re.compile("|".join(parts))


class ContractGuardError(ValueError):
    """Raised when an input, path boundary, or Harbor contract invariant is violated."""


def _reject_non_finite_constant(token: str) -> Any:
    raise ContractGuardError(f"Non-standard JSON constant '{token}' is not allowed.")


def _parse_finite_float(token: str) -> float:
    val = float(token)
    if not math.isfinite(val):
        raise ContractGuardError(f"Non-finite floating-point literal '{token}' is not allowed.")
    return val


def reject_symlink_chain(path: Path, *, label: str = "path") -> None:
    """Reject symlinks on the target path or any parent directory all the way to filesystem root."""
    cur = path
    visited: set[str] = set()
    while True:
        key = str(cur)
        if key in visited:
            raise ContractGuardError(f"Cyclic path detected for {label}: {path.as_posix()}")
        visited.add(key)
        try:
            if cur.is_symlink():
                raise ContractGuardError(f"Symlink is forbidden for {label}: {cur.as_posix()}")
        except OSError as exc:
            raise ContractGuardError(f"Cannot inspect {label} '{cur.as_posix()}': {exc}") from exc
        parent = cur.parent
        if parent == cur:
            break
        cur = parent


def _same_underlying_file(a: Path, b: Path) -> bool:
    if a.resolve(strict=False) == b.resolve(strict=False):
        return True
    try:
        if a.exists() and b.exists():
            return os.path.samefile(a, b)
    except OSError:
        return False
    return False


def assert_safe_io_paths(
    input_paths: list[Path | None],
    output_paths: list[Path | None],
) -> None:
    """Validate no symlinks and no input/output or output/output collisions (including hard links)."""
    valid_inputs: list[Path] = []
    for p in input_paths:
        if p is None:
            continue
        reject_symlink_chain(p, label="input path")
        valid_inputs.append(p)

    valid_outputs: list[Path] = []
    for p in output_paths:
        if p is None:
            continue
        reject_symlink_chain(p, label="output path")
        for inp in valid_inputs:
            if _same_underlying_file(p, inp):
                raise ContractGuardError(
                    f"Input/output path collision forbidden: '{p.as_posix()}' collides with input '{inp.as_posix()}'."
                )
        for prev_out in valid_outputs:
            if _same_underlying_file(p, prev_out):
                raise ContractGuardError(
                    f"Duplicate output path forbidden: '{p.as_posix()}' collides with '{prev_out.as_posix()}'."
                )
        valid_outputs.append(p)


def load_strict_json_any(path: str | Path, *, label: str = "JSON file") -> Any:
    """Load a regular UTF-8 JSON file strictly (any valid JSON root): reject symlinks, NaN/Infinity/overflow floats."""
    p = Path(path)
    reject_symlink_chain(p, label=label)
    if not p.exists():
        raise ContractGuardError(f"{label} not found: {p.as_posix()}")
    if not p.is_file():
        raise ContractGuardError(f"{label} is not a regular file: {p.as_posix()}")
    try:
        raw_text = p.read_text(encoding="utf-8-sig")
    except (OSError, UnicodeDecodeError) as exc:
        raise ContractGuardError(f"Failed to read UTF-8 {label} '{p.as_posix()}': {exc}") from exc
    try:
        return json.loads(
            raw_text,
            parse_constant=_reject_non_finite_constant,
            parse_float=_parse_finite_float,
        )
    except ContractGuardError:
        raise
    except (json.JSONDecodeError, ValueError) as exc:
        raise ContractGuardError(f"Malformed JSON in {label} '{p.as_posix()}': {exc}") from exc


def load_strict_json_object(path: str | Path, *, label: str = "JSON file") -> dict[str, Any]:
    """Load a regular UTF-8 JSON file strictly and require a JSON object root."""
    data = load_strict_json_any(path, label=label)
    if not isinstance(data, dict):
        raise ContractGuardError(
            f"{label} '{Path(path).as_posix()}' must have a JSON object root, got {type(data).__name__}."
        )
    return data


def dump_text_atomic(path: str | Path, content: str) -> None:
    """Atomically write UTF-8 text via temp file + os.replace."""
    p = Path(path)
    reject_symlink_chain(p, label="output file")
    p.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=".tmp_", suffix=".out", dir=str(p.parent))
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(content)
        os.replace(str(tmp_path), str(p))
    except OSError as exc:
        try:
            tmp_path.unlink(missing_ok=True)
        except OSError:
            pass
        raise ContractGuardError(f"Failed to write output '{p.as_posix()}': {exc}") from exc


def dump_strict_json(path: str | Path, payload: dict[str, Any]) -> None:
    """Atomically write strict JSON (allow_nan=False) as UTF-8."""
    try:
        text = json.dumps(payload, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
    except (TypeError, ValueError) as exc:
        raise ContractGuardError(f"Failed to serialize strict JSON for '{Path(path).as_posix()}': {exc}") from exc
    dump_text_atomic(path, text)


def canonical_json_sha256(payload: Any) -> str:
    """Compute a deterministic SHA-256 digest over canonicalized JSON content."""
    try:
        blob = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)
    except (TypeError, ValueError) as exc:
        raise ContractGuardError(f"Cannot hash non-serializable JSON payload: {exc}") from exc
    return hashlib.sha256(blob.encode("utf-8")).hexdigest()


def clamp_status(derived: str, requested: str | None) -> tuple[str, bool]:
    """Monotonic status guard: requested status may only downgrade derived status, never inflate it."""
    if derived not in STATUS_RANK:
        raise ContractGuardError(f"Invalid derived status: {derived!r}")
    if requested is None:
        return derived, False
    if requested not in STATUS_RANK:
        raise ContractGuardError(f"Invalid requested status: {requested!r}")
    if STATUS_RANK[requested] > STATUS_RANK[derived]:
        return derived, True
    return requested, False


def extract_strict_zh_locked(term_obj: dict[str, Any], label: str) -> str:
    """Validate and return a non-empty locked Chinese term translation."""
    raw = term_obj.get("zh_locked") if "zh_locked" in term_obj else term_obj.get("zh")
    if not isinstance(raw, str) or not raw.strip():
        raise ContractGuardError(f"{label} ('{term_obj.get('en')}') must have a non-empty string 'zh_locked'.")
    return raw.strip()


def is_meta_or_artifact_file(path: Path) -> str | None:
    """Return a rejection reason if the path looks like a challenge/skill meta file or generated artifact."""
    name_low = path.name.lower()
    if name_low in META_FILENAMES:
        return f"Refusing to parse challenge/skill meta or artifact file as source paper: '{path.name}'."
    return None


def _matches_type(value: Any, expected_type: str) -> bool:
    t = expected_type.strip().lower()
    if t in {"string", "str"}:
        return isinstance(value, str)
    if t in {"integer", "int"}:
        return isinstance(value, int) and not isinstance(value, bool)
    if t in {"number", "float"}:
        if isinstance(value, bool):
            return False
        if isinstance(value, int):
            return True
        return isinstance(value, float) and math.isfinite(value)
    if t in {"boolean", "bool"}:
        return isinstance(value, bool)
    if t in {"array", "list"}:
        return isinstance(value, list)
    if t in {"object", "dict"}:
        return isinstance(value, dict)
    if t == "null":
        return value is None
    return True


_UNSUPPORTED_SCHEMA_KEYWORDS = ("oneOf", "anyOf", "allOf", "$ref")
_JSON_SCHEMA_ROOT_KEYS = {"type", "properties", "required", "additionalProperties", "$schema", "title", "description"}


def _precheck_unsupported_keywords(node: Any, path_label: str, errors: list[str]) -> None:
    """Recursively scan contract schema (even under absent optional properties) for unsupported JSON Schema keywords."""
    if not isinstance(node, dict):
        return
    for kw in _UNSUPPORTED_SCHEMA_KEYWORDS:
        if kw in node:
            errors.append(f"Unsupported contract keyword '{kw}' at '{path_label}'.")
            return
    props = node.get("properties")
    if isinstance(props, dict):
        for k, sub in props.items():
            _precheck_unsupported_keywords(sub, f"{path_label}.{k}", errors)
    if "items" in node:
        _precheck_unsupported_keywords(node["items"], f"{path_label}[]", errors)


def is_closed_root_contract(contract: Any) -> bool:
    """Return True if contract is a JSON Schema object explicitly forbidding undeclared root properties."""
    return (
        isinstance(contract, dict)
        and contract.get("additionalProperties") is False
        and isinstance(contract.get("properties"), dict)
    )


def _validate_node(spec: Any, val: Any, path_label: str, errors: list[str]) -> None:
    expected_types: list[str] = []
    enum_vals: list[Any] | None = None
    min_length: int | None = None
    min_items: int | None = None
    minimum: int | float | None = None
    maximum: int | float | None = None
    additional_props: Any = True
    nested_props: dict[str, Any] | None = None
    nested_required: set[str] = set()
    items_spec: Any = None

    if isinstance(spec, str):
        low = spec.strip().lower()
        if low in {
            "string", "str", "integer", "int", "number", "float",
            "boolean", "bool", "array", "list", "object", "dict", "null",
        }:
            expected_types = [low]
    elif isinstance(spec, dict):
        for kw in _UNSUPPORTED_SCHEMA_KEYWORDS:
            if kw in spec:
                errors.append(f"Unsupported contract keyword '{kw}' at '{path_label}'.")
                return
        raw_t = spec.get("type")
        if isinstance(raw_t, str):
            expected_types = [raw_t]
        elif isinstance(raw_t, list):
            expected_types = [str(x) for x in raw_t]
        if isinstance(spec.get("enum"), list):
            enum_vals = spec["enum"]
        if isinstance(spec.get("minLength"), int):
            min_length = spec["minLength"]
        if isinstance(spec.get("minItems"), int):
            min_items = spec["minItems"]
        if isinstance(spec.get("minimum"), (int, float)) and not isinstance(spec.get("minimum"), bool):
            minimum = spec["minimum"]
        if isinstance(spec.get("maximum"), (int, float)) and not isinstance(spec.get("maximum"), bool):
            maximum = spec["maximum"]
        if "additionalProperties" in spec:
            additional_props = spec["additionalProperties"]
        if isinstance(spec.get("properties"), dict):
            nested_props = spec["properties"]
            if not expected_types:
                expected_types = ["object"]
        if isinstance(spec.get("required"), list):
            nested_required = {str(k) for k in spec["required"]}
        if "items" in spec:
            items_spec = spec["items"]
            if not expected_types:
                expected_types = ["array"]
    elif isinstance(spec, list):
        expected_types = ["array"]

    allow_null = "null" in [t.lower() for t in expected_types]
    if val is None:
        if not allow_null:
            errors.append(f"Contract field '{path_label}' must not be null.")
            return
        if enum_vals is not None and None not in enum_vals:
            errors.append(f"Contract field '{path_label}' value None not in allowed enum {enum_vals!r}.")
        return

    if expected_types and not any(_matches_type(val, t) for t in expected_types):
        errors.append(
            f"Contract field '{path_label}' expected type {expected_types}, got {type(val).__name__}."
        )
        return

    if enum_vals is not None and val not in enum_vals:
        errors.append(f"Contract field '{path_label}' value {val!r} not in allowed enum {enum_vals!r}.")

    if min_length is not None and isinstance(val, str) and len(val) < min_length:
        errors.append(f"Contract field '{path_label}' length {len(val)} < minLength {min_length}.")

    if min_items is not None and isinstance(val, list) and len(val) < min_items:
        errors.append(f"Contract field '{path_label}' item count {len(val)} < minItems {min_items}.")

    if isinstance(val, (int, float)) and not isinstance(val, bool):
        if minimum is not None and val < minimum:
            errors.append(f"Contract field '{path_label}' value {val} < minimum {minimum}.")
        if maximum is not None and val > maximum:
            errors.append(f"Contract field '{path_label}' value {val} > maximum {maximum}.")

    # Recursive nested object validation
    if isinstance(val, dict):
        for req_key in sorted(nested_required):
            if req_key not in val:
                errors.append(f"Missing required contract field '{path_label}.{req_key}'.")
        if nested_props is not None:
            for sub_key, sub_spec in nested_props.items():
                if sub_key in val:
                    _validate_node(sub_spec, val[sub_key], f"{path_label}.{sub_key}", errors)
            if additional_props is False:
                extras = sorted(set(val.keys()) - set(nested_props.keys()))
                if extras:
                    errors.append(f"Disallowed additionalProperties at '{path_label}': {extras}.")

    # Recursive array items validation
    if isinstance(val, list) and items_spec is not None:
        for idx, elem in enumerate(val):
            _validate_node(items_spec, elem, f"{path_label}[{idx}]", errors)


def validate_contract_values(contract: Any, result: dict[str, Any]) -> list[str]:
    """Recursively validate `result` against `output_contract` (JSON Schema, shorthand dict, or field list)."""
    if contract is None:
        return []
    errors: list[str] = []

    if isinstance(contract, list):
        for key in contract:
            if not isinstance(key, str) or not key.strip():
                continue
            if key not in result or result[key] is None:
                errors.append(f"Missing required contract field '{key}'.")
        return errors

    if not isinstance(contract, dict):
        errors.append(f"Unsupported output_contract root type: {type(contract).__name__}.")
        return errors

    if not contract:
        return []

    _precheck_unsupported_keywords(contract, "root", errors)
    if errors:
        return errors

    # Detect JSON Schema root object (e.g. {"type": "object"}, {"properties": {...}}, {"required": [...]})
    is_json_schema_root = (
        isinstance(contract.get("properties"), dict)
        or isinstance(contract.get("required"), list)
        or (
            isinstance(contract.get("type"), str)
            and contract.get("type") == "object"
            and set(contract.keys()).issubset(_JSON_SCHEMA_ROOT_KEYS)
        )
    )
    if is_json_schema_root:
        props = contract.get("properties") if isinstance(contract.get("properties"), dict) else {}
        if isinstance(contract.get("required"), list):
            req_fields = {str(k) for k in contract["required"]}
        else:
            req_fields = set()

        for req_key in sorted(req_fields):
            if req_key not in result:
                errors.append(f"Missing required contract field '{req_key}'.")
            elif req_key not in props and result[req_key] is None:
                errors.append(f"Contract field '{req_key}' must not be null.")

        for key, spec in props.items():
            if key in result:
                _validate_node(spec, result[key], key, errors)

        # Enforce additionalProperties: false even when properties == {}
        if contract.get("additionalProperties") is False:
            extras = sorted(set(result.keys()) - set(props.keys()))
            if extras:
                errors.append(f"Disallowed additionalProperties at root: {extras}.")
        return errors

    # Shorthand dict contract: {"field": "string" | {"type": ...}}
    for key, spec in contract.items():
        if key not in result:
            errors.append(f"Missing required contract field '{key}'.")
        else:
            _validate_node(spec, result[key], key, errors)
    return errors
