#!/usr/bin/env python3
"""Single Source of Truth (SSOT) shared constants, normalization, URI/slug helpers,
predicate/number utilities, and canonical RDF dataset model for `nanopublication-builder`.

Python 3.9+ standard library only.
"""

from __future__ import annotations

import hashlib
import re
from typing import Any

SCHEMA_VERSION = "1.0.0"
SKILL_VERSION = "1.1.0"
DEFAULT_BASE_NAMESPACE = "https://purl.org/nanopub/temp/bohr-np/"

CONFIDENCE_SCORES: dict[str, float] = {
    "high": 0.92,
    "medium": 0.72,
    "low": 0.45,
    "unverifiable": 0.15,
}

EVIDENCE_TYPE_ALIASES: dict[str, str] = {
    "direct": "direct_evidence",
    "direct_evidence": "direct_evidence",
    "indirect": "indirect_inference",
    "indirect_inference": "indirect_inference",
    "inference": "indirect_inference",
    "cited": "cited_claim",
    "cited_claim": "cited_claim",
    "background": "cited_claim",
    "table": "cross_modal_table_figure",
    "figure": "cross_modal_table_figure",
    "cross_modal": "cross_modal_table_figure",
    "cross_modal_table_figure": "cross_modal_table_figure",
    "unreported": "insufficient_or_unreported",
    "insufficient": "insufficient_or_unreported",
    "insufficient_or_unreported": "insufficient_or_unreported",
}

NUMBER_TOKEN_RE = re.compile(
    r"(?<![A-Za-z0-9_])(?:(?<![0-9])[-+])?\d+(?:,\d{3})*(?:\.\d+)?(?:[eE][-+]?\d+)?(?![0-9.])"
)
NUMBER_ATTACHED_RE = re.compile(
    r"(?<![0-9.])(?:(?<![0-9])[-+])?\d+(?:,\d{3})*(?:\.\d+)?(?:[eE][-+]?\d+)?(?![0-9.])"
)

RDF_NS = "http://www.w3.org/1999/02/22-rdf-syntax-ns#"
RDFS_NS = "http://www.w3.org/2000/01/rdf-schema#"
NP_NS = "http://www.nanopub.org/nschema#"
PROV_NS = "http://www.w3.org/ns/prov#"
DCT_NS = "http://purl.org/dc/terms/"
OA_NS = "http://www.w3.org/ns/oa#"
XSD_NS = "http://www.w3.org/2001/XMLSchema#"
SCIPRED_NS = "https://purl.org/nanopub/vocab/scipred#"

UNIT_ALIAS_MAP: dict[str, str] = {
    "μm": "um",
    "µm": "um",
    "micrometer": "um",
    "micrometers": "um",
    "°c": "c",
    "℃": "c",
    "ω": "ohm",
    "Ω": "ohm",
    "percent": "%",
    "pct": "%",
    "cycles": "cycles",
    "cycle": "cycles",
}

KNOWN_UNITS: set[str] = {
    "%", "percent", "pct",
    "n", "kn", "mn", "un",
    "pa", "kpa", "mpa", "gpa",
    "v", "kv", "mv", "uv",
    "a", "ma", "ua",
    "w", "kw", "mw", "uw",
    "hz", "khz", "mhz", "ghz",
    "m", "cm", "mm", "um", "nm",
    "mm/s", "cm/s", "m/s", "km/h",
    "g", "kg", "mg", "ug",
    "s", "ms", "us", "min", "h", "hr", "hrs",
    "c", "k", "db", "ohm", "cycles", "cycle",
    "w/(m*k)", "w/m*k", "w/(m·k)",
}

_NQUAD_ESCAPE_RE = re.compile(r'\\(?:[tbnrf"\'\\]|u[0-9A-Fa-f]{4}|U[0-9A-Fa-f]{8})')
_IRI_DISALLOWED_RE = re.compile(r'[\x00-\x20<>"{}|\\^`]')


def normalize_for_match(text: str) -> str:
    """Normalize whitespace, quotes, dashes, and soft hyphenation for substring alignment."""
    s = (text or "").lower()
    s = (
        s.replace("\u00a0", " ")
        .replace("\u200b", "")
        .replace("\ufeff", "")
        .replace("\u00ad", "")
        .replace("“", '"')
        .replace("”", '"')
        .replace("’", "'")
        .replace("‘", "'")
        .replace("−", "-")
        .replace("–", "-")
        .replace("—", "-")
        .replace("\u2010", "-")
        .replace("\u2011", "-")
    )
    s = re.sub(r"\s*-\s*", "-", s)
    s = re.sub(r"\s+", " ", s).strip()
    return s


def normalize_alnum(text: str) -> str:
    """Alphanumeric-only fallback normalization for minor OCR/PDF kerning whitespace differences."""
    return re.sub(r"[^a-z0-9\u4e00-\u9fff]+", "", (text or "").lower())


def extract_numbers(text: str, allow_attached_prefix: bool = False) -> list[str]:
    """Extract canonical numeric strings (e.g., '1,000' -> '1000', '4.0' -> '4', '-3.5' -> '-3.5')."""
    nums: list[str] = []
    pattern = NUMBER_ATTACHED_RE if allow_attached_prefix else NUMBER_TOKEN_RE
    for raw in pattern.findall(text or ""):
        cleaned = raw.replace(",", "").lstrip("+")
        try:
            val = float(cleaned)
            if val == 0:
                canon = "0"
            elif val.is_integer():
                canon = str(int(val))
            else:
                canon = f"{val:g}"
            nums.append(canon)
        except ValueError:
            continue
    return nums


def normalize_unit_token(unit: str) -> str:
    u = normalize_for_match(unit or "").replace(" ", "").replace("·", "*")
    u = u.replace("μ", "u").replace("µ", "u").replace("°c", "c").replace("℃", "c").replace("Ω", "ohm").replace("ω", "ohm")
    return UNIT_ALIAS_MAP.get(u, u)


def _normalize_text_for_units(text: str) -> str:
    s = normalize_for_match(text or "")
    s = s.replace("μ", "u").replace("µ", "u").replace("°c", "c").replace("℃", "c").replace("Ω", "ohm").replace("ω", "ohm").replace("·", "*")
    s = re.sub(r"\bpercent\b|\bpct\b", "%", s)
    return s


def unit_appears_in_text(unit: str, text: str) -> bool:
    """Check whether a normalized scientific unit appears as a proper unit token in text."""
    norm_u = normalize_unit_token(unit)
    if not norm_u:
        return True
    norm_t = _normalize_text_for_units(text)
    if norm_u == "%":
        return bool(re.search(r"(?:\d\s*%|(?<![a-z])%(?![a-z]))", norm_t))
    if norm_u == "cycles":
        return bool(re.search(r"(?<![a-z'])cycles?(?![a-z])", norm_t))
    return bool(re.search(rf"(?<![a-z']){re.escape(norm_u)}(?![a-z])", norm_t))


def _canon_num_str(raw: str) -> str | None:
    cleaned = raw.replace(",", "").lstrip("+")
    try:
        val = float(cleaned)
    except ValueError:
        return None
    if val == 0:
        return "0"
    return str(int(val)) if val.is_integer() else f"{val:g}"


def number_paired_with_unit(canon_num: str, unit: str, text: str) -> bool:
    """Verify that canon_num appears in text paired with `unit` (not attached to a conflicting unit)."""
    norm_u = normalize_unit_token(unit)
    if not norm_u:
        return True
    norm_t = _normalize_text_for_units(text)
    occurrences = [m for m in NUMBER_ATTACHED_RE.finditer(norm_t) if _canon_num_str(m.group(0)) == canon_num]
    if not occurrences:
        return False

    for m in occurrences:
        tail = norm_t[m.end() : m.end() + 48]
        # Stop window at sentence boundary or coordinating break (not comma inside numbers)
        clause = re.split(r"[.;!?。！？]|,\s*(?:which|whereas|while|and\s+the)\b", tail, maxsplit=1)[0]
        # Check the first non-connector unit token immediately following the number
        imm = re.match(r"^\s*([a-z%][a-z0-9/*()^-]{0,14})", clause)
        if imm:
            tok = UNIT_ALIAS_MAP.get(imm.group(1), imm.group(1))
            if tok == norm_u or (norm_u == "cycles" and tok in {"cycle", "cycles"}):
                return True
            # If the immediately following token is a DIFFERENT known unit (e.g. '20 kv' when looking for 'n'), reject this occurrence
            if tok in KNOWN_UNITS and tok != norm_u:
                continue
        # Otherwise check within the clause window (handles '10,000 attachment cycles' and '1.5 to 3.5 kv')
        if unit_appears_in_text(norm_u, clause):
            # Ensure no conflicting unit precedes norm_u inside this short clause
            pos_u = re.search(
                r"(?:\d\s*%|(?<![a-z])%(?![a-z]))" if norm_u == "%" else rf"(?<![a-z']){re.escape(norm_u)}(?![a-z])",
                clause,
            )
            if pos_u:
                prefix = clause[: pos_u.start()]
                has_other_unit = any(
                    re.search(rf"(?<![a-z']){re.escape(ku)}(?![a-z])", prefix)
                    for ku in KNOWN_UNITS
                    if ku != norm_u and not (norm_u == "cycles" and ku == "cycle")
                )
                if not has_other_unit:
                    return True
    return False


def deep_merge_dicts(base: dict[str, Any], overlay: dict[str, Any]) -> dict[str, Any]:
    """Recursively merge `overlay` onto a shallow copy of `base` without clobbering sibling keys."""
    out = dict(base)
    for k, v in overlay.items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = deep_merge_dicts(out[k], v)
        else:
            out[k] = v
    return out


def is_valid_iri(iri: str) -> bool:
    """Validate basic RFC 3987 / RDF 1.1 IRI lexical constraints."""
    if not iri or _IRI_DISALLOWED_RE.search(iri):
        return False
    return ":" in iri


def validate_nquad_line_strict(line: str) -> bool:
    """Strictly validate one RDF 1.1 N-Quads line including IRI chars and string literal escapes."""
    m = re.match(
        r'^<([^>]*)>\s+<([^>]*)>\s+(?:<([^>]*)>|"((?:[^"\\]|\\.)*)"(?:\^\^<([^>]*)>|@([a-zA-Z]+(?:-[a-zA-Z0-9]+)*))?)\s+<([^>]*)>\s+\.$',
        line,
    )
    if not m:
        return False
    s_iri, p_iri, o_iri, lit_body, dt_iri, _lang, g_iri = m.groups()
    if not (is_valid_iri(s_iri) and is_valid_iri(p_iri) and is_valid_iri(g_iri)):
        return False
    if o_iri is not None:
        return is_valid_iri(o_iri)
    if dt_iri is not None and not is_valid_iri(dt_iri):
        return False
    if lit_body is not None:
        if any(ord(ch) < 0x20 for ch in lit_body):
            return False
        # Verify every backslash introduces a valid N-Quads escape sequence
        stripped = _NQUAD_ESCAPE_RE.sub("", lit_body)
        if "\\" in stripped:
            return False
    return True


def quote_matches_text(quote: str, text: str) -> bool:
    """Match evidence_quote against passage text without allowing alnum fallback to corrupt numbers."""
    if not quote or not text:
        return False
    if quote in text:
        return True
    if normalize_for_match(quote) in normalize_for_match(text):
        return True
    if len(quote) >= 20 and normalize_alnum(quote) in normalize_alnum(text):
        # Guard against punctuation deletion collapsing e.g. '1.5' into '15'
        q_nums = set(extract_numbers(quote, allow_attached_prefix=True))
        t_nums = set(extract_numbers(text, allow_attached_prefix=True))
        if q_nums <= t_nums:
            return True
    return False


def locate_char_span(quote: str, passage_text: str) -> list[int] | None:
    """Deterministically locate [start, end] char offsets of quote inside passage_text."""
    if not quote or not passage_text:
        return None
    idx = passage_text.find(quote)
    if idx != -1:
        return [idx, idx + len(quote)]
    idx_ci = passage_text.lower().find(quote.lower())
    if idx_ci != -1:
        return [idx_ci, idx_ci + len(quote)]
    tokens = [re.escape(tok) for tok in re.split(r"\s+", quote.strip()) if tok]
    if 2 <= len(tokens) <= 45:
        m = re.search(r"\s+".join(tokens), passage_text, flags=re.IGNORECASE)
        if m:
            return [m.start(), m.end()]
    return None


def safe_slug(text: str, max_len: int = 48) -> str:
    """Create a collision-free ASCII URI slug; non-ASCII labels receive a deterministic hash suffix."""
    raw = (text or "").strip()
    ascii_part = re.sub(r"[^a-z0-9]+", "-", raw.lower()).strip("-")
    digest = hashlib.sha256(raw.encode("utf-8")).hexdigest()[:8] if raw else "00000000"
    if not ascii_part:
        return f"entity-{digest}"
    # Append short hash whenever input has non-ASCII characters or exceeds max_len to avoid collisions
    has_non_ascii = any(ord(ch) > 127 for ch in raw)
    if has_non_ascii or len(ascii_part) > max_len:
        prefix = ascii_part[: max(8, max_len - 9)].rstrip("-")
        return f"{prefix}-{digest}" if prefix else f"entity-{digest}"
    return ascii_part


def safe_uri(raw: str, fallback_base: str = DEFAULT_BASE_NAMESPACE) -> str:
    """Ensure a valid RFC-safe HTTP(S)/URN URI with no whitespace or illegal delimiters."""
    s = (raw or "").strip()
    if s.startswith(("http://", "https://", "urn:")):
        # Sanitize illegal IRI/RDF delimiters if any slipped in
        return re.sub(r'[\s<>"\{\}\|\\\^`]+', "-", s)
    if s.startswith("local:") and len(s) > 6:
        slug = safe_slug(s[6:])
    else:
        slug = safe_slug(s)
    return f"{fallback_base.rstrip('/')}/{slug}"


def resolve_predicate(raw_pred: Any, vocab: dict[str, Any]) -> tuple[dict[str, Any] | None, str | None]:
    """Resolve controlled predicate strictly without silent fallback to an unrelated predicate."""
    preds = vocab.get("predicates") or {}
    if isinstance(raw_pred, dict):
        pid = str(raw_pred.get("id") or "").strip()
        surface = str(raw_pred.get("surface_form") or pid).strip()
        pol_override = raw_pred.get("polarity")
    else:
        pid = str(raw_pred or "").strip()
        surface = pid
        pol_override = None

    if not pid:
        return None, "Predicate is empty."

    cand = pid.lower().replace("-", "_").replace(" ", "_")
    chosen_id: str | None = cand if cand in preds else None

    if not chosen_id:
        pid_low = pid.lower()
        cand_space = cand.replace("_", " ")
        for k, spec in preds.items():
            aliases = [a.lower() for a in (spec.get("nl_aliases") or [])]
            if pid_low in aliases or cand_space in aliases:
                chosen_id = k
                break

    if not chosen_id:
        # Whole-phrase word-boundary match only; reject if ambiguous (>1 distinct predicate)
        pid_low = pid.lower()
        hits: list[str] = []
        for k, spec in preds.items():
            for a in spec.get("nl_aliases") or []:
                al = a.lower().strip()
                if len(al) < 4:
                    continue
                if re.search(rf"(?<![a-z0-9]){re.escape(al)}(?![a-z0-9])", pid_low):
                    hits.append(k)
                    break
        unique_hits = list(dict.fromkeys(hits))
        if len(unique_hits) == 1:
            chosen_id = unique_hits[0]
        elif len(unique_hits) > 1:
            return None, f"Ambiguous predicate '{pid}' matches multiple controlled predicates: {unique_hits}."

    if not chosen_id or chosen_id not in preds:
        return None, f"Predicate '{pid}' is not in predicate_vocabulary.json and matched no unambiguous alias."

    spec = preds[chosen_id]
    return (
        {
            "id": chosen_id,
            "uri": spec.get("uri") or f"{SCIPRED_NS}{chosen_id}",
            "polarity": pol_override or spec.get("default_polarity") or "positive",
            "direction": spec.get("direction") or "forward",
            "surface_form": surface or chosen_id.replace("_", " "),
        },
        None,
    )


def is_case_wrapper_json(data: Any) -> bool:
    """Detect whether a JSON dict is a Harbor case wrapper rather than a scientific paper."""
    if not isinstance(data, dict):
        return False
    has_paper_body = any(isinstance(data.get(k), list) and len(data.get(k)) > 0 for k in ("paragraphs", "passages", "sections", "tables"))
    if has_paper_body:
        return False
    wrapper_keys = {"case_id", "output_contract", "task", "instruction", "input_files", "expected_outputs"}
    return len(wrapper_keys & set(data.keys())) >= 1


def is_task_instruction_markdown(text: str, filename: str = "") -> bool:
    """Detect Harbor task.md / prompt spec to prevent spec-as-data contamination."""
    low_name = filename.lower()
    low_txt = (text or "").lower()
    marker_hits = sum(
        1
        for m in (
            "# runtime contract",
            "/app/output/result.json",
            "/skills/weekly-skill",
            "/input/case.json",
            "harbor技术提交约定",
            "output_contract",
        )
        if m in low_txt
    )
    if low_name == "task.md" and marker_hits >= 1:
        return True
    return marker_hits >= 3


def build_canonical_quads(np_doc: dict[str, Any]) -> list[tuple[str, str, tuple[str, Any, str | None], str]]:
    """Build ONE canonical RDF 1.1 named-graph quad dataset shared by TriG and N-Quads serializers.

    Each quad is `(s_uri, p_uri, (obj_kind, obj_val, datatype_uri), graph_uri)` where `obj_kind` is `'uri'` or `'lit'`.
    """
    base_ns = str(np_doc.get("base_namespace") or DEFAULT_BASE_NAMESPACE)
    src_doc = np_doc.get("source_document") or {}
    quads: list[tuple[str, str, tuple[str, Any, str | None], str]] = []

    def add_u(s: str, p: str, o_uri: str, g: str) -> None:
        quads.append((s, p, ("uri", o_uri, None), g))

    def add_l(s: str, p: str, val: Any, g: str, dt: str | None = None) -> None:
        if val is None:
            return
        quads.append((s, p, ("lit", val, dt), g))

    for item in np_doc.get("nanopublications") or []:
        if not isinstance(item, dict):
            continue
        np_id = item.get("np_id") or "NP-UNKNOWN"
        np_uri = safe_uri(str(item.get("uri") or (item.get("head") or {}).get("np_uri") or np_id), base_ns)
        head = item.get("head") or {}
        assertion = item.get("assertion") or {}
        prov = item.get("provenance") or {}
        pub = item.get("pubinfo") or {}

        a_g = f"{np_uri}{head.get('assertion_graph') or '#assertion'}"
        p_g = f"{np_uri}{head.get('provenance_graph') or '#provenance'}"
        i_g = f"{np_uri}{head.get('pubinfo_graph') or '#pubinfo'}"
        h_g = f"{np_uri}#Head"

        subj = assertion.get("subject") or {}
        pred = assertion.get("predicate") or {}
        obj = assertion.get("object") or {}
        cond = assertion.get("conditions_and_scope") or {}

        subj_uri = safe_uri(str(subj.get("identifier") or subj.get("label") or f"{np_id}-subj"), base_ns + "entity/")
        obj_uri = safe_uri(str(obj.get("identifier") or obj.get("label") or f"{np_id}-obj"), base_ns + "entity/")
        pred_uri = safe_uri(str(pred.get("uri") or f"{SCIPRED_NS}{pred.get('id') or 'relatedTo'}"))
        attr_src = prov.get("attributed_source") or src_doc
        src_uri = safe_uri(str(attr_src.get("source_id") or src_doc.get("source_id") or np_id), base_ns + "source/")

        # 1. Head graph
        add_u(np_uri, f"{RDF_NS}type", f"{NP_NS}Nanopublication", h_g)
        add_u(np_uri, f"{NP_NS}hasAssertion", a_g, h_g)
        add_u(np_uri, f"{NP_NS}hasProvenance", p_g, h_g)
        add_u(np_uri, f"{NP_NS}hasPublicationInfo", i_g, h_g)

        # 2. Assertion graph
        add_u(subj_uri, pred_uri, obj_uri, a_g)
        add_l(subj_uri, f"{RDFS_NS}label", subj.get("label") or "", a_g)
        add_l(subj_uri, f"{SCIPRED_NS}entityType", subj.get("entity_type") or "", a_g)
        add_l(obj_uri, f"{RDFS_NS}label", obj.get("label") or "", a_g)
        add_l(obj_uri, f"{SCIPRED_NS}entityType", obj.get("entity_type") or "", a_g)

        quant = obj.get("quantification")
        if isinstance(quant, dict):
            add_l(obj_uri, f"{SCIPRED_NS}quantOperator", quant.get("operator"), a_g)
            if quant.get("value") is not None:
                add_l(obj_uri, f"{SCIPRED_NS}quantValue", str(quant["value"]), a_g)
            if quant.get("min_value") is not None:
                add_l(obj_uri, f"{SCIPRED_NS}quantMinValue", str(quant["min_value"]), a_g)
            if quant.get("max_value") is not None:
                add_l(obj_uri, f"{SCIPRED_NS}quantMaxValue", str(quant["max_value"]), a_g)
            add_l(obj_uri, f"{SCIPRED_NS}quantUnit", quant.get("unit"), a_g)
            add_l(obj_uri, f"{SCIPRED_NS}quantRawText", quant.get("raw_text"), a_g)

        meta_uri = f"{np_uri}#assertionMeta"
        add_u(meta_uri, f"{RDF_NS}type", f"{SCIPRED_NS}ScientificAssertion", a_g)
        add_l(meta_uri, f"{SCIPRED_NS}assertionId", assertion.get("assertion_id") or f"{np_id}-A1", a_g)
        add_l(meta_uri, f"{RDFS_NS}comment", assertion.get("statement") or "", a_g)
        add_l(meta_uri, f"{SCIPRED_NS}epistemicStatus", assertion.get("epistemic_status") or "", a_g)
        add_l(meta_uri, f"{SCIPRED_NS}predicateId", pred.get("id") or "", a_g)
        add_l(meta_uri, f"{SCIPRED_NS}polarity", pred.get("polarity") or "", a_g)
        add_l(meta_uri, f"{SCIPRED_NS}scopeType", cond.get("scope_type") or "", a_g)
        for c_txt in cond.get("conditions") or []:
            add_l(meta_uri, f"{SCIPRED_NS}condition", str(c_txt), a_g)
        if cond.get("material_or_domain"):
            add_l(meta_uri, f"{SCIPRED_NS}materialOrDomain", cond.get("material_or_domain"), a_g)
        if cond.get("limitations"):
            add_l(meta_uri, f"{SCIPRED_NS}limitations", cond.get("limitations"), a_g)

        # 3. Provenance graph
        add_u(a_g, f"{PROV_NS}wasDerivedFrom", src_uri, p_g)
        add_l(a_g, f"{SCIPRED_NS}evidenceType", prov.get("evidence_type") or "", p_g)
        add_l(a_g, f"{SCIPRED_NS}confidence", prov.get("confidence") or "", p_g)
        if prov.get("confidence_score") is not None:
            add_l(a_g, f"{SCIPRED_NS}confidenceScore", str(prov["confidence_score"]), p_g, f"{XSD_NS}decimal")
        add_l(a_g, f"{SCIPRED_NS}confidenceRationale", prov.get("confidence_rationale") or "", p_g)
        add_l(a_g, f"{DCT_NS}title", attr_src.get("title") or "", p_g)
        if attr_src.get("doi"):
            add_l(a_g, f"{SCIPRED_NS}sourceDoi", attr_src.get("doi"), p_g)
        if attr_src.get("year") is not None:
            add_l(a_g, f"{SCIPRED_NS}sourceYear", str(attr_src["year"]), p_g, f"{XSD_NS}integer")
        if attr_src.get("version"):
            add_l(a_g, f"{SCIPRED_NS}sourceVersion", attr_src.get("version"), p_g)
        cited_ref = prov.get("cited_work_reference") or attr_src.get("cited_work_reference")
        if cited_ref:
            add_l(a_g, f"{SCIPRED_NS}citedWorkReference", str(cited_ref), p_g)

        for ev in prov.get("evidence_bindings") or []:
            if not isinstance(ev, dict):
                continue
            loc = ev.get("locator") or {}
            ev_uri = f"{np_uri}#{safe_slug(str(ev.get('evidence_id') or 'ev'))}"
            add_u(a_g, f"{SCIPRED_NS}hasEvidenceBinding", ev_uri, p_g)
            add_u(ev_uri, f"{RDF_NS}type", f"{OA_NS}TextQuoteSelector", p_g)
            add_l(ev_uri, f"{OA_NS}exact", ev.get("evidence_quote") or "", p_g)
            add_l(ev_uri, f"{SCIPRED_NS}passageId", ev.get("passage_id") or "", p_g)
            for sid in ev.get("sentence_ids") or []:
                add_l(ev_uri, f"{SCIPRED_NS}sentenceId", str(sid), p_g)
            if ev.get("supports_aspect"):
                add_l(ev_uri, f"{SCIPRED_NS}supportsAspect", ev.get("supports_aspect"), p_g)
            if loc.get("section"):
                add_l(ev_uri, f"{SCIPRED_NS}section", str(loc["section"]), p_g)
            if loc.get("pdf_page") is not None:
                add_l(ev_uri, f"{SCIPRED_NS}pdfPage", str(loc["pdf_page"]), p_g, f"{XSD_NS}integer")
            if loc.get("line_range"):
                add_l(ev_uri, f"{SCIPRED_NS}lineRange", str(loc["line_range"]), p_g)
            if loc.get("paragraph_id"):
                add_l(ev_uri, f"{SCIPRED_NS}paragraphId", str(loc["paragraph_id"]), p_g)
            if isinstance(ev.get("char_span"), list) and len(ev["char_span"]) == 2:
                add_l(ev_uri, f"{OA_NS}start", str(ev["char_span"][0]), p_g, f"{XSD_NS}integer")
                add_l(ev_uri, f"{OA_NS}end", str(ev["char_span"][1]), p_g, f"{XSD_NS}integer")

        # 4. PublicationInfo graph
        add_l(np_uri, f"{DCT_NS}created", pub.get("created_at") or "", i_g, f"{XSD_NS}dateTime")
        add_l(np_uri, f"{DCT_NS}creator", pub.get("creator") or "", i_g)
        add_l(np_uri, f"{DCT_NS}license", pub.get("license") or "CC-BY-4.0", i_g)
        if pub.get("skill_version"):
            add_l(np_uri, f"{SCIPRED_NS}skillVersion", pub.get("skill_version"), i_g)
        if pub.get("review_status"):
            add_l(np_uri, f"{SCIPRED_NS}reviewStatus", pub.get("review_status"), i_g)

    return quads
