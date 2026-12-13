#!/usr/bin/env python3
"""Single Source of Truth (SSOT) for controlled KG vocabularies, strict JSON I/O, quote matching, and contract guards."""

from __future__ import annotations

import json
import math
import re
from pathlib import Path
from typing import Any

ALLOWED_ENTITY_TYPES = {
    "researcher",
    "material",
    "method",
    "task",
    "metric",
    "finding",
    "dataset_or_sample",
    "condition",
}

ALLOWED_MENTION_ROLES = {
    "author_primary_work",
    "cited_work_mention",
    "shared_domain_concept",
}

ALLOWED_NODE_SCOPES = {
    "paper_specific_instance",
    "cross_paper_shared_concept",
}

ALLOWED_RELATION_TYPES = {
    "uses",
    "evaluates_on",
    "has_metric",
    "reports_finding",
    "compares_with",
    "outperforms",
    "supports",
    "contradicts",
    "requires_condition",
    "variant_of",
    "instance_of",
}

ALLOWED_EVIDENCE_STRENGTHS = {
    "direct_experimental",
    "author_interpretation",
    "background_citation",
}

ALLOWED_NON_MERGE_REASONS = {
    "different_sample_or_condition",
    "homonym_conflict",
    "conflicting_findings",
    "different_model_or_dataset_instance",
    "cited_vs_primary_scope",
    "insufficient_alignment_evidence",
}

ALLOWED_QUERY_TYPES = {
    "cross_paper_concept_and_boundary",
    "multi_hop_mechanism_to_finding",
    "conflict_and_undetermined_audit",
    "provenance_and_role_audit",
    "keyword_evidence_subgraph",
    "entity_shortest_paths",
}

INSTANCE_ONLY_ENTITY_TYPES = {
    "condition",
    "dataset_or_sample",
    "finding",
}

INSTANCE_ATTRIBUTE_KEYS = {
    "voltage",
    "frequency",
    "sample_batch",
    "substrate",
    "measured_value",
    "numeric_value",
    "value",
    "mass",
    "speed",
    "pressure",
    "adhesion_pressure",
    "thickness",
    "sample_size",
}

ENTITY_TYPE_ALIASES = {
    "author": "researcher",
    "authors": "researcher",
    "team": "researcher",
    "dataset": "dataset_or_sample",
    "sample": "dataset_or_sample",
    "specimen": "dataset_or_sample",
    "substrate": "material",
    "device": "method",
    "system": "method",
    "algorithm": "method",
    "model": "method",
    "result": "finding",
    "conclusion": "finding",
    "claim": "finding",
    "parameter": "condition",
    "regime": "condition",
    "setting": "condition",
}

RELATION_ALIASES = {
    "use": "uses",
    "utilizes": "uses",
    "employs": "uses",
    "evaluated_on": "evaluates_on",
    "tested_on": "evaluates_on",
    "measures": "has_metric",
    "achieves": "has_metric",
    "reports": "reports_finding",
    "finds": "reports_finding",
    "compares": "compares_with",
    "compared_with": "compares_with",
    "exceeds": "outperforms",
    "surpasses": "outperforms",
    "requires": "requires_condition",
    "under_condition": "requires_condition",
    "depends_on": "requires_condition",
    "variant": "variant_of",
    "instance": "instance_of",
    "is_instance_of": "instance_of",
}

STATUS_RANK = {
    "failed": 0,
    "partial": 1,
    "completed": 2,
}


def _reject_nan_constant(val: str) -> Any:
    raise ValueError(f"Non-standard JSON numeric constant '{val}' is forbidden.")


def _strict_parse_float(val: str) -> float:
    num = float(val)
    if not math.isfinite(num):
        raise ValueError(f"Non-finite JSON float '{val}' is forbidden.")
    return num


def loads_strict_json(raw: str) -> Any:
    return json.loads(raw, parse_constant=_reject_nan_constant, parse_float=_strict_parse_float)


def write_text_lf(path: str | Path, text: str) -> None:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    with p.open("w", encoding="utf-8", newline="\n") as fh:
        fh.write(text)


def load_strict_json(path: str | Path, *, allow_list: bool = False) -> Any:
    p = Path(path)
    if not p.exists() or not p.is_file():
        raise FileNotFoundError(f"JSON file not found: {p}")
    raw = p.read_text(encoding="utf-8-sig")
    data = loads_strict_json(raw)
    if allow_list:
        if not isinstance(data, (dict, list)):
            raise ValueError(f"Expected JSON object or array in {p}, got {type(data).__name__}.")
    elif not isinstance(data, dict):
        raise ValueError(f"Expected JSON object in {p}, got {type(data).__name__}.")
    return data


def dump_strict_json(path: str | Path, payload: Any) -> None:
    rendered = json.dumps(payload, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
    write_text_lf(path, rendered)


def normalize_doi(doi: Any) -> str | None:
    if not doi or not isinstance(doi, str):
        return None
    cleaned = doi.strip()
    cleaned = re.sub(r"^https?://(dx\.)?doi\.org/", "", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"^doi:\s*", "", cleaned, flags=re.IGNORECASE)
    return cleaned.strip().lower() or None


def normalize_for_quote_match(text: str) -> str:
    if not text:
        return ""
    s = text.replace("\u00ad", "").replace("\u00a0", " ")
    s = s.replace("“", '"').replace("”", '"').replace("’", "'").replace("‘", "'")
    s = s.replace("–", "-").replace("—", "-").replace("−", "-").replace("\u2010", "-").replace("\u2011", "-")
    return re.sub(r"\s+", " ", s).strip()


def normalize_alnum_compact(text: str) -> str:
    s = normalize_for_quote_match(text).lower()
    s = s.replace("[formula:", " ").replace("]", " ")
    return re.sub(r"[_^{}\s]+", "", s)


def quote_matches_paragraph(short_quote: str, para: dict[str, Any]) -> tuple[bool, str]:
    q_norm = normalize_for_quote_match(short_quote)
    if len(q_norm) < 4:
        return False, "quote_too_short"

    candidates = [
        ("material_text", para.get("text") or ""),
        ("xml_linear_text", para.get("xml_linear_text") or ""),
        ("xml_rich_text", para.get("xml_rich_text") or ""),
    ]
    for view_name, ctext in candidates:
        if not ctext:
            continue
        c_norm = normalize_for_quote_match(ctext)
        if q_norm in c_norm or q_norm.lower() in c_norm.lower():
            return True, view_name

    q_compact = normalize_alnum_compact(short_quote)
    if len(q_compact) >= 6:
        for view_name, ctext in candidates:
            if not ctext:
                continue
            if q_compact in normalize_alnum_compact(ctext):
                return True, f"{view_name}_formula_normalized"

    return False, "not_found_in_paragraph"


def has_specific_numeric_measurement(node: dict[str, Any]) -> bool:
    attrs = node.get("attributes")
    if isinstance(attrs, dict):
        for k, v in attrs.items():
            if k.lower() in INSTANCE_ATTRIBUTE_KEYS and v is not None and str(v).strip() != "":
                return True
    if node.get("entity_type") == "metric":
        for k in ("value", "measured_value", "numeric_value"):
            if node.get(k) is not None and str(node.get(k)).strip() != "":
                return True
        label = str(node.get("canonical_name") or node.get("label") or "")
        if re.search(r"[=≈<>≤≥]\s*\d+(\.\d+)?\s*[a-zA-Z%μ]+", label):
            return True
    return False


def resolve_canonical_sid(
    raw_sid: Any,
    alias_map: dict[str, str],
    canonical_sources: dict[str, dict[str, Any]],
) -> str | None:
    if not raw_sid or not isinstance(raw_sid, str):
        return None
    s = raw_sid.strip()
    if s in canonical_sources:
        return s
    if s in alias_map:
        return alias_map[s]
    if s.lower() in alias_map:
        return alias_map[s.lower()]
    stem = Path(s).stem.lower()
    if stem in alias_map:
        return alias_map[stem]
    return None


def _is_json_type(val: Any, expected: str) -> bool:
    if expected == "string":
        return isinstance(val, str)
    if expected == "boolean":
        return isinstance(val, bool)
    if expected == "integer":
        return isinstance(val, int) and not isinstance(val, bool)
    if expected == "number":
        return (
            isinstance(val, (int, float))
            and not isinstance(val, bool)
            and math.isfinite(float(val))
        )
    if expected == "array":
        return isinstance(val, list)
    if expected == "object":
        return isinstance(val, dict)
    if expected == "null":
        return val is None
    return True


def _default_for_spec(spec: Any, summary_text: str) -> Any:
    if isinstance(spec, str):
        t = spec.strip().lower()
        if t == "array":
            return []
        if t == "object":
            return {}
        if t == "number":
            return 0.0
        if t == "integer":
            return 0
        if t == "boolean":
            return False
        if t == "null":
            return None
        return summary_text

    if isinstance(spec, list):
        return list(spec)

    if not isinstance(spec, dict):
        return summary_text

    if "const" in spec:
        return spec["const"]
    if "default" in spec:
        return spec["default"]
    if isinstance(spec.get("enum"), list) and spec["enum"]:
        return spec["enum"][0]

    for comb in ("anyOf", "oneOf"):
        if isinstance(spec.get(comb), list) and spec[comb]:
            return _default_for_spec(spec[comb][0], summary_text)

    if isinstance(spec.get("allOf"), list) and spec["allOf"]:
        merged: dict[str, Any] = {}
        for sub in spec["allOf"]:
            cand = _default_for_spec(sub, summary_text)
            if isinstance(cand, dict):
                merged.update(cand)
        if merged:
            return merged

    stype = spec.get("type")
    if isinstance(stype, list) and stype:
        non_null = [t for t in stype if t != "null"]
        stype = non_null[0] if non_null else stype[0]

    if stype == "array":
        return []
    if stype == "number":
        return 0.0
    if stype == "integer":
        return 0
    if stype == "boolean":
        return False
    if stype == "null":
        return None
    if stype == "string":
        return summary_text
    if stype == "object" or isinstance(spec.get("properties"), dict):
        obj: dict[str, Any] = {}
        props = spec.get("properties") if isinstance(spec.get("properties"), dict) else {}
        for rk in spec.get("required") or []:
            if rk in props:
                obj[rk] = _default_for_spec(props[rk], summary_text)
            else:
                obj[rk] = summary_text
        return obj
    if "type" not in spec:
        return dict(spec)
    return summary_text


def validate_schema_value(val: Any, schema: Any, path: str = "$") -> list[str]:
    errs: list[str] = []
    if isinstance(schema, str):
        t = schema.strip().lower()
        if t in {"string", "number", "integer", "boolean", "array", "object", "null"} and not _is_json_type(val, t):
            errs.append(f"{path}: expected type '{t}', got {type(val).__name__}")
        return errs

    if not isinstance(schema, dict):
        return errs

    if "const" in schema and val != schema["const"]:
        errs.append(f"{path}: expected const {schema['const']!r}")
    if isinstance(schema.get("enum"), list) and val not in schema["enum"]:
        errs.append(f"{path}: value {val!r} not in enum {schema['enum']!r}")

    stype = schema.get("type")
    if isinstance(stype, str):
        if not _is_json_type(val, stype):
            errs.append(f"{path}: expected type '{stype}', got {type(val).__name__}")
            return errs
    elif isinstance(stype, list) and stype:
        if not any(_is_json_type(val, str(t)) for t in stype):
            errs.append(f"{path}: expected one of types {stype}, got {type(val).__name__}")
            return errs

    if isinstance(val, str):
        min_len = schema.get("minLength")
        if isinstance(min_len, int) and len(val) < min_len:
            errs.append(f"{path}: string shorter than minLength={min_len}")
    elif isinstance(val, (int, float)) and not isinstance(val, bool):
        if isinstance(schema.get("minimum"), (int, float)) and val < schema["minimum"]:
            errs.append(f"{path}: {val} < minimum {schema['minimum']}")
        if isinstance(schema.get("maximum"), (int, float)) and val > schema["maximum"]:
            errs.append(f"{path}: {val} > maximum {schema['maximum']}")
    elif isinstance(val, list):
        min_items = schema.get("minItems")
        if isinstance(min_items, int) and len(val) < min_items:
            errs.append(f"{path}: array length {len(val)} < minItems={min_items}")
        if isinstance(schema.get("items"), (dict, str)):
            for idx, item in enumerate(val):
                errs.extend(validate_schema_value(item, schema["items"], f"{path}[{idx}]"))
    elif isinstance(val, dict):
        props = schema.get("properties") if isinstance(schema.get("properties"), dict) else {}
        for rk in schema.get("required") or []:
            if rk not in val:
                errs.append(f"{path}: missing required key '{rk}'")
        for k, sub in props.items():
            if k in val:
                errs.extend(validate_schema_value(val[k], sub, f"{path}.{k}"))
        if schema.get("additionalProperties") is False:
            extras = sorted(set(val.keys()) - set(props.keys()))
            if extras:
                errs.append(f"{path}: disallowed additionalProperties {extras}")

    if isinstance(schema.get("allOf"), list):
        for idx, sub in enumerate(schema["allOf"]):
            errs.extend(validate_schema_value(val, sub, f"{path}.allOf[{idx}]"))
    if isinstance(schema.get("anyOf"), list) and schema["anyOf"]:
        if not any(not validate_schema_value(val, sub, path) for sub in schema["anyOf"]):
            errs.append(f"{path}: failed anyOf constraint")
    if isinstance(schema.get("oneOf"), list) and schema["oneOf"]:
        hits = sum(1 for sub in schema["oneOf"] if not validate_schema_value(val, sub, path))
        if hits != 1:
            errs.append(f"{path}: expected exactly 1 oneOf match, got {hits}")
    if "not" in schema and not validate_schema_value(val, schema["not"], path):
        errs.append(f"{path}: matched forbidden 'not' schema")

    return errs


def _project_for_schema(cand: Any, spec: Any) -> Any:
    """Project grounded dict values to satisfy closed nested schemas without discarding real data."""
    if not isinstance(cand, dict) or not isinstance(spec, dict):
        return cand
    props = spec.get("properties") if isinstance(spec.get("properties"), dict) else {}
    if not props:
        for comb in ("anyOf", "oneOf", "allOf"):
            if isinstance(spec.get(comb), list):
                for sub in spec[comb]:
                    if isinstance(sub, dict) and isinstance(sub.get("properties"), dict):
                        props = sub["properties"]
                        break
            if props:
                break
    if not props:
        return {} if spec.get("additionalProperties") is False else dict(cand)

    disallows_extra = spec.get("additionalProperties") is False
    projected: dict[str, Any] = {}
    if disallows_extra:
        allowed_keys = set(props.keys()) | set(spec.get("required") or [])
        for k in allowed_keys:
            if k in cand:
                projected[k] = _project_for_schema(cand[k], props.get(k)) if k in props else cand[k]
    else:
        for k, v in cand.items():
            projected[k] = _project_for_schema(v, props[k]) if k in props else v
    return projected


def populate_and_validate_output_contract(
    contract: Any,
    pool: dict[str, Any],
    core_defaults: dict[str, Any],
    summary_text: str,
) -> tuple[dict[str, Any], list[str]]:
    """Populate contract-declared fields with grounded projections and validate strictly."""
    result: dict[str, Any] = {}
    props: dict[str, Any] = {}
    is_json_schema = isinstance(contract, dict) and (
        isinstance(contract.get("properties"), dict)
        or any(k in contract for k in ("type", "required", "anyOf", "oneOf", "allOf", "not", "additionalProperties"))
    )

    if isinstance(contract, dict):
        props = contract.get("properties") if isinstance(contract.get("properties"), dict) else (
            {} if is_json_schema else contract
        )
        for key, spec in props.items():
            if key in pool:
                result[key] = _project_for_schema(pool[key], spec)
            else:
                result[key] = _default_for_spec(spec, summary_text)
        if is_json_schema:
            for rk in contract.get("required") or []:
                if isinstance(rk, str) and rk not in result and rk in pool:
                    result[rk] = _project_for_schema(pool[rk], props.get(rk))
            for comb in ("anyOf", "oneOf"):
                branches = contract.get(comb)
                if not props and isinstance(branches, list) and branches and isinstance(branches[0], dict):
                    b_props = branches[0].get("properties") if isinstance(branches[0].get("properties"), dict) else {}
                    for bkey, bspec in b_props.items():
                        if bkey not in result:
                            result[bkey] = _project_for_schema(pool[bkey], bspec) if bkey in pool else _default_for_spec(bspec, summary_text)
                    for brk in branches[0].get("required") or []:
                        if isinstance(brk, str) and brk not in result and brk in pool:
                            result[brk] = pool[brk]
    elif isinstance(contract, list):
        for key in contract:
            if isinstance(key, str):
                result[key] = pool.get(key, summary_text)

    # Always retain Harbor-mandatory keys (case_id, status); honor additionalProperties=false for non-mandatory keys
    harbor_mandatory = {"case_id", "status"}
    disallows_extra = isinstance(contract, dict) and contract.get("additionalProperties") is False
    for k, v in core_defaults.items():
        if k in harbor_mandatory:
            result[k] = v
            continue
        if disallows_extra and k not in props and k not in (contract.get("required") or [] if isinstance(contract, dict) else []):
            continue
        if k in props:
            projected = _project_for_schema(v, props[k])
            if not validate_schema_value(projected, props[k], f"$.{k}"):
                result[k] = projected
            continue
        result[k] = v

    if isinstance(contract, dict):
        if is_json_schema:
            contract_errors = validate_schema_value(result, contract, "$")
        else:
            contract_errors = []
            for key, spec in props.items():
                if key not in result:
                    contract_errors.append(f"$.{key}: missing contract field")
                else:
                    contract_errors.extend(validate_schema_value(result[key], spec, f"$.{key}"))
    elif isinstance(contract, list):
        contract_errors = [f"$.{k}: missing contract field" for k in contract if isinstance(k, str) and k not in result]
    else:
        contract_errors = []

    return result, contract_errors
