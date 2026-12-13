#!/usr/bin/env python3
"""Single Source of Truth (SSOT) guards for strict JSON I/O, path safety, SHA-256 digests,
case_id extraction, monotonic status clamping, and recursive Harbor output_contract validation.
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

SCHEMA_META_KEYS: frozenset[str] = frozenset(
    {
        "$schema",
        "$id",
        "$defs",
        "$ref",
        "definitions",
        "title",
        "description",
        "type",
        "properties",
        "required",
        "additionalProperties",
        "items",
        "enum",
        "const",
        "default",
        "minLength",
        "maxLength",
        "minItems",
        "maxItems",
        "minimum",
        "maximum",
        "exclusiveMinimum",
        "exclusiveMaximum",
        "pattern",
        "oneOf",
        "anyOf",
        "allOf",
    }
)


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
    """Reject symlinks on the target path or any parent directory up to filesystem root."""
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
    """Validate no symlinks and no input/output or output/output collisions."""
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


def load_strict_json_object(path: str | Path, *, label: str = "JSON file") -> dict[str, Any]:
    """Load a regular UTF-8 JSON file strictly: reject symlinks, NaN/Infinity/overflow floats, and non-object roots."""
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
        data = json.loads(
            raw_text,
            parse_constant=_reject_non_finite_constant,
            parse_float=_parse_finite_float,
        )
    except ContractGuardError:
        raise
    except (json.JSONDecodeError, ValueError) as exc:
        raise ContractGuardError(f"Malformed JSON in {label} '{p.as_posix()}': {exc}") from exc
    if not isinstance(data, dict):
        raise ContractGuardError(
            f"{label} '{p.as_posix()}' must have a JSON object root, got {type(data).__name__}."
        )
    return data


def dump_text_atomic(path: str | Path, content: str) -> None:
    """Atomically write UTF-8 text (LF newlines) via temp file + os.replace."""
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


def compute_file_sha256(path: str | Path) -> str:
    """Compute SHA-256 hex digest of a regular file (rejecting symlinks)."""
    p = Path(path)
    reject_symlink_chain(p, label="source file")
    if not p.exists() or not p.is_file():
        raise ContractGuardError(f"Cannot hash missing or non-regular file: {p.as_posix()}")
    h = hashlib.sha256()
    with p.open("rb") as fh:
        while True:
            chunk = fh.read(65536)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def extract_case_id(case_data: dict[str, Any], default: str = "local-case") -> str:
    """Extract canonical case_id from top-level or nested case object."""
    for key in ("case_id", "id"):
        val = case_data.get(key)
        if isinstance(val, str) and val.strip():
            return val.strip()
    nested = case_data.get("case")
    if isinstance(nested, dict):
        for key in ("case_id", "id"):
            val = nested.get(key)
            if isinstance(val, str) and val.strip():
                return val.strip()
    return default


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


def _matches_type(value: Any, expected_type: str) -> bool:
    t = expected_type.strip().lower()
    if t in {"string", "str"}:
        return isinstance(value, str)
    if t in {"integer", "int"}:
        return isinstance(value, int) and not isinstance(value, bool)
    if t in {"number", "float"}:
        return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(float(value))
    if t in {"boolean", "bool"}:
        return isinstance(value, bool)
    if t in {"array", "list"}:
        return isinstance(value, list)
    if t in {"object", "dict"}:
        return isinstance(value, dict)
    if t == "null":
        return value is None
    return True


def _expected_types_from_spec(spec: Any) -> list[str]:
    if isinstance(spec, str):
        low = spec.strip().lower()
        if low in {
            "string", "str", "integer", "int", "number", "float",
            "boolean", "bool", "array", "list", "object", "dict", "null",
        }:
            return [low]
        return []
    if isinstance(spec, dict):
        raw_t = spec.get("type")
        if isinstance(raw_t, str):
            return [raw_t]
        if isinstance(raw_t, list):
            return [str(x) for x in raw_t]
        if isinstance(spec.get("properties"), dict) or isinstance(spec.get("required"), list):
            return ["object"]
        if "items" in spec:
            return ["array"]
        return []
    if isinstance(spec, list):
        return ["array"]
    return []


def _check_node_valid(spec: Any, val: Any, path_label: str) -> list[str]:
    errs: list[str] = []
    _validate_node(spec, val, path_label, errs)
    return errs


def _clamp_numeric_default(spec: dict[str, Any], default_val: int | float, *, is_int: bool) -> int | float:
    val = float(default_val)
    if isinstance(spec.get("minimum"), (int, float)) and not isinstance(spec["minimum"], bool):
        val = max(val, float(spec["minimum"]))
    if isinstance(spec.get("exclusiveMinimum"), (int, float)) and not isinstance(spec["exclusiveMinimum"], bool):
        bound = float(spec["exclusiveMinimum"])
        if val <= bound:
            val = bound + (1.0 if is_int else 0.01)
    if isinstance(spec.get("maximum"), (int, float)) and not isinstance(spec["maximum"], bool):
        val = min(val, float(spec["maximum"]))
    if isinstance(spec.get("exclusiveMaximum"), (int, float)) and not isinstance(spec["exclusiveMaximum"], bool):
        bound = float(spec["exclusiveMaximum"])
        if val >= bound:
            val = bound - (1.0 if is_int else 0.01)
    return int(round(val)) if is_int else round(val, 4)


def _merge_contract_with_allof(spec: dict[str, Any]) -> dict[str, Any]:
    """Merge an object schema with its `allOf` branches while preserving root siblings."""
    merged: dict[str, Any] = {}
    merged_props: dict[str, Any] = {}
    merged_req: list[str] = []

    sources: list[Any] = [
        {k: v for k, v in spec.items() if k != "allOf"},
        *(spec.get("allOf") or []),
    ]
    for src in sources:
        if not isinstance(src, dict):
            continue
        if isinstance(src.get("allOf"), list):
            src = _merge_contract_with_allof(src)
        for k, v in src.items():
            if k == "properties" and isinstance(v, dict):
                merged_props.update(v)
            elif k == "required" and isinstance(v, list):
                for rk in v:
                    if str(rk) not in merged_req:
                        merged_req.append(str(rk))
            elif k == "additionalProperties":
                if v is False:
                    merged[k] = False
                elif k not in merged:
                    merged[k] = v
            elif k not in merged:
                merged[k] = v
    if merged_props:
        merged["properties"] = merged_props
    if merged_req:
        merged["required"] = merged_req
    return merged


def _coerce_value_for_spec(key: str, spec: Any, pool: dict[str, Any], summary_text: str) -> Any:
    """Recursively produce a schema-compliant value for a contract node from `pool` without fabricating data."""
    if isinstance(spec, bool):
        if not spec:
            raise ContractGuardError(f"Contract field '{key}' is forbidden by boolean schema false.")
        return pool.get(key, summary_text)

    if isinstance(spec, dict) and "$ref" in spec:
        raise ContractGuardError(f"Unsupported JSON Schema keyword '$ref' in contract field '{key}': {spec['$ref']!r}")

    if isinstance(spec, dict) and isinstance(spec.get("allOf"), list):
        merged = _merge_contract_with_allof(spec)
        return _coerce_value_for_spec(key, merged, pool, summary_text)

    # Never fabricate or inflate authoritative status / case_id via enum/const/default fallbacks
    if key in {"status", "case_id"} and key in pool:
        return pool[key]

    if isinstance(spec, dict) and (isinstance(spec.get("oneOf"), list) or isinstance(spec.get("anyOf"), list)):
        comb_key = "oneOf" if isinstance(spec.get("oneOf"), list) else "anyOf"
        branches = [b for b in spec[comb_key] if isinstance(b, (dict, bool)) and b is not False]
        # 1. Prefer raw pool value if it already satisfies the combinator
        if key in pool:
            cand = pool[key]
            if not _check_node_valid(spec, cand, key):
                return cand
        # 2. Try non-null branches first so real objects/strings are preferred over null
        ordered_branches = [
            b for b in branches if not (isinstance(b, dict) and b.get("type") == "null")
        ] + [
            b for b in branches if isinstance(b, dict) and b.get("type") == "null"
        ]
        for br in ordered_branches:
            try:
                cand = _coerce_value_for_spec(key, br, pool, summary_text)
            except ContractGuardError:
                continue
            if not _check_node_valid(spec, cand, key):
                return cand
        if ordered_branches:
            return _coerce_value_for_spec(key, ordered_branches[0], pool, summary_text)

    if isinstance(spec, dict) and "const" in spec:
        return spec["const"]

    expected = _expected_types_from_spec(spec)
    enum_vals = spec.get("enum") if isinstance(spec, dict) and isinstance(spec.get("enum"), list) else None
    min_len = spec.get("minLength") if isinstance(spec, dict) and isinstance(spec.get("minLength"), int) else None

    if key in pool:
        cand = pool[key]
        if isinstance(spec, dict) and isinstance(spec.get("properties"), dict) and isinstance(cand, dict):
            merged_pool = dict(pool)
            merged_pool.update(cand)
            return populate_output_contract(spec, merged_pool, summary_text)
        if enum_vals is not None:
            if cand in enum_vals:
                return cand
        elif not expected or any(_matches_type(cand, t) for t in expected):
            if isinstance(cand, (int, float)) and not isinstance(cand, bool) and isinstance(spec, dict):
                cand = _clamp_numeric_default(spec, cand, is_int=isinstance(cand, int))
            if isinstance(cand, str) and min_len is not None and len(cand) < min_len:
                pass
            elif isinstance(spec, dict) and _check_node_valid(spec, cand, key):
                pass
            else:
                return cand

    if isinstance(spec, dict):
        if "default" in spec and not _check_node_valid(spec, spec["default"], key):
            return spec["default"]
        if enum_vals:
            return enum_vals[0]
        if isinstance(spec.get("properties"), dict):
            sub_pool = dict(pool)
            if isinstance(pool.get(key), dict):
                sub_pool.update(pool[key])
            return populate_output_contract(spec, sub_pool, summary_text)

    allow_null = "null" in [t.lower() for t in expected]
    primary = next((t.lower() for t in expected if t.lower() != "null"), "")
    fallback_text = summary_text or "unavailable"
    if key == "title" and not pool.get("title"):
        src_name = pool.get("source_file") or "unknown"
        fallback_text = f"[Untitled: {src_name}]"
    if primary in {"array", "list"}:
        return []
    if primary in {"object", "dict"}:
        return {}
    if primary in {"integer", "int", "number", "float", "boolean", "bool"}:
        if allow_null:
            return None
        raise ContractGuardError(
            f"Cannot satisfy required {primary} contract field '{key}' without value or --overrides-json; refusing to fabricate data."
        )
    if primary in {"string", "str"}:
        if isinstance(spec, dict) and isinstance(spec.get("maxLength"), int) and len(fallback_text) > spec["maxLength"]:
            return fallback_text[: spec["maxLength"]]
        return fallback_text
    if allow_null:
        return None
    return fallback_text


def is_json_schema_object(contract: Any) -> bool:
    """Return True if `contract` uses JSON Schema structure rather than a flat shorthand dict."""
    if not isinstance(contract, dict):
        return False
    if (
        isinstance(contract.get("properties"), dict)
        or isinstance(contract.get("required"), list)
        or isinstance(contract.get("oneOf"), list)
        or isinstance(contract.get("anyOf"), list)
        or isinstance(contract.get("allOf"), list)
        or "$ref" in contract
    ):
        return True
    if contract.get("type") == "object" and any(k in contract for k in SCHEMA_META_KEYS):
        return True
    return False


def allows_additional_properties(contract: Any) -> bool:
    """Return False when JSON Schema (root or any `allOf` branch) explicitly sets additionalProperties: false."""
    if not isinstance(contract, dict):
        return True
    if contract.get("additionalProperties") is False:
        return False
    if isinstance(contract.get("allOf"), list):
        return all(allows_additional_properties(br) for br in contract["allOf"])
    return True


def populate_output_contract(contract: Any, pool: dict[str, Any], summary_text: str) -> dict[str, Any]:
    """Recursively populate output_contract fields without leaking JSON Schema meta-keywords."""
    populated: dict[str, Any] = {}
    if contract is None:
        return populated

    if isinstance(contract, bool):
        if not contract:
            raise ContractGuardError("Root output_contract is boolean false.")
        return populated

    if isinstance(contract, list):
        for key in contract:
            if isinstance(key, str) and key.strip():
                populated[key] = pool.get(key, summary_text)
        return populated

    if not isinstance(contract, dict):
        return populated

    if "$ref" in contract:
        raise ContractGuardError(f"Unsupported JSON Schema keyword '$ref' at root contract: {contract['$ref']!r}")

    if isinstance(contract.get("allOf"), list):
        merged = _merge_contract_with_allof(contract)
        return populate_output_contract(merged, pool, summary_text)

    if isinstance(contract.get("oneOf"), list) or isinstance(contract.get("anyOf"), list):
        comb_key = "oneOf" if isinstance(contract.get("oneOf"), list) else "anyOf"
        base = {k: v for k, v in contract.items() if k not in {"oneOf", "anyOf"}}
        for br in contract[comb_key]:
            if isinstance(br, dict):
                merged_br = _merge_contract_with_allof({"allOf": [base, br]}) if base else br
                try:
                    cand = populate_output_contract(merged_br, pool, summary_text)
                except ContractGuardError:
                    continue
                if not validate_contract_values(contract, cand):
                    return cand

    if is_json_schema_object(contract):
        props = contract.get("properties") if isinstance(contract.get("properties"), dict) else {}
        req_list = contract.get("required") if isinstance(contract.get("required"), list) else []
        for key, spec in props.items():
            populated[key] = _coerce_value_for_spec(key, spec, pool, summary_text)
        for req_key in req_list:
            if isinstance(req_key, str) and req_key not in populated:
                if req_key in pool:
                    populated[req_key] = pool[req_key]
                else:
                    populated[req_key] = summary_text
        return populated

    # Shorthand dict contract: {"field": "string" | {"type": ...}}
    for key, spec in contract.items():
        if key in SCHEMA_META_KEYS:
            continue
        populated[key] = _coerce_value_for_spec(key, spec, pool, summary_text)
    return populated


def _validate_node(spec: Any, val: Any, path_label: str, errors: list[str]) -> None:
    if isinstance(spec, bool):
        if not spec:
            errors.append(f"Contract field '{path_label}' is forbidden by boolean schema false.")
        return

    if isinstance(spec, dict) and "$ref" in spec:
        errors.append(f"Unsupported JSON Schema keyword '$ref' at '{path_label}': {spec['$ref']!r}.")
        return

    if isinstance(spec, dict) and isinstance(spec.get("allOf"), list):
        for idx, br in enumerate(spec["allOf"]):
            _validate_node(br, val, f"{path_label}.allOf[{idx}]", errors)

    if isinstance(spec, dict) and isinstance(spec.get("anyOf"), list):
        branches = spec["anyOf"]
        if not any(len(_check_node_valid(br, val, f"{path_label}.anyOf[{i}]")) == 0 for i, br in enumerate(branches)):
            errors.append(f"Contract field '{path_label}' does not satisfy any branch of anyOf.")
            return

    if isinstance(spec, dict) and isinstance(spec.get("oneOf"), list):
        branches = spec["oneOf"]
        matched = sum(1 for i, br in enumerate(branches) if len(_check_node_valid(br, val, f"{path_label}.oneOf[{i}]")) == 0)
        if matched != 1:
            errors.append(f"Contract field '{path_label}' must match exactly 1 branch of oneOf, matched {matched}.")
            return

    expected_types = _expected_types_from_spec(spec)
    enum_vals: list[Any] | None = None
    has_const = False
    const_val: Any = None
    min_length: int | None = None
    max_length: int | None = None
    min_items: int | None = None
    max_items: int | None = None
    minimum: float | None = None
    maximum: float | None = None
    excl_min: float | None = None
    excl_max: float | None = None
    pattern: str | None = None
    nested_props: dict[str, Any] | None = None
    nested_required: set[str] = set()
    nested_additional: Any = True
    items_spec: Any = None

    if isinstance(spec, dict):
        if "const" in spec:
            has_const = True
            const_val = spec["const"]
        if isinstance(spec.get("enum"), list):
            enum_vals = spec["enum"]
        if isinstance(spec.get("minLength"), int):
            min_length = spec["minLength"]
        if isinstance(spec.get("maxLength"), int):
            max_length = spec["maxLength"]
        if isinstance(spec.get("minItems"), int):
            min_items = spec["minItems"]
        if isinstance(spec.get("maxItems"), int):
            max_items = spec["maxItems"]
        if isinstance(spec.get("minimum"), (int, float)) and not isinstance(spec["minimum"], bool):
            minimum = float(spec["minimum"])
        if isinstance(spec.get("maximum"), (int, float)) and not isinstance(spec["maximum"], bool):
            maximum = float(spec["maximum"])
        if isinstance(spec.get("exclusiveMinimum"), (int, float)) and not isinstance(spec["exclusiveMinimum"], bool):
            excl_min = float(spec["exclusiveMinimum"])
        if isinstance(spec.get("exclusiveMaximum"), (int, float)) and not isinstance(spec["exclusiveMaximum"], bool):
            excl_max = float(spec["exclusiveMaximum"])
        if isinstance(spec.get("pattern"), str):
            pattern = spec["pattern"]
        if isinstance(spec.get("properties"), dict):
            nested_props = spec["properties"]
        if isinstance(spec.get("required"), list):
            nested_required = {str(k) for k in spec["required"]}
        if "additionalProperties" in spec:
            nested_additional = spec["additionalProperties"]
        if "items" in spec:
            items_spec = spec["items"]

    allow_null = "null" in [t.lower() for t in expected_types]
    has_comb = isinstance(spec, dict) and (isinstance(spec.get("oneOf"), list) or isinstance(spec.get("anyOf"), list))
    if val is None:
        if has_const and const_val is not None:
            errors.append(f"Contract field '{path_label}' must equal const {const_val!r}, got None.")
        elif expected_types and not allow_null:
            errors.append(f"Contract field '{path_label}' expected type {expected_types}, got NoneType.")
        elif not expected_types and not has_comb:
            errors.append(f"Contract field '{path_label}' must not be null.")
        return

    if has_const and val != const_val:
        errors.append(f"Contract field '{path_label}' must equal const {const_val!r}, got {val!r}.")

    if expected_types and not any(_matches_type(val, t) for t in expected_types):
        errors.append(
            f"Contract field '{path_label}' expected type {expected_types}, got {type(val).__name__}."
        )
        return

    if enum_vals is not None and val not in enum_vals:
        errors.append(f"Contract field '{path_label}' value {val!r} not in allowed enum {enum_vals!r}.")

    if min_length is not None and isinstance(val, str) and len(val) < min_length:
        errors.append(f"Contract field '{path_label}' length {len(val)} < minLength {min_length}.")

    if max_length is not None and isinstance(val, str) and len(val) > max_length:
        errors.append(f"Contract field '{path_label}' length {len(val)} > maxLength {max_length}.")

    if pattern is not None and isinstance(val, str):
        try:
            if not re.search(pattern, val):
                errors.append(f"Contract field '{path_label}' does not match pattern {pattern!r}.")
        except re.error as exc:
            errors.append(f"Invalid regex pattern {pattern!r} in contract field '{path_label}': {exc}")

    if isinstance(val, (int, float)) and not isinstance(val, bool):
        fval = float(val)
        if minimum is not None and fval < minimum:
            errors.append(f"Contract field '{path_label}' value {val} < minimum {minimum}.")
        if maximum is not None and fval > maximum:
            errors.append(f"Contract field '{path_label}' value {val} > maximum {maximum}.")
        if excl_min is not None and fval <= excl_min:
            errors.append(f"Contract field '{path_label}' value {val} <= exclusiveMinimum {excl_min}.")
        if excl_max is not None and fval >= excl_max:
            errors.append(f"Contract field '{path_label}' value {val} >= exclusiveMaximum {excl_max}.")

    if min_items is not None and isinstance(val, list) and len(val) < min_items:
        errors.append(f"Contract field '{path_label}' item count {len(val)} < minItems {min_items}.")

    if max_items is not None and isinstance(val, list) and len(val) > max_items:
        errors.append(f"Contract field '{path_label}' item count {len(val)} > maxItems {max_items}.")

    if isinstance(val, dict) and (nested_props is not None or nested_required or nested_additional is False):
        for req_key in sorted(nested_required):
            if req_key not in val:
                errors.append(f"Missing required contract field '{path_label}.{req_key}'.")
        if nested_props is not None:
            for sub_key, sub_spec in nested_props.items():
                if sub_key in val:
                    _validate_node(sub_spec, val[sub_key], f"{path_label}.{sub_key}", errors)
            if nested_additional is False:
                extras = sorted(set(val.keys()) - set(nested_props.keys()))
                if extras:
                    errors.append(f"Disallowed additionalProperties under '{path_label}': {extras}.")
        elif nested_additional is False and val:
            errors.append(f"Disallowed additionalProperties under '{path_label}': {sorted(val.keys())}.")

    if isinstance(val, list) and items_spec is not None:
        for idx, elem in enumerate(val):
            _validate_node(items_spec, elem, f"{path_label}[{idx}]", errors)


def validate_contract_values(contract: Any, result: dict[str, Any]) -> list[str]:
    """Recursively validate `result` against `output_contract`."""
    if contract is None:
        return []
    if isinstance(contract, bool):
        return [] if contract else ["Root result is forbidden by boolean schema false."]
    errors: list[str] = []

    if isinstance(contract, list):
        for key in contract:
            if not isinstance(key, str) or not key.strip():
                continue
            if key not in result or result[key] is None:
                errors.append(f"Missing required contract field '{key}'.")
        return errors

    if not isinstance(contract, dict):
        return []

    if "$ref" in contract:
        return [f"Unsupported JSON Schema keyword '$ref' at root contract: {contract['$ref']!r}."]

    if isinstance(contract.get("allOf"), list):
        for br in contract["allOf"]:
            errors.extend(validate_contract_values(br, result))

    if isinstance(contract.get("anyOf"), list):
        if not any(len(validate_contract_values(br, result)) == 0 for br in contract["anyOf"]):
            errors.append("Root result does not satisfy any branch of root anyOf.")

    if isinstance(contract.get("oneOf"), list):
        matched = sum(1 for br in contract["oneOf"] if len(validate_contract_values(br, result)) == 0)
        if matched != 1:
            errors.append(f"Root result must match exactly 1 branch of root oneOf, matched {matched}.")

    if is_json_schema_object(contract):
        effective = _merge_contract_with_allof(contract) if isinstance(contract.get("allOf"), list) else contract
        props = effective.get("properties") if isinstance(effective.get("properties"), dict) else {}
        if isinstance(effective.get("required"), list):
            req_fields = {str(k) for k in effective["required"]}
        else:
            req_fields = set() if effective.get("type") == "object" else set(props.keys())

        for req_key in sorted(req_fields):
            if req_key not in result:
                errors.append(f"Missing required contract field '{req_key}'.")
            elif req_key not in props and result[req_key] is None:
                errors.append(f"Contract field '{req_key}' must not be null.")

        for key, spec in props.items():
            if key in result:
                _validate_node(spec, result[key], key, errors)

        if contract.get("additionalProperties") is False:
            if props:
                extras = sorted(set(result.keys()) - set(props.keys()))
                if extras:
                    errors.append(f"Disallowed top-level additionalProperties: {extras}.")
            elif result and not req_fields:
                errors.append(f"Disallowed top-level additionalProperties: {sorted(result.keys())}.")
        return errors

    for key, spec in contract.items():
        if key in SCHEMA_META_KEYS:
            continue
        if key not in result:
            errors.append(f"Missing required contract field '{key}'.")
        else:
            _validate_node(spec, result[key], key, errors)
    return errors
