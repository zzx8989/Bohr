#!/usr/bin/env python3
"""Deterministic exporter for validated Nanopublications (`nanopubs.json`).

Exports downstream-ready artifacts from ONE canonical RDF quad dataset SSOT:
1. `nanopubs.jsonld`: Standard JSON-LD 1.1 `@context` + `@graph` with 4 named subgraphs.
2. `nanopubs.trig`: Standard W3C RDF 1.1 TriG serialized from canonical quads.
3. `nanopubs.nq`: Strict W3C RDF 1.1 N-Quads serialized from the exact same canonical quads.
4. `nanopubs_report.md`: Human-verifiable Markdown table & evidence binding ledger.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any

_SCRIPT_DIR = str(Path(__file__).resolve().parent)
if _SCRIPT_DIR not in sys.path:
    sys.path.insert(0, _SCRIPT_DIR)

from nanopub_common import (
    DCT_NS,
    DEFAULT_BASE_NAMESPACE,
    NP_NS,
    OA_NS,
    PROV_NS,
    RDF_NS,
    RDFS_NS,
    SCIPRED_NS,
    XSD_NS,
    build_canonical_quads,
    is_valid_iri,
    safe_slug,
    safe_uri,
    validate_nquad_line_strict,
)


def rdf_escape_literal(value: Any) -> str:
    s = str(value if value is not None else "")
    s = (
        s.replace("\\", "\\\\")
        .replace('"', '\\"')
        .replace("\t", "\\t")
        .replace("\r", " ")
        .replace("\n", "\\n")
    )
    return f'"{s}"'


def format_rdf_object(obj_kind: str, obj_val: Any, dt_uri: str | None) -> str:
    if obj_kind == "uri":
        return f"<{safe_uri(str(obj_val))}>"
    lit = rdf_escape_literal(obj_val)
    if dt_uri:
        return f"{lit}^^<{dt_uri}>"
    return lit


def build_jsonld(np_doc: dict[str, Any]) -> dict[str, Any]:
    base_ns = str(np_doc.get("base_namespace") or DEFAULT_BASE_NAMESPACE)
    src_doc = np_doc.get("source_document") or {}
    graph_entries: list[dict[str, Any]] = []

    for item in np_doc.get("nanopublications") or []:
        if not isinstance(item, dict):
            continue
        np_id = item.get("np_id") or "NP-UNKNOWN"
        np_uri = safe_uri(str(item.get("uri") or (item.get("head") or {}).get("np_uri") or np_id), base_ns)
        head = item.get("head") or {}
        assertion = item.get("assertion") or {}
        prov = item.get("provenance") or {}
        pub = item.get("pubinfo") or {}

        a_graph = f"{np_uri}{head.get('assertion_graph') or '#assertion'}"
        p_graph = f"{np_uri}{head.get('provenance_graph') or '#provenance'}"
        i_graph = f"{np_uri}{head.get('pubinfo_graph') or '#pubinfo'}"
        h_graph = f"{np_uri}#Head"

        subj = assertion.get("subject") or {}
        pred = assertion.get("predicate") or {}
        obj = assertion.get("object") or {}
        cond = assertion.get("conditions_and_scope") or {}

        subj_uri = safe_uri(str(subj.get("identifier") or subj.get("label") or f"{np_id}-subj"), base_ns + "entity/")
        obj_uri = safe_uri(str(obj.get("identifier") or obj.get("label") or f"{np_id}-obj"), base_ns + "entity/")
        pred_uri = safe_uri(str(pred.get("uri") or f"{SCIPRED_NS}{pred.get('id') or 'relatedTo'}"))

        graph_entries.append(
            {
                "@id": h_graph,
                "@graph": [
                    {
                        "@id": np_uri,
                        "@type": "np:Nanopublication",
                        "np:hasAssertion": {"@id": a_graph},
                        "np:hasProvenance": {"@id": p_graph},
                        "np:hasPublicationInfo": {"@id": i_graph},
                    }
                ],
            }
        )

        assertion_nodes: list[dict[str, Any]] = [
            {
                "@id": subj_uri,
                "rdfs:label": subj.get("label"),
                "scipred:entityType": subj.get("entity_type"),
                pred_uri: {"@id": obj_uri},
            },
            {
                "@id": obj_uri,
                "rdfs:label": obj.get("label"),
                "scipred:entityType": obj.get("entity_type"),
                "scipred:quantification": obj.get("quantification"),
            },
            {
                "@id": f"{np_uri}#assertionMeta",
                "@type": "scipred:ScientificAssertion",
                "scipred:assertionId": assertion.get("assertion_id") or f"{np_id}-A1",
                "rdfs:comment": assertion.get("statement"),
                "scipred:epistemicStatus": assertion.get("epistemic_status"),
                "scipred:predicateId": pred.get("id"),
                "scipred:polarity": pred.get("polarity"),
                "scipred:scopeType": cond.get("scope_type"),
                "scipred:condition": cond.get("conditions") or [],
                "scipred:materialOrDomain": cond.get("material_or_domain"),
                "scipred:limitations": cond.get("limitations"),
            },
        ]
        graph_entries.append({"@id": a_graph, "@graph": assertion_nodes})

        attr_src = prov.get("attributed_source") or src_doc
        ev_nodes: list[dict[str, Any]] = []
        for ev in prov.get("evidence_bindings") or []:
            if not isinstance(ev, dict):
                continue
            loc = ev.get("locator") or {}
            ev_node: dict[str, Any] = {
                "@id": f"{np_uri}#{safe_slug(str(ev.get('evidence_id') or 'ev'))}",
                "@type": "oa:TextQuoteSelector",
                "oa:exact": ev.get("evidence_quote"),
                "scipred:passageId": ev.get("passage_id"),
                "scipred:sentenceId": ev.get("sentence_ids") or [],
                "scipred:supportsAspect": ev.get("supports_aspect"),
                "scipred:section": loc.get("section"),
                "scipred:pdfPage": loc.get("pdf_page"),
                "scipred:lineRange": loc.get("line_range"),
                "scipred:paragraphId": loc.get("paragraph_id"),
                "scipred:locator": loc,
            }
            if isinstance(ev.get("char_span"), list) and len(ev["char_span"]) == 2:
                ev_node["oa:start"] = ev["char_span"][0]
                ev_node["oa:end"] = ev["char_span"][1]
            ev_nodes.append(ev_node)
        prov_nodes: list[dict[str, Any]] = [
            {
                "@id": a_graph,
                "prov:wasDerivedFrom": {
                    "@id": safe_uri(str(attr_src.get("source_id") or src_doc.get("source_id") or np_id), base_ns + "source/")
                },
                "scipred:evidenceType": prov.get("evidence_type"),
                "scipred:confidence": prov.get("confidence"),
                "scipred:confidenceScore": prov.get("confidence_score"),
                "scipred:confidenceRationale": prov.get("confidence_rationale"),
                "dct:title": attr_src.get("title") or "",
                "scipred:sourceTitle": attr_src.get("title") or "",
                "scipred:sourceDoi": attr_src.get("doi"),
                "scipred:sourceAuthors": attr_src.get("authors") or [],
                "scipred:sourceYear": attr_src.get("year"),
                "scipred:sourceVersion": attr_src.get("version"),
                "scipred:citedWorkReference": prov.get("cited_work_reference") or attr_src.get("cited_work_reference"),
                "scipred:hasEvidenceBinding": [{"@id": n["@id"]} for n in ev_nodes],
            },
            *ev_nodes,
        ]
        graph_entries.append({"@id": p_graph, "@graph": prov_nodes})

        graph_entries.append(
            {
                "@id": i_graph,
                "@graph": [
                    {
                        "@id": np_uri,
                        "dct:created": pub.get("created_at") or "",
                        "dct:creator": pub.get("creator") or "",
                        "dct:license": pub.get("license") or "CC-BY-4.0",
                        "scipred:skillVersion": pub.get("skill_version"),
                        "scipred:reviewStatus": pub.get("review_status"),
                    }
                ],
            }
        )

    return {
        "@context": {
            "np": NP_NS,
            "prov": PROV_NS,
            "dct": DCT_NS,
            "rdfs": RDFS_NS,
            "xsd": XSD_NS,
            "oa": OA_NS,
            "scipred": SCIPRED_NS,
        },
        "@graph": graph_entries,
        "unresolved_or_rejected_claims": np_doc.get("unresolved_or_rejected_claims") or [],
    }


def build_trig_from_quads(quads: list[tuple[str, str, tuple[str, Any, str | None], str]]) -> str:
    """Serialize canonical quads into W3C RDF 1.1 TriG grouped by named graph."""
    lines: list[str] = [
        f"@prefix np: <{NP_NS}> .",
        f"@prefix prov: <{PROV_NS}> .",
        f"@prefix dct: <{DCT_NS}> .",
        f"@prefix rdfs: <{RDFS_NS}> .",
        f"@prefix xsd: <{XSD_NS}> .",
        f"@prefix oa: <{OA_NS}> .",
        f"@prefix scipred: <{SCIPRED_NS}> .",
        "",
    ]
    graphs_order: list[str] = []
    by_graph: dict[str, list[tuple[str, str, tuple[str, Any, str | None]]]] = {}
    for s, p, obj_spec, g in quads:
        if g not in by_graph:
            by_graph[g] = []
            graphs_order.append(g)
        by_graph[g].append((s, p, obj_spec))

    for g in graphs_order:
        lines.append(f"<{safe_uri(g)}> {{")
        for s, p, (o_kind, o_val, o_dt) in by_graph[g]:
            lines.append(f"  <{safe_uri(s)}> <{safe_uri(p)}> {format_rdf_object(o_kind, o_val, o_dt)} .")
        lines.append("}")
        lines.append("")
    return "\n".join(lines)


def build_nquads_from_quads(quads: list[tuple[str, str, tuple[str, Any, str | None], str]]) -> str:
    """Serialize the exact same canonical quads into strict W3C RDF 1.1 N-Quads."""
    lines = [
        f"<{safe_uri(s)}> <{safe_uri(p)}> {format_rdf_object(o_kind, o_val, o_dt)} <{safe_uri(g)}> ."
        for s, p, (o_kind, o_val, o_dt), g in quads
    ]
    return "\n".join(lines) + ("\n" if lines else "")


def build_trig(np_doc: dict[str, Any]) -> str:
    return build_trig_from_quads(build_canonical_quads(np_doc))


def build_nquads(np_doc: dict[str, Any]) -> str:
    return build_nquads_from_quads(build_canonical_quads(np_doc))


_NQUAD_STR_ESC_RE = re.compile(r'\\(?:[tbnrf"\'\\]|u[0-9A-Fa-f]{4}|U[0-9A-Fa-f]{8})')


def _scan_quoted_literal(text: str, start: int) -> tuple[str, int] | None:
    """Scan a double-quoted RDF string literal with optional ^^datatype or @lang; return (lit_token, next_idx)."""
    n = len(text)
    if start >= n or text[start] != '"':
        return None
    i = start + 1
    body_chars: list[str] = []
    while i < n:
        ch = text[i]
        if ord(ch) < 0x20:
            return None
        if ch == "\\":
            if i + 1 >= n:
                return None
            nxt = text[i + 1]
            if nxt in ('t', 'b', 'n', 'r', 'f', '"', "'", '\\'):
                body_chars.append(text[i : i + 2])
                i += 2
                continue
            if nxt == 'u' and i + 6 <= n and re.fullmatch(r"[0-9A-Fa-f]{4}", text[i + 2 : i + 6]):
                body_chars.append(text[i : i + 6])
                i += 6
                continue
            if nxt == 'U' and i + 10 <= n and re.fullmatch(r"[0-9A-Fa-f]{8}", text[i + 2 : i + 10]):
                body_chars.append(text[i : i + 10])
                i += 10
                continue
            return None
        if ch == '"':
            i += 1
            break
        body_chars.append(ch)
        i += 1
    else:
        return None

    # Verify body escapes strictly
    body_str = "".join(body_chars)
    if "\\" in _NQUAD_STR_ESC_RE.sub("", body_str):
        return None

    # Optional ^^<IRI> or ^^prefix:local or @langtag
    if text[i : i + 2] == "^^":
        i += 2
        if i < n and text[i] == "<":
            end_iri = text.find(">", i + 1)
            if end_iri == -1 or not is_valid_iri(text[i + 1 : end_iri]):
                return None
            i = end_iri + 1
        else:
            m_dt = re.match(r"([A-Za-z_][A-Za-z0-9_-]*):([A-Za-z0-9_.-]+)", text[i:])
            if not m_dt:
                return None
            i += len(m_dt.group(0))
    elif i < n and text[i] == "@":
        m_lang = re.match(r"@[a-zA-Z]+(?:-[a-zA-Z0-9]+)*", text[i:])
        if not m_lang:
            return None
        i += len(m_lang.group(0))
    return text[start:i], i


def _tokenize_and_parse_trig_block(body: str, start_idx: int, declared_prefixes: set[str]) -> tuple[int, int, str | None]:
    """Lex and grammar-parse statements inside a `{ ... }` TriG named graph block."""
    tokens: list[tuple[str, str]] = []
    i = start_idx
    n = len(body)
    closed = False
    while i < n:
        ch = body[i]
        if ch.isspace():
            i += 1
            continue
        if ch == "#":
            nl = body.find("\n", i)
            i = n if nl == -1 else nl + 1
            continue
        if ch == "}":
            closed = True
            i += 1
            break
        if ch == "{":
            return 0, i, "unexpected nested '{' inside TriG graph block"
        if ch in (".", ";", ","):
            tokens.append(("PUNCT", ch))
            i += 1
            continue
        if ch == "<":
            end_iri = body.find(">", i + 1)
            if end_iri == -1:
                return 0, i, "unclosed <IRI> in TriG block"
            iri = body[i + 1 : end_iri]
            if not is_valid_iri(iri):
                return 0, i, f"invalid IRI '<{iri}>' in TriG block"
            tokens.append(("IRI", iri))
            i = end_iri + 1
            continue
        if ch == '"':
            res = _scan_quoted_literal(body, i)
            if res is None:
                return 0, i, "malformed string literal or escape in TriG block"
            lit_tok, nxt = res
            if "^^" in lit_tok and not lit_tok.split("^^", 1)[1].startswith("<"):
                dt_pfx = lit_tok.split("^^", 1)[1].split(":", 1)[0]
                if dt_pfx not in declared_prefixes:
                    return 0, i, f"undeclared datatype prefix '{dt_pfx}:' in TriG block"
            tokens.append(("LITERAL", lit_tok))
            i = nxt
            continue
        m_pn = re.match(r"([A-Za-z_][A-Za-z0-9_-]*):((?:[A-Za-z0-9_-]+(?:\.[A-Za-z0-9_-]+)*)?)", body[i:])
        if m_pn:
            pfx = m_pn.group(1)
            if pfx not in declared_prefixes:
                return 0, i, f"undeclared prefix '{pfx}:' in TriG block"
            tokens.append(("PNAME", m_pn.group(0)))
            i += len(m_pn.group(0))
            continue
        m_num = re.match(r"[-+]?(?:\d+\.\d*|\.\d+|\d+)(?:[eE][-+]?\d+)?(?![A-Za-z0-9_])", body[i:])
        if m_num:
            tokens.append(("LITERAL", m_num.group(0)))
            i += len(m_num.group(0))
            continue
        m_kw = re.match(r"(?:a|true|false)(?![A-Za-z0-9_:])", body[i:])
        if m_kw:
            kw = m_kw.group(0)
            tokens.append(("KW_A", kw) if kw == "a" else ("LITERAL", kw))
            i += len(kw)
            continue
        return 0, i, f"unexpected token near {body[i : i + 24]!r} in TriG block"

    if not closed:
        return 0, i, "unclosed '{' in TriG block"
    if not tokens:
        return 0, i, "empty named graph block in TriG"

    # Grammar parse: one or more `subject verb objectList (';' verb objectList)* '.'` statements
    pos = 0
    nt = len(tokens)
    triple_count = 0
    while pos < nt:
        subj_kind, _ = tokens[pos]
        if subj_kind not in ("IRI", "PNAME"):
            return 0, i, f"expected subject IRI/PNAME, got {tokens[pos]}"
        pos += 1
        has_pred_obj = False
        while True:
            if pos >= nt:
                return 0, i, "unexpected end of TriG block after subject"
            vk, _ = tokens[pos]
            if vk not in ("IRI", "PNAME", "KW_A"):
                return 0, i, f"expected predicate/verb, got {tokens[pos]}"
            pos += 1
            # objectList: object (',' object)*
            while True:
                if pos >= nt or tokens[pos][0] not in ("IRI", "PNAME", "LITERAL"):
                    return 0, i, f"expected object term, got {tokens[pos] if pos < nt else 'EOF'}"
                pos += 1
                triple_count += 1
                has_pred_obj = True
                if pos < nt and tokens[pos] == ("PUNCT", ","):
                    pos += 1
                    continue
                break
            if pos < nt and tokens[pos] == ("PUNCT", ";"):
                while pos < nt and tokens[pos] == ("PUNCT", ";"):
                    pos += 1
                if pos < nt and tokens[pos] == ("PUNCT", "."):
                    break
                continue
            break
        if not has_pred_obj or pos >= nt or tokens[pos] != ("PUNCT", "."):
            return 0, i, f"expected '.' statement terminator in TriG block near {tokens[pos] if pos < nt else 'EOF'}"
        pos += 1

    return triple_count, i, None


def verify_trig_syntax(trig_text: str) -> dict[str, Any]:
    """Full statement-level RDF 1.1 TriG lexer & grammar parser (prefixes, IRIs, escapes, triples)."""
    declared_prefixes: set[str] = set()
    prefix_count = 0
    graph_count = 0
    triple_count = 0
    i = 0
    n = len(trig_text)

    while i < n:
        ch = trig_text[i]
        if ch.isspace():
            i += 1
            continue
        if ch == "#":
            nl = trig_text.find("\n", i)
            i = n if nl == -1 else nl + 1
            continue

        m_dir = re.match(r"(?:@prefix\s+([A-Za-z0-9_-]+):\s+<([^<>\s]+)>\s*\.|PREFIX\s+([A-Za-z0-9_-]+):\s+<([^<>\s]+)>)", trig_text[i:], flags=re.IGNORECASE)
        if m_dir and (trig_text[i:].startswith("@prefix") or trig_text[i:].upper().startswith("PREFIX")):
            pfx = m_dir.group(1) or m_dir.group(3)
            iri = m_dir.group(2) or m_dir.group(4)
            if not is_valid_iri(iri):
                return {"valid": False, "error": f"invalid @prefix IRI '{iri}' in TriG"}
            declared_prefixes.add(pfx)
            prefix_count += 1
            i += len(m_dir.group(0))
            continue

        m_g_iri = re.match(r"<([^<>\s]+)>\s*\{", trig_text[i:])
        m_g_pn = re.match(r"([A-Za-z_][A-Za-z0-9_-]*):([A-Za-z0-9_.-]*)\s*\{", trig_text[i:])
        if m_g_iri:
            if not is_valid_iri(m_g_iri.group(1)):
                return {"valid": False, "error": f"invalid graph IRI '<{m_g_iri.group(1)}>' in TriG"}
            blk_triples, nxt_i, err = _tokenize_and_parse_trig_block(trig_text, i + len(m_g_iri.group(0)), declared_prefixes)
            if err:
                return {"valid": False, "error": err}
            graph_count += 1
            triple_count += blk_triples
            i = nxt_i
            continue
        if m_g_pn:
            if m_g_pn.group(1) not in declared_prefixes:
                return {"valid": False, "error": f"undeclared graph prefix '{m_g_pn.group(1)}:' in TriG"}
            blk_triples, nxt_i, err = _tokenize_and_parse_trig_block(trig_text, i + len(m_g_pn.group(0)), declared_prefixes)
            if err:
                return {"valid": False, "error": err}
            graph_count += 1
            triple_count += blk_triples
            i = nxt_i
            continue

        return {"valid": False, "error": f"unexpected top-level syntax in TriG near {trig_text[i : i + 32]!r}"}

    if graph_count == 0:
        return {"valid": False, "error": "no named graph blocks found in TriG"}
    return {
        "valid": True,
        "prefix_count": prefix_count,
        "named_graph_count": graph_count,
        "parsed_triple_count": triple_count,
    }


def _expand_curie(term: str, ctx: dict[str, str]) -> str:
    if term.startswith(("http://", "https://", "urn:")):
        return term
    if ":" in term:
        pfx, local = term.split(":", 1)
        if pfx in ctx:
            return ctx[pfx] + local
    return term


def verify_jsonld_canonical_parity(
    jsonld_obj: dict[str, Any],
    canonical_quads: list[tuple[str, str, tuple[str, Any, str | None], str]],
) -> dict[str, Any]:
    """Verify that JSON-LD @graph captures every core predicate/literal/graph relation from canonical_quads."""
    ctx = jsonld_obj.get("@context") or {}
    graph_list = jsonld_obj.get("@graph") or []
    if not canonical_quads:
        return {"valid": len(graph_list) == 0, "checked_quads": 0, "missing_count": 0}

    observed_triples: set[tuple[str, str, str, str]] = set()
    for g_entry in graph_list:
        if not isinstance(g_entry, dict):
            continue
        g_id = _expand_curie(str(g_entry.get("@id") or ""), ctx)
        for node in g_entry.get("@graph") or []:
            if not isinstance(node, dict):
                continue
            s_id = _expand_curie(str(node.get("@id") or ""), ctx)
            for k, v in node.items():
                if k == "@id":
                    continue
                if k == "@type":
                    p_iri = f"{RDF_NS}type"
                    vals = v if isinstance(v, list) else [v]
                    for item in vals:
                        observed_triples.add((s_id, p_iri, _expand_curie(str(item), ctx), g_id))
                    continue
                p_iri = _expand_curie(k, ctx)
                vals = v if isinstance(v, list) else [v]
                for item in vals:
                    if isinstance(item, dict) and "@id" in item:
                        observed_triples.add((s_id, p_iri, _expand_curie(str(item["@id"]), ctx), g_id))
                    elif isinstance(item, dict):
                        # Structured convenience node (e.g. scipred:quantification / scipred:locator)
                        for sk, sv in item.items():
                            if sv is not None:
                                observed_triples.add((s_id, f"{p_iri}:{sk}", str(sv), g_id))
                    elif item is not None:
                        observed_triples.add((s_id, p_iri, str(item), g_id))

    # Map quantification / convenience fields where JSON-LD nests dict fields
    quant_field_map = {
        f"{SCIPRED_NS}quantOperator": f"{SCIPRED_NS}quantification:operator",
        f"{SCIPRED_NS}quantValue": f"{SCIPRED_NS}quantification:value",
        f"{SCIPRED_NS}quantMinValue": f"{SCIPRED_NS}quantification:min_value",
        f"{SCIPRED_NS}quantMaxValue": f"{SCIPRED_NS}quantification:max_value",
        f"{SCIPRED_NS}quantUnit": f"{SCIPRED_NS}quantification:unit",
        f"{SCIPRED_NS}quantRawText": f"{SCIPRED_NS}quantification:raw_text",
    }

    missing: list[dict[str, str]] = []
    for s, p, (o_kind, o_val, _dt), g in canonical_quads:
        s_u = safe_uri(s)
        p_u = safe_uri(p)
        g_u = safe_uri(g)
        o_str = safe_uri(str(o_val)) if o_kind == "uri" else str(o_val)
        mapped_p = quant_field_map.get(p_u, p_u)
        if (s_u, mapped_p, o_str, g_u) not in observed_triples and (s_u, p_u, o_str, g_u) not in observed_triples:
            missing.append({"s": s_u, "p": p_u, "o": o_str, "g": g_u})

    return {
        "valid": len(missing) == 0,
        "checked_quads": len(canonical_quads),
        "missing_count": len(missing),
        "missing_sample": missing[:5],
    }


def verify_rdf_roundtrip(
    trig_text: str,
    nq_text: str,
    jsonld_obj: dict[str, Any],
    canonical_quads: list[tuple[str, str, tuple[str, Any, str | None], str]],
    np_count: int,
) -> dict[str, Any]:
    """Validate TriG, N-Quads, and JSON-LD canonical parity; uses `rdflib` when installed."""
    if np_count == 0:
        return {
            "valid": False,
            "validation_backend": "none",
            "semantic_equivalence_verified": False,
            "jsonld_canonical_parity": {"valid": False, "checked_quads": 0, "missing_count": 0},
            "trig_syntax_check": {"valid": False, "error": "no nanopublications to export"},
            "nquads_line_count": 0,
            "nquads_invalid_lines": [],
            "rdflib_roundtrip": None,
        }

    trig_check = verify_trig_syntax(trig_text)
    nq_lines = [ln.strip() for ln in nq_text.splitlines() if ln.strip()]
    bad_nq = [i + 1 for i, ln in enumerate(nq_lines) if not validate_nquad_line_strict(ln)]
    jsonld_parity = verify_jsonld_canonical_parity(jsonld_obj, canonical_quads)

    rdflib_result: dict[str, Any] | None = None
    semantic_eq = False
    try:
        import rdflib  # type: ignore

        ds_trig = rdflib.Dataset()
        ds_trig.parse(data=trig_text, format="trig")
        ds_nq = rdflib.Dataset()
        ds_nq.parse(data=nq_text, format="nquads")

        def _canon_set(ds: Any) -> set[tuple[str, str, tuple[str, str, str], str]]:
            out: set[tuple[str, str, tuple[str, str, str], str]] = set()
            for s, p, o, g in ds.quads((None, None, None, None)):
                g_id = str(getattr(g, "identifier", g))
                if isinstance(o, rdflib.URIRef):
                    o_key = ("uri", str(o), "")
                else:
                    dt = str(getattr(o, "datatype", "") or "")
                    if dt == f"{XSD_NS}string":
                        dt = ""
                    o_key = ("lit", str(o), dt)
                out.add((str(s), str(p), o_key, g_id))
            return out

        q_trig = _canon_set(ds_trig)
        q_nq = _canon_set(ds_nq)
        semantic_eq = q_trig == q_nq and len(q_trig) > 0 and bool(jsonld_parity.get("valid"))
        rdflib_result = {
            "backend": "rdflib",
            "trig_parsed_quads": len(q_trig),
            "nquads_parsed_quads": len(q_nq),
            "semantic_equivalence_verified": semantic_eq,
            "valid": semantic_eq,
        }
    except ImportError:
        rdflib_result = None
    except Exception as exc:
        rdflib_result = {"backend": "rdflib", "valid": False, "semantic_equivalence_verified": False, "error": str(exc)}

    valid = (
        bool(trig_check.get("valid"))
        and (len(bad_nq) == 0)
        and (len(nq_lines) > 0)
        and bool(jsonld_parity.get("valid"))
        and (rdflib_result is None or bool(rdflib_result.get("valid")))
    )
    return {
        "valid": valid,
        "validation_backend": "rdflib+strict_parser" if rdflib_result is not None else "stdlib_strict_parser_only",
        "semantic_equivalence_verified": semantic_eq if rdflib_result is not None else False,
        "jsonld_canonical_parity": jsonld_parity,
        "note": None if rdflib_result is not None else "rdflib not installed; strict lexical/structural syntax + JSON-LD canonical parity checked.",
        "trig_syntax_check": trig_check,
        "nquads_line_count": len(nq_lines),
        "nquads_invalid_lines": bad_nq[:10],
        "rdflib_roundtrip": rdflib_result,
    }


def render_markdown_report(np_doc: dict[str, Any]) -> str:
    src = np_doc.get("source_document") or {}
    nps = np_doc.get("nanopublications") or []
    unresolved = np_doc.get("unresolved_or_rejected_claims") or []
    lines = [
        "# Nanopublication 抽取与溯源复核报告",
        "",
        f"- **源文献标识**: `{src.get('source_id')}`",
        f"- **文献标题**: {src.get('title')}",
        f"- **作者**: {', '.join(src.get('authors') or []) or '未报告'}",
        f"- **年份 / 版本**: `{src.get('year')}` / `{src.get('version')}`",
        f"- **Nanopublication 总数**: `{len(nps)}` | **未决/拒答断言数**: `{len(unresolved)}`",
        "",
        "## 1. 原子断言与证据绑定总表",
        "",
        "| ID | 主体 → 谓词 → 客体 | 成立条件与限定范围 | 证据类型 / 置信度 | 定位与原文最小引文 |",
        "|---|---|---|---|---|",
    ]
    for item in nps:
        np_id = item.get("np_id", "")
        a = item.get("assertion") or {}
        p = item.get("provenance") or {}
        subj = (a.get("subject") or {}).get("label", "")
        pred = (a.get("predicate") or {}).get("id", "")
        obj = (a.get("object") or {}).get("label", "")
        conds = "; ".join((a.get("conditions_and_scope") or {}).get("conditions") or []) or "通用/无额外条件"
        ev_type = f"{p.get('evidence_type')} / {p.get('confidence')}"
        evs = p.get("evidence_bindings") or []
        if evs and isinstance(evs[0], dict):
            loc = evs[0].get("locator") or {}
            loc_parts: list[str] = []
            if loc.get("pdf_page") is not None:
                loc_parts.append(f"p.{loc['pdf_page']}")
            elif loc.get("paragraph_id"):
                loc_parts.append(f"JATS:{loc['paragraph_id']}")
            elif loc.get("start_line") is not None:
                end_l = loc.get("end_line")
                loc_parts.append(f"L{loc['start_line']}-L{end_l}" if end_l and end_l != loc["start_line"] else f"L{loc['start_line']}")
            elif loc.get("line_range"):
                loc_parts.append(str(loc["line_range"]))
            if loc.get("section"):
                loc_parts.append(str(loc["section"]))
            if isinstance(evs[0].get("char_span"), list) and len(evs[0]["char_span"]) == 2:
                loc_parts.append(f"chars {evs[0]['char_span'][0]}..{evs[0]['char_span'][1]}")
            loc_meta = ", ".join(loc_parts) if loc_parts else "source_span"
            loc_str = f"`{evs[0].get('passage_id')}` ({loc_meta})"
            quote = str(evs[0].get("evidence_quote") or "").replace("|", "\\|")[:100]
            ev_cell = f"{loc_str}: \"{quote}\""
        else:
            ev_cell = "MISSING"
        lines.append(
            f"| `{np_id}` | {subj} → `{pred}` → {obj} | {conds.replace('|', '\\|')} | `{ev_type}` | {ev_cell} |"
        )

    lines.extend(["", "## 2. 未报告 / 无法判断 / 需人工复核断言", ""])
    if unresolved:
        for u in unresolved:
            lines.append(
                f"- **[{u.get('status')}] `{u.get('item_id')}`** ({u.get('topic_or_question')}): {u.get('reason')}"
            )
    else:
        lines.append("- 无未报告或拒答条目。")
    return "\n".join(lines) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(description="Export validated Nanopublications to JSON-LD, TriG, N-Quads, and Markdown.")
    parser.add_argument("--nanopubs", required=True, help="Path to nanopubs.json.")
    parser.add_argument("--out-jsonld", required=True, help="Output path for nanopubs.jsonld.")
    parser.add_argument("--out-trig", required=True, help="Output path for nanopubs.trig.")
    parser.add_argument("--out-nq", default=None, help="Optional output path for W3C N-Quads nanopubs.nq.")
    parser.add_argument("--out-md", required=True, help="Output path for nanopubs_report.md.")
    parser.add_argument("--out-summary", default=None, help="Optional output path for export_summary.json.")
    args = parser.parse_args()

    np_doc = json.loads(Path(args.nanopubs).read_text(encoding="utf-8-sig"))
    nps = np_doc.get("nanopublications") or []

    jsonld_obj = build_jsonld(np_doc)
    jsonld_text = json.dumps(jsonld_obj, ensure_ascii=False, indent=2)
    roundtrip = json.loads(jsonld_text)

    quads = build_canonical_quads(np_doc)
    trig_text = build_trig_from_quads(quads)
    nq_text = build_nquads_from_quads(quads)
    rdf_check = verify_rdf_roundtrip(trig_text, nq_text, roundtrip, quads, len(nps))
    jsonld_valid = isinstance(roundtrip.get("@graph"), list) and (len(roundtrip["@graph"]) > 0 if len(nps) > 0 else True)

    md_text = render_markdown_report(np_doc)

    p_jsonld = Path(args.out_jsonld)
    p_trig = Path(args.out_trig)
    p_md = Path(args.out_md)
    p_nq = Path(args.out_nq) if args.out_nq else None
    for p in [p_jsonld, p_trig, p_md] + ([p_nq] if p_nq else []):
        p.parent.mkdir(parents=True, exist_ok=True)

    p_jsonld.write_text(jsonld_text, encoding="utf-8")
    p_trig.write_text(trig_text, encoding="utf-8")
    if p_nq:
        p_nq.write_text(nq_text, encoding="utf-8")
    p_md.write_text(md_text, encoding="utf-8")

    summary = {
        "status": "ok" if (rdf_check.get("valid") and jsonld_valid) else ("no_nanopublications" if len(nps) == 0 else "export_failed"),
        "nanopublication_count": len(nps),
        "jsonld_roundtrip_valid": jsonld_valid,
        "jsonld_named_subgraphs": len(roundtrip.get("@graph") or []),
        "rdf_roundtrip_check": rdf_check,
        "trig_syntax_check": rdf_check["trig_syntax_check"],
        "out_jsonld": p_jsonld.as_posix(),
        "out_trig": p_trig.as_posix(),
        "out_nq": p_nq.as_posix() if p_nq else None,
        "out_md": p_md.as_posix(),
    }
    if args.out_summary:
        p_sum = Path(args.out_summary)
        p_sum.parent.mkdir(parents=True, exist_ok=True)
        p_sum.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")

    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0 if summary["status"] == "ok" else 1


if __name__ == "__main__":
    sys.exit(main())
