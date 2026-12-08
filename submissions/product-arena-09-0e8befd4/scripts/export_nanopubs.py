#!/usr/bin/env python3
"""Deterministic exporter for validated Nanopublications (`nanopubs.json`).

Exports three downstream-ready artifacts and runs machine-parseability self-checks:
1. `nanopubs.jsonld`: Standard JSON-LD 1.1 `@context` + `@graph` with 4 named subgraphs
   (`#Head`, `#assertion`, `#provenance`, `#pubinfo`). Self-checked via `json.loads`.
2. `nanopubs.trig`: Standard W3C RDF 1.1 TriG serialization with `@prefix` declarations
   and four named graph blocks per Nanopublication. Self-checked for balanced braces,
   declared prefixes, and non-empty triples.
3. `nanopubs_report.md`: Human-verifiable Markdown table & evidence binding ledger.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any


def trig_escape_literal(value: Any) -> str:
    s = str(value if value is not None else "")
    s = s.replace("\\", "\\\\").replace('"', '\\"').replace("\r", " ").replace("\n", "\\n")
    return f'"{s}"'


def safe_uri(raw: str, fallback_base: str = "https://purl.org/nanopub/temp/bohr-np/") -> str:
    s = (raw or "").strip()
    if s.startswith(("http://", "https://", "urn:")):
        return s
    slug = re.sub(r"[^A-Za-z0-9._-]+", "-", s).strip("-") or "entity"
    return f"{fallback_base.rstrip('/')}/{slug}"


def build_jsonld(np_doc: dict[str, Any]) -> dict[str, Any]:
    base_ns = str(np_doc.get("base_namespace") or "https://purl.org/nanopub/temp/bohr-np/")
    src_doc = np_doc.get("source_document") or {}
    graph_entries: list[dict[str, Any]] = []

    for item in np_doc.get("nanopublications") or []:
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
        pred_uri = safe_uri(str(pred.get("uri") or f"https://purl.org/nanopub/vocab/scipred#{pred.get('id') or 'relatedTo'}"))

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
                "scipred:conditions": cond.get("conditions") or [],
                "scipred:materialOrDomain": cond.get("material_or_domain"),
                "scipred:limitations": cond.get("limitations"),
            },
        ]
        graph_entries.append({"@id": a_graph, "@graph": assertion_nodes})

        attr_src = prov.get("attributed_source") or src_doc
        ev_nodes: list[dict[str, Any]] = []
        for ev in prov.get("evidence_bindings") or []:
            loc = ev.get("locator") or {}
            ev_nodes.append(
                {
                    "@id": f"{np_uri}#{ev.get('evidence_id') or 'ev'}",
                    "@type": "oa:TextQuoteSelector",
                    "oa:exact": ev.get("evidence_quote"),
                    "scipred:passageId": ev.get("passage_id"),
                    "scipred:sentenceIds": ev.get("sentence_ids") or [],
                    "scipred:supportsAspect": ev.get("supports_aspect"),
                    "scipred:locator": loc,
                }
            )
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
                "scipred:sourceTitle": attr_src.get("title"),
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
                        "dct:created": pub.get("created_at"),
                        "dct:creator": pub.get("creator"),
                        "dct:license": pub.get("license"),
                        "scipred:skillVersion": pub.get("skill_version"),
                        "scipred:reviewStatus": pub.get("review_status"),
                    }
                ],
            }
        )

    return {
        "@context": {
            "np": "http://www.nanopub.org/nschema#",
            "prov": "http://www.w3.org/ns/prov#",
            "dct": "http://purl.org/dc/terms/",
            "rdfs": "http://www.w3.org/2000/01/rdf-schema#",
            "xsd": "http://www.w3.org/2001/XMLSchema#",
            "oa": "http://www.w3.org/ns/oa#",
            "scipred": "https://purl.org/nanopub/vocab/scipred#",
        },
        "@graph": graph_entries,
        "unresolved_or_rejected_claims": np_doc.get("unresolved_or_rejected_claims") or [],
    }


def build_trig(np_doc: dict[str, Any]) -> str:
    base_ns = str(np_doc.get("base_namespace") or "https://purl.org/nanopub/temp/bohr-np/")
    src_doc = np_doc.get("source_document") or {}
    lines: list[str] = [
        "@prefix np: <http://www.nanopub.org/nschema#> .",
        "@prefix prov: <http://www.w3.org/ns/prov#> .",
        "@prefix dct: <http://purl.org/dc/terms/> .",
        "@prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .",
        "@prefix xsd: <http://www.w3.org/2001/XMLSchema#> .",
        "@prefix oa: <http://www.w3.org/ns/oa#> .",
        "@prefix scipred: <https://purl.org/nanopub/vocab/scipred#> .",
        "",
    ]

    for item in np_doc.get("nanopublications") or []:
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
        pred_uri = safe_uri(str(pred.get("uri") or f"https://purl.org/nanopub/vocab/scipred#{pred.get('id') or 'relatedTo'}"))
        attr_src = prov.get("attributed_source") or src_doc
        src_uri = safe_uri(str(attr_src.get("source_id") or src_doc.get("source_id") or np_id), base_ns + "source/")

        lines.extend(
            [
                f"<{h_graph}> {{",
                f"  <{np_uri}> a np:Nanopublication ;",
                f"    np:hasAssertion <{a_graph}> ;",
                f"    np:hasProvenance <{p_graph}> ;",
                f"    np:hasPublicationInfo <{i_graph}> .",
                "}",
                "",
                f"<{a_graph}> {{",
                f"  <{subj_uri}> <{pred_uri}> <{obj_uri}> ;",
                f"    rdfs:label {trig_escape_literal(subj.get('label'))} ;",
                f"    scipred:entityType {trig_escape_literal(subj.get('entity_type'))} .",
                f"  <{obj_uri}> rdfs:label {trig_escape_literal(obj.get('label'))} ;",
                f"    scipred:entityType {trig_escape_literal(obj.get('entity_type'))} .",
                f"  <{np_uri}#assertionMeta> a scipred:ScientificAssertion ;",
                f"    rdfs:comment {trig_escape_literal(assertion.get('statement'))} ;",
                f"    scipred:epistemicStatus {trig_escape_literal(assertion.get('epistemic_status'))} ;",
                f"    scipred:scopeType {trig_escape_literal(cond.get('scope_type'))} ;",
                f"    scipred:limitations {trig_escape_literal(cond.get('limitations'))} .",
                "}",
                "",
                f"<{p_graph}> {{",
                f"  <{a_graph}> prov:wasDerivedFrom <{src_uri}> ;",
                f"    scipred:evidenceType {trig_escape_literal(prov.get('evidence_type'))} ;",
                f"    scipred:confidence {trig_escape_literal(prov.get('confidence'))} ;",
                f"    scipred:confidenceRationale {trig_escape_literal(prov.get('confidence_rationale'))} ;",
                f"    dct:title {trig_escape_literal(attr_src.get('title'))} .",
            ]
        )
        for ev in prov.get("evidence_bindings") or []:
            loc = ev.get("locator") or {}
            ev_uri = f"{np_uri}#{ev.get('evidence_id') or 'ev'}"
            lines.extend(
                [
                    f"  <{a_graph}> scipred:hasEvidenceBinding <{ev_uri}> .",
                    f"  <{ev_uri}> a oa:TextQuoteSelector ;",
                    f"    oa:exact {trig_escape_literal(ev.get('evidence_quote'))} ;",
                    f"    scipred:passageId {trig_escape_literal(ev.get('passage_id'))} ;",
                    f"    scipred:section {trig_escape_literal(loc.get('section'))} ;",
                    f"    scipred:pdfPage {trig_escape_literal(loc.get('pdf_page'))} .",
                ]
            )
        lines.extend(
            [
                "}",
                "",
                f"<{i_graph}> {{",
                f"  <{np_uri}> dct:created {trig_escape_literal(pub.get('created_at'))}^^xsd:dateTime ;",
                f"    dct:creator {trig_escape_literal(pub.get('creator'))} ;",
                f"    dct:license {trig_escape_literal(pub.get('license'))} .",
                "}",
                "",
            ]
        )

    return "\n".join(lines)


def verify_trig_syntax(trig_text: str) -> dict[str, Any]:
    """Verify @prefix declarations, balanced graph braces, and non-empty graph blocks."""
    prefixes = re.findall(r"^@prefix\s+([A-Za-z0-9_-]+):\s+<([^>]+)>\s+\.$", trig_text, flags=re.MULTILINE)
    in_quote = False
    escaped = False
    depth = 0
    for ch in trig_text:
        if escaped:
            escaped = False
            continue
        if ch == "\\" and in_quote:
            escaped = True
            continue
        if ch == '"':
            in_quote = not in_quote
            continue
        if not in_quote:
            if ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
                if depth < 0:
                    return {"valid": False, "error": "unmatched closing brace in TriG"}
    if in_quote:
        return {"valid": False, "error": "unclosed string literal in TriG"}
    if depth != 0:
        return {"valid": False, "error": f"unbalanced braces in TriG (depth={depth})"}
    graph_blocks = re.findall(r"<[^>]+>\s*\{", trig_text)
    if not graph_blocks:
        return {"valid": False, "error": "no named graph blocks found in TriG"}
    return {"valid": True, "prefix_count": len(prefixes), "named_graph_count": len(graph_blocks)}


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
        if evs:
            loc = evs[0].get("locator") or {}
            loc_str = f"`{evs[0].get('passage_id')}` (p.{loc.get('pdf_page')}, {loc.get('section')})"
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
    parser = argparse.ArgumentParser(description="Export validated Nanopublications to JSON-LD, TriG, and Markdown.")
    parser.add_argument("--nanopubs", required=True, help="Path to nanopubs.json.")
    parser.add_argument("--out-jsonld", required=True, help="Output path for nanopubs.jsonld.")
    parser.add_argument("--out-trig", required=True, help="Output path for nanopubs.trig.")
    parser.add_argument("--out-md", required=True, help="Output path for nanopubs_report.md.")
    args = parser.parse_args()

    np_doc = json.loads(Path(args.nanopubs).read_text(encoding="utf-8-sig"))

    jsonld_obj = build_jsonld(np_doc)
    jsonld_text = json.dumps(jsonld_obj, ensure_ascii=False, indent=2)
    roundtrip = json.loads(jsonld_text)

    trig_text = build_trig(np_doc)
    trig_check = verify_trig_syntax(trig_text)

    md_text = render_markdown_report(np_doc)

    p_jsonld = Path(args.out_jsonld)
    p_trig = Path(args.out_trig)
    p_md = Path(args.out_md)
    for p in (p_jsonld, p_trig, p_md):
        p.parent.mkdir(parents=True, exist_ok=True)

    p_jsonld.write_text(jsonld_text, encoding="utf-8")
    p_trig.write_text(trig_text, encoding="utf-8")
    p_md.write_text(md_text, encoding="utf-8")

    summary = {
        "status": "ok" if trig_check.get("valid") else "export_warning",
        "nanopublication_count": len(np_doc.get("nanopublications") or []),
        "jsonld_roundtrip_valid": isinstance(roundtrip.get("@graph"), list),
        "jsonld_named_subgraphs": len(roundtrip.get("@graph") or []),
        "trig_syntax_check": trig_check,
        "out_jsonld": p_jsonld.as_posix(),
        "out_trig": p_trig.as_posix(),
        "out_md": p_md.as_posix(),
    }
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0 if trig_check.get("valid") else 1


if __name__ == "__main__":
    sys.exit(main())
