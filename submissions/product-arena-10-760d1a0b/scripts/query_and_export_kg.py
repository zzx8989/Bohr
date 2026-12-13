#!/usr/bin/env python3
"""Execute structured graph queries on a validated Literature Knowledge Graph and export GraphML & Markdown reports.

Capabilities:
1. Executes >= 3 real graph queries (`--queries queries.json` or built-in 4-query scientific suite):
   - `cross_paper_concept_and_boundary`: Traverses shared concepts across distinct `source_id`s down to
     paper-specific instances, conditions, metrics, findings, and `non_merged_boundaries`.
   - `multi_hop_mechanism_to_finding`: Finds multi-hop directed paths from `method`/`material`/`task` to
     `metric`/`finding`/`condition`, filtering out `cited_work_mention` when `primary_only=True`.
   - `conflict_and_undetermined_audit`: Surfaces `contradicts` relations, `in_source_conflicts`,
     `unreported_items`, `background_citation` vs `direct_experimental` boundaries, and `undetermined_relations`.
   - `provenance_and_role_audit`: Traces ego-subgraphs or role-stratified claims (`author_primary_work`
     vs `cited_work_mention`) back to exact `(source_id, paragraph_id, short_quote)` and JATS XML formulas.
2. Exports standard `knowledge_graph.graphml` (XML GraphML 1.0 loadable by NetworkX / Gephi / Cytoscape),
   `query_results.json`, and `kg_and_queries_report.md`.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections import deque
from pathlib import Path
from typing import Any
from xml.sax.saxutils import escape as xml_escape

from kg_common import ALLOWED_QUERY_TYPES, dump_strict_json, load_strict_json, write_text_lf


def build_default_queries(kg: dict[str, Any]) -> list[dict[str, Any]]:
    """Construct 4 tailored queries grounded in the actual graph structure when no custom file is given."""
    merged = kg.get("alignment_ledger", {}).get("merged_concepts", [])
    concept_kw = merged[0].get("canonical_name", "") if merged else ""
    return [
        {
            "query_id": "Q1",
            "title": "Cross-Paper Shared Concept vs. Non-Merged Physical/Condition Instances",
            "question": (
                "Across the two papers, which shared scientific concepts are aligned, how do each paper's "
                "specific physical samples, experimental conditions, and measured metrics differ, and why must "
                "those instance results NOT be merged into a single conclusion?"
            ),
            "query_type": "cross_paper_concept_and_boundary",
            "parameters": {"keyword": concept_kw, "include_all_alignments": True, "max_hops": 2},
        },
        {
            "query_id": "Q2",
            "title": "Multi-Hop Method/Material -> Condition -> Metric/Finding Evidence Chains (Primary Work Only)",
            "question": (
                "What directed multi-hop evidence paths connect each paper's primary experimental methods or "
                "materials to concrete performance metrics and findings, and under what applicability conditions?"
            ),
            "query_type": "multi_hop_mechanism_to_finding",
            "parameters": {
                "start_entity_types": ["method", "material"],
                "target_entity_types": ["metric", "finding", "condition"],
                "primary_only": True,
                "max_hops": 3,
            },
        },
        {
            "query_id": "Q3",
            "title": "Conflicts, Unreported Boundaries, and Undetermined Cross-Paper Relations",
            "question": (
                "Which relationships across or within the papers are conflicting, unreported in raw attachments/figures, "
                "or strictly undetermined due to mismatched experimental conditions or missing controls?"
            ),
            "query_type": "conflict_and_undetermined_audit",
            "parameters": {"include_unreported": True, "include_in_source_conflicts": True},
        },
        {
            "query_id": "Q4",
            "title": "Author Primary Experimental Claims vs. Cited Literature Mentions & XML Formula Provenance",
            "question": (
                "How are the authors' own primary experimental entities separated from cited background mentions, "
                "and how do quantitative anchors trace back to JATS paragraph_id and publisher XML formulas?"
            ),
            "query_type": "provenance_and_role_audit",
            "parameters": {"check_xml_formulas": True},
        },
    ]


def _normalize_ev_list(raw_ev: Any) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    if not isinstance(raw_ev, list):
        return out
    for idx, ev in enumerate(raw_ev, start=1):
        if not isinstance(ev, dict):
            continue
        sid = str(ev.get("source_id") or ev.get("source") or "unknown").strip()
        pid = str(ev.get("paragraph_id") or ev.get("pid") or f"p{idx}").strip()
        quote = str(ev.get("short_quote") or ev.get("quote") or "").strip()
        strength = str(ev.get("evidence_strength") or ev.get("strength") or "author_interpretation").strip()
        item = dict(ev)
        item.update(
            {
                "source_id": sid,
                "paragraph_id": pid,
                "short_quote": quote,
                "evidence_strength": strength,
                "pdf_page": ev.get("pdf_page"),
            }
        )
        out.append(item)
    return out


def normalize_kg_for_query(kg: dict[str, Any]) -> dict[str, Any]:
    """Normalize both validated KGs and raw pack-shaped KGs before querying/exporting."""
    norm = dict(kg)
    norm_nodes: list[dict[str, Any]] = []
    for idx, raw_n in enumerate(kg.get("nodes") or [], start=1):
        if not isinstance(raw_n, dict):
            continue
        nid = str(raw_n.get("id") or f"N-{idx}").strip()
        ev = _normalize_ev_list(raw_n.get("evidence"))
        sids = list(dict.fromkeys([str(s) for s in (raw_n.get("source_ids") or [e["source_id"] for e in ev]) if s]))
        n = dict(raw_n)
        n.update(
            {
                "id": nid,
                "canonical_name": str(raw_n.get("canonical_name") or raw_n.get("name") or raw_n.get("label") or nid),
                "entity_type": str(raw_n.get("entity_type") or raw_n.get("type") or "method"),
                "node_scope": str(
                    raw_n.get("node_scope")
                    or raw_n.get("scope")
                    or ("cross_paper_shared_concept" if len(sids) > 1 else "paper_specific_instance")
                ),
                "mention_role": str(
                    raw_n.get("mention_role")
                    or raw_n.get("role")
                    or ("shared_domain_concept" if len(sids) > 1 else "author_primary_work")
                ),
                "aliases": list(raw_n.get("aliases"))
                if isinstance(raw_n.get("aliases"), list)
                else ([str(raw_n["aliases"])] if isinstance(raw_n.get("aliases"), str) and raw_n["aliases"].strip() else []),
                "evidence": ev,
                "source_ids": sids,
            }
        )
        norm_nodes.append(n)

    norm_edges: list[dict[str, Any]] = []
    for idx, raw_e in enumerate(kg.get("edges") or [], start=1):
        if not isinstance(raw_e, dict):
            continue
        eid = str(raw_e.get("id") or f"E-{idx}").strip()
        ev = _normalize_ev_list(raw_e.get("evidence"))
        sids = list(dict.fromkeys([str(s) for s in (raw_e.get("source_ids") or [x["source_id"] for x in ev]) if s]))
        e = dict(raw_e)
        e.update(
            {
                "id": eid,
                "source": str(raw_e.get("source") or ""),
                "target": str(raw_e.get("target") or ""),
                "relation_type": str(raw_e.get("relation_type") or raw_e.get("rel") or "related_to"),
                "applicability_condition": str(raw_e.get("applicability_condition") or raw_e.get("condition") or ""),
                "evidence": ev,
                "source_ids": sids,
            }
        )
        norm_edges.append(e)

    ledger = dict(kg.get("alignment_ledger") or {})
    norm_merged: list[dict[str, Any]] = []
    for idx, mc in enumerate(ledger.get("merged_concepts") or [], start=1):
        if not isinstance(mc, dict):
            continue
        cid = str(mc.get("concept_node_id") or mc.get("id") or f"MC-{idx}")
        m = dict(mc)
        m.update(
            {
                "concept_node_id": cid,
                "canonical_name": str(mc.get("canonical_name") or mc.get("name") or cid),
                "entity_type": str(mc.get("entity_type") or mc.get("type") or "method"),
                "merge_basis": str(mc.get("merge_basis") or mc.get("basis") or ""),
                "supporting_evidence": _normalize_ev_list(mc.get("supporting_evidence")),
            }
        )
        norm_merged.append(m)

    norm_non_merged: list[dict[str, Any]] = []
    for idx, nm in enumerate(ledger.get("non_merged_boundaries") or [], start=1):
        if not isinstance(nm, dict):
            continue
        b = dict(nm)
        b.update(
            {
                "boundary_id": str(nm.get("boundary_id") or nm.get("id") or f"NMB-{idx}"),
                "candidate_term": str(nm.get("candidate_term") or nm.get("term") or ""),
                "kept_separate_node_ids": list(nm.get("kept_separate_node_ids") or nm.get("nodes"))
                if isinstance(nm.get("kept_separate_node_ids") or nm.get("nodes"), list)
                else [],
                "non_merge_reason": str(nm.get("non_merge_reason") or nm.get("reason") or ""),
                "comparison_dimension": str(nm.get("comparison_dimension") or nm.get("dimension") or ""),
                "boundary_explanation": str(nm.get("boundary_explanation") or nm.get("explanation") or ""),
            }
        )
        norm_non_merged.append(b)

    norm_undet: list[dict[str, Any]] = []
    for idx, ur in enumerate(kg.get("undetermined_relations") or [], start=1):
        if not isinstance(ur, dict):
            continue
        u = dict(ur)
        u.update(
            {
                "id": str(ur.get("id") or f"UNDET-{idx}"),
                "subject_node_id": ur.get("subject_node_id") or ur.get("subject"),
                "object_node_id": ur.get("object_node_id") or ur.get("object"),
                "candidate_relation": str(ur.get("candidate_relation") or ur.get("rel") or "related_to"),
                "reason_undetermined": str(ur.get("reason_undetermined") or ur.get("reason") or ""),
            }
        )
        norm_undet.append(u)

    norm["nodes"] = norm_nodes
    norm["edges"] = norm_edges
    norm["alignment_ledger"] = {"merged_concepts": norm_merged, "non_merged_boundaries": norm_non_merged}
    norm["undetermined_relations"] = norm_undet
    return norm


class GraphIndex:
    def __init__(self, kg: dict[str, Any]) -> None:
        self.kg = kg
        self.nodes: dict[str, dict[str, Any]] = {n["id"]: n for n in kg.get("nodes", [])}
        self.edges: dict[str, dict[str, Any]] = {e["id"]: e for e in kg.get("edges", [])}
        self.out_adj: dict[str, list[dict[str, Any]]] = {nid: [] for nid in self.nodes}
        self.in_adj: dict[str, list[dict[str, Any]]] = {nid: [] for nid in self.nodes}
        for e in self.edges.values():
            if e["source"] in self.out_adj:
                self.out_adj[e["source"]].append(e)
            if e["target"] in self.in_adj:
                self.in_adj[e["target"]].append(e)

    def collect_evidence(self, node_ids: set[str], edge_ids: set[str]) -> list[dict[str, Any]]:
        seen: set[tuple[str, str, str, str]] = set()
        ev_out: list[dict[str, Any]] = []
        for nid in sorted(node_ids):
            node = self.nodes.get(nid)
            if not node:
                continue
            for ev in node.get("evidence", []):
                key = (nid, ev["source_id"], ev["paragraph_id"], ev["short_quote"][:60])
                if key not in seen:
                    seen.add(key)
                    ev_out.append(
                        {
                            "element_kind": "node",
                            "element_id": nid,
                            "label": node["canonical_name"],
                            "source_id": ev["source_id"],
                            "paragraph_id": ev["paragraph_id"],
                            "pdf_page": ev.get("pdf_page"),
                            "evidence_strength": ev["evidence_strength"],
                            "short_quote": ev["short_quote"],
                            "xml_formula_context": ev.get("xml_formula_context"),
                        }
                    )
        for eid in sorted(edge_ids):
            edge = self.edges.get(eid)
            if not edge:
                continue
            for ev in edge.get("evidence", []):
                key = (eid, ev["source_id"], ev["paragraph_id"], ev["short_quote"][:60])
                if key not in seen:
                    seen.add(key)
                    ev_out.append(
                        {
                            "element_kind": "edge",
                            "element_id": eid,
                            "label": f"{edge['source']} --[{edge['relation_type']}]--> {edge['target']}",
                            "source_id": ev["source_id"],
                            "paragraph_id": ev["paragraph_id"],
                            "pdf_page": ev.get("pdf_page"),
                            "evidence_strength": ev["evidence_strength"],
                            "short_quote": ev["short_quote"],
                            "xml_formula_context": ev.get("xml_formula_context"),
                        }
                    )
        return ev_out

    def format_subgraph(self, node_ids: set[str], edge_ids: set[str], paths: list[str]) -> dict[str, Any]:
        sub_nodes = [
            {
                "id": nid,
                "canonical_name": self.nodes[nid]["canonical_name"],
                "entity_type": self.nodes[nid]["entity_type"],
                "node_scope": self.nodes[nid]["node_scope"],
                "mention_role": self.nodes[nid]["mention_role"],
                "source_ids": self.nodes[nid]["source_ids"],
                "attributes": self.nodes[nid].get("attributes", {}),
            }
            for nid in sorted(node_ids)
            if nid in self.nodes
        ]
        sub_edges = [
            {
                "id": eid,
                "source": self.edges[eid]["source"],
                "target": self.edges[eid]["target"],
                "relation_type": self.edges[eid]["relation_type"],
                "applicability_condition": self.edges[eid]["applicability_condition"],
                "source_ids": self.edges[eid]["source_ids"],
            }
            for eid in sorted(edge_ids)
            if eid in self.edges
        ]
        return {
            "node_count": len(sub_nodes),
            "edge_count": len(sub_edges),
            "node_ids": [n["id"] for n in sub_nodes],
            "edge_ids": [e["id"] for e in sub_edges],
            "nodes": sub_nodes,
            "edges": sub_edges,
            "multi_hop_paths": paths,
        }


def run_single_query(g: GraphIndex, q: dict[str, Any]) -> dict[str, Any]:
    qid = str(q.get("query_id") or "Q")
    qtype = str(q.get("query_type") or "multi_hop_mechanism_to_finding").strip()
    params = q.get("parameters") if isinstance(q.get("parameters"), dict) else {}
    kw = str(params.get("keyword") or "").strip().lower()
    raw_hops = params.get("max_hops")
    max_hops = max(0, int(raw_hops)) if raw_hops is not None else 2

    ledger = g.kg.get("alignment_ledger", {})
    all_merged = ledger.get("merged_concepts", [])
    all_non_merged = ledger.get("non_merged_boundaries", [])
    all_undet = g.kg.get("undetermined_relations", [])

    matched_nodes: set[str] = set()
    matched_edges: set[str] = set()
    paths: list[str] = []
    boundaries_hit: list[dict[str, Any]] = []
    undetermined_hit: list[dict[str, Any]] = []

    if qtype == "cross_paper_concept_and_boundary":
        include_all = bool(params.get("include_all_alignments", True))
        seed_nodes: set[str] = set()
        for mc in all_merged:
            cid = mc["concept_node_id"]
            if include_all or not kw or kw in mc["canonical_name"].lower() or any(kw in str(a).lower() for a in mc.get("merged_surface_forms", [])):
                if cid in g.nodes:
                    seed_nodes.add(cid)
        for nm in all_non_merged:
            if include_all or not kw or kw in nm["candidate_term"].lower() or kw in nm["boundary_explanation"].lower():
                boundaries_hit.append(nm)
                for kid in nm.get("kept_separate_node_ids", []):
                    if kid in g.nodes:
                        seed_nodes.add(kid)
        if not seed_nodes and kw:
            for nid, node in g.nodes.items():
                if kw in node["canonical_name"].lower() or any(kw in a.lower() for a in node.get("aliases", [])):
                    seed_nodes.add(nid)

        matched_nodes.update(seed_nodes)
        # Expand undirectedly up to max_hops around aligned concepts and separated instance nodes to capture conditions & metrics
        frontier = deque([(nid, 0) for nid in sorted(seed_nodes)])
        visited = set(seed_nodes)
        while frontier:
            curr, depth = frontier.popleft()
            if depth >= max_hops:
                continue
            for e in g.out_adj.get(curr, []) + g.in_adj.get(curr, []):
                matched_edges.add(e["id"])
                nbr = e["target"] if e["source"] == curr else e["source"]
                matched_nodes.add(nbr)
                paths.append(
                    f"{e['source']} ({g.nodes[e['source']]['canonical_name']}) "
                    f"--[{e['relation_type']} | cond: {e['applicability_condition']}]--> "
                    f"{e['target']} ({g.nodes[e['target']]['canonical_name']})"
                )
                if nbr not in visited:
                    visited.add(nbr)
                    frontier.append((nbr, depth + 1))

        paths = list(dict.fromkeys(paths))[:25]
        for ur in all_undet:
            if (
                not ur.get("subject_node_id")
                or ur.get("subject_node_id") in matched_nodes
                or ur.get("object_node_id") in matched_nodes
            ):
                undetermined_hit.append(ur)

        summary = (
            f"Aligned {len(all_merged)} shared cross-paper concept(s) across {len(g.kg.get('sources', []))} distinct papers "
            f"while preserving {len(boundaries_hit)} non-merged instance/condition boundary record(s) across "
            f"{len(matched_nodes)} subgraph nodes and {len(matched_edges)} directed edges. "
            f"Identified {len(undetermined_hit)} undetermined cross-paper relation(s) where differing experimental conditions prevent synthetic merging."
        )

    elif qtype == "multi_hop_mechanism_to_finding":
        start_types = set(params.get("start_entity_types") or ["method", "material", "task"])
        target_types = set(params.get("target_entity_types") or ["metric", "finding", "condition"])
        primary_only = bool(params.get("primary_only", True))
        source_filter = params.get("source_id")

        seeds = [
            nid
            for nid, n in g.nodes.items()
            if n["entity_type"] in start_types
            and (not primary_only or n["mention_role"] != "cited_work_mention")
            and (not source_filter or source_filter in n["source_ids"])
            and (not kw or kw in n["canonical_name"].lower() or any(kw in a.lower() for a in n.get("aliases", [])))
        ]

        for s_nid in seeds:
            queue: deque[tuple[str, list[str], list[str]]] = deque([(s_nid, [s_nid], [])])
            while queue:
                curr, n_chain, e_chain = queue.popleft()
                if len(e_chain) >= max_hops:
                    continue
                for e in g.out_adj.get(curr, []):
                    nxt = e["target"]
                    if nxt in n_chain or nxt not in g.nodes:
                        continue
                    nxt_node = g.nodes[nxt]
                    if primary_only and nxt_node["mention_role"] == "cited_work_mention":
                        continue
                    new_n_chain = n_chain + [nxt]
                    new_e_chain = e_chain + [e["id"]]
                    if nxt_node["entity_type"] in target_types:
                        matched_nodes.update(new_n_chain)
                        matched_edges.update(new_e_chain)
                        chain_str_parts = [f"{new_n_chain[0]}({g.nodes[new_n_chain[0]]['canonical_name']})"]
                        for step_i, step_eid in enumerate(new_e_chain):
                            se = g.edges[step_eid]
                            tn = g.nodes[new_n_chain[step_i + 1]]
                            chain_str_parts.append(
                                f"--[{se['relation_type']} @ {se['applicability_condition']}]--> {tn['id']}({tn['canonical_name']})"
                            )
                        paths.append(" ".join(chain_str_parts))
                    queue.append((nxt, new_n_chain, new_e_chain))

        paths = list(dict.fromkeys(paths))[:30]
        for nm in all_non_merged:
            if any(kid in matched_nodes for kid in nm.get("kept_separate_node_ids", [])):
                boundaries_hit.append(nm)
        for ur in all_undet:
            if ur.get("subject_node_id") in matched_nodes or ur.get("object_node_id") in matched_nodes:
                undetermined_hit.append(ur)

        summary = (
            f"Discovered {len(paths)} directed multi-hop path(s) connecting primary {', '.join(sorted(start_types))} "
            f"nodes to {', '.join(sorted(target_types))} nodes ({len(matched_nodes)} nodes, {len(matched_edges)} edges), "
            f"excluding cited background mentions={primary_only}."
        )

    elif qtype == "conflict_and_undetermined_audit":
        for eid, e in g.edges.items():
            if e["relation_type"] in {"contradicts", "compares_with", "outperforms"} or e.get("polarity") == "negative":
                matched_edges.add(eid)
                matched_nodes.add(e["source"])
                matched_nodes.add(e["target"])
                paths.append(
                    f"{e['source']}({g.nodes[e['source']]['canonical_name']}) "
                    f"--[{e['relation_type']} | {e['applicability_condition']}]--> "
                    f"{e['target']}({g.nodes[e['target']]['canonical_name']})"
                )
        boundaries_hit = list(all_non_merged)
        undetermined_hit = list(all_undet)
        for nm in boundaries_hit:
            for kid in nm.get("kept_separate_node_ids", []):
                if kid in g.nodes:
                    matched_nodes.add(kid)
        for ur in undetermined_hit:
            for uid in (ur.get("subject_node_id"), ur.get("object_node_id")):
                if uid and uid in g.nodes:
                    matched_nodes.add(uid)
        # Also pull direct metric/finding/condition edges attached to those boundary/undetermined nodes
        for nid in list(matched_nodes):
            for e in g.out_adj.get(nid, []):
                if e["relation_type"] in {"has_metric", "reports_finding", "requires_condition"}:
                    matched_edges.add(e["id"])
                    matched_nodes.add(e["target"])

        unrep_cnt = len(g.kg.get("unreported_items", []))
        in_conf_cnt = len(g.kg.get("in_source_conflicts", []))
        summary = (
            f"Audited conflict & uncertainty boundaries: found {len(undetermined_hit)} undetermined relation(s), "
            f"{len(boundaries_hit)} non-merged cross-paper boundary record(s), {in_conf_cnt} in-source conflict/caveat item(s), "
            f"and {unrep_cnt} unreported/out-of-package data boundary item(s)."
        )

    elif qtype == "keyword_evidence_subgraph":
        raw_kws = params.get("keywords") or ([kw] if kw else [])
        kws = [str(k).strip().lower() for k in raw_kws if str(k).strip()]
        seed_nodes = set()
        for nid, node in g.nodes.items():
            hay = " ".join(
                [str(node.get("canonical_name") or ""), str(node.get("description") or "")]
                + [str(a) for a in (node.get("aliases") or [])]
            ).lower()
            if not kws or any(k in hay for k in kws):
                seed_nodes.add(nid)
        matched_nodes.update(seed_nodes)
        frontier = deque([(nid, 0) for nid in sorted(seed_nodes)])
        visited = set(seed_nodes)
        while frontier:
            curr, depth = frontier.popleft()
            if depth >= max_hops:
                continue
            for e in g.out_adj.get(curr, []) + g.in_adj.get(curr, []):
                matched_edges.add(e["id"])
                nbr = e["target"] if e["source"] == curr else e["source"]
                matched_nodes.add(nbr)
                paths.append(
                    f"{e['source']}({g.nodes[e['source']]['canonical_name']}) "
                    f"--[{e['relation_type']} | {e['applicability_condition']}]--> "
                    f"{e['target']}({g.nodes[e['target']]['canonical_name']})"
                )
                if nbr not in visited:
                    visited.add(nbr)
                    frontier.append((nbr, depth + 1))
        paths = list(dict.fromkeys(paths))[:25]
        for nm in all_non_merged:
            if any(kid in matched_nodes for kid in nm.get("kept_separate_node_ids", [])):
                boundaries_hit.append(nm)
        for ur in all_undet:
            if ur.get("subject_node_id") in matched_nodes or ur.get("object_node_id") in matched_nodes:
                undetermined_hit.append(ur)
        summary = (
            f"Retrieved {len(matched_nodes)} node(s) and {len(matched_edges)} directed edge(s) for keyword(s) {kws or ['*']} "
            f"(within {max_hops} hops), hitting {len(boundaries_hit)} non-merged boundary record(s) and {len(undetermined_hit)} undetermined relation(s)."
        )

    elif qtype == "entity_shortest_paths":
        s_id = str(params.get("start_node_id") or "").strip()
        e_id = str(params.get("end_node_id") or "").strip()
        s_kw = str(params.get("start_keyword") or "").strip().lower()
        e_kw = str(params.get("end_keyword") or "").strip().lower()
        start_cands = [s_id] if s_id in g.nodes else [
            nid for nid, n in g.nodes.items()
            if s_kw and (s_kw in n["canonical_name"].lower() or any(s_kw in a.lower() for a in n.get("aliases", [])))
        ]
        end_cands = {e_id} if e_id in g.nodes else {
            nid for nid, n in g.nodes.items()
            if e_kw and (e_kw in n["canonical_name"].lower() or any(e_kw in a.lower() for a in n.get("aliases", [])))
        }
        for sc in start_cands:
            queue_sp: deque[tuple[str, list[str], list[str]]] = deque([(sc, [sc], [])])
            seen_sp = {sc}
            while queue_sp:
                curr, n_chain, e_chain = queue_sp.popleft()
                if len(e_chain) >= max_hops + 2:
                    continue
                for e in g.out_adj.get(curr, []) + g.in_adj.get(curr, []):
                    nxt = e["target"] if e["source"] == curr else e["source"]
                    if nxt in n_chain or nxt not in g.nodes:
                        continue
                    arrow = f"--[{e['relation_type']} | {e['applicability_condition']}]-->" if e["source"] == curr else f"<--[{e['relation_type']} | {e['applicability_condition']}]--"
                    new_n = n_chain + [nxt]
                    new_e = e_chain + [(e["id"], arrow)]
                    if nxt in end_cands:
                        matched_nodes.update(new_n)
                        matched_edges.update(eid for eid, _ in new_e)
                        parts = [f"{new_n[0]}({g.nodes[new_n[0]]['canonical_name']})"]
                        for idx_step, (_, arr) in enumerate(new_e):
                            tn = g.nodes[new_n[idx_step + 1]]
                            parts.append(f"{arr} {tn['id']}({tn['canonical_name']})")
                        paths.append(" ".join(parts))
                    elif nxt not in seen_sp:
                        seen_sp.add(nxt)
                        queue_sp.append((nxt, new_n, new_e))
        paths = list(dict.fromkeys(paths))[:20]
        for nm in all_non_merged:
            if any(kid in matched_nodes for kid in nm.get("kept_separate_node_ids", [])):
                boundaries_hit.append(nm)
        for ur in all_undet:
            if ur.get("subject_node_id") in matched_nodes or ur.get("object_node_id") in matched_nodes:
                undetermined_hit.append(ur)
        summary = (
            f"Found {len(paths)} provenance-bound path(s) connecting {start_cands[:3]} to {sorted(end_cands)[:3]} "
            f"({len(matched_nodes)} nodes, {len(matched_edges)} edges; {len(undetermined_hit)} undetermined boundary links)."
        )

    elif qtype == "provenance_and_role_audit":
        cited_nodes = [nid for nid, n in g.nodes.items() if n["mention_role"] == "cited_work_mention"]
        xml_nodes: list[str] = []
        for nid, n in g.nodes.items():
            if any(ev.get("xml_formula_context") for ev in n.get("evidence", [])):
                xml_nodes.append(nid)
            elif not kw or kw in n["canonical_name"].lower():
                if n["entity_type"] in {"finding", "metric", "researcher"}:
                    matched_nodes.add(nid)

        matched_nodes.update(cited_nodes)
        matched_nodes.update(xml_nodes)
        for nid in list(matched_nodes):
            for e in g.out_adj.get(nid, []) + g.in_adj.get(nid, []):
                matched_edges.add(e["id"])
                matched_nodes.add(e["source"])
                matched_nodes.add(e["target"])
                paths.append(
                    f"{e['source']} [{g.nodes[e['source']]['mention_role']}] "
                    f"--[{e['relation_type']}]--> {e['target']} [{g.nodes[e['target']]['mention_role']}]"
                )
        paths = list(dict.fromkeys(paths))[:25]
        summary = (
            f"Verified provenance stratification across {len(matched_nodes)} nodes: isolated {len(cited_nodes)} "
            f"cited-work mention node(s) from primary experimental claims and cross-checked {len(xml_nodes)} "
            f"node(s) anchored to JATS publisher XML inline formula/sub/superscript markup."
        )
    else:
        raise ValueError(f"Unsupported query_type '{qtype}'. Allowed: {sorted(ALLOWED_QUERY_TYPES)}")

    evidence = g.collect_evidence(matched_nodes, matched_edges)
    return {
        "query_id": qid,
        "title": q.get("title") or qid,
        "question": q.get("question") or "",
        "query_type": qtype,
        "parameters": params,
        "status": "matched" if matched_nodes else "no_direct_match_undetermined",
        "answer_summary": summary,
        "matched_subgraph": g.format_subgraph(matched_nodes, matched_edges, paths),
        "supporting_evidence": evidence,
        "non_merged_boundaries_hit": boundaries_hit,
        "undetermined_relations": undetermined_hit,
        "unreported_items_referenced": g.kg.get("unreported_items", []) if qtype == "conflict_and_undetermined_audit" else [],
        "in_source_conflicts_referenced": g.kg.get("in_source_conflicts", []) if qtype == "conflict_and_undetermined_audit" else [],
    }


def export_graphml(kg: dict[str, Any], out_path: Path) -> None:
    lines = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        '<graphml xmlns="http://graphml.graphdrawing.org/xmlns">',
        '  <key id="d0" for="node" attr.name="canonical_name" attr.type="string"/>',
        '  <key id="d1" for="node" attr.name="entity_type" attr.type="string"/>',
        '  <key id="d2" for="node" attr.name="node_scope" attr.type="string"/>',
        '  <key id="d3" for="node" attr.name="mention_role" attr.type="string"/>',
        '  <key id="d4" for="node" attr.name="source_ids" attr.type="string"/>',
        '  <key id="d5" for="node" attr.name="primary_anchor" attr.type="string"/>',
        '  <key id="e0" for="edge" attr.name="relation_type" attr.type="string"/>',
        '  <key id="e1" for="edge" attr.name="applicability_condition" attr.type="string"/>',
        '  <key id="e2" for="edge" attr.name="source_ids" attr.type="string"/>',
        '  <key id="e3" for="edge" attr.name="primary_anchor" attr.type="string"/>',
        f'  <graph id="{xml_escape(str(kg.get("case_id", "literature_kg")))}" edgedefault="directed">',
    ]
    for n in kg.get("nodes", []):
        ev0 = n["evidence"][0] if n.get("evidence") else {}
        anchor = f"{ev0.get('source_id', '')}:{ev0.get('paragraph_id', '')}"
        nid = xml_escape(str(n["id"]), {'"': "&quot;"})
        lines.extend(
            [
                f'    <node id="{nid}">',
                f'      <data key="d0">{xml_escape(str(n.get("canonical_name", "")))}</data>',
                f'      <data key="d1">{xml_escape(str(n.get("entity_type", "")))}</data>',
                f'      <data key="d2">{xml_escape(str(n.get("node_scope", "")))}</data>',
                f'      <data key="d3">{xml_escape(str(n.get("mention_role", "")))}</data>',
                f'      <data key="d4">{xml_escape(",".join(n.get("source_ids", [])))}</data>',
                f'      <data key="d5">{xml_escape(anchor)}</data>',
                "    </node>",
            ]
        )
    for e in kg.get("edges", []):
        ev0 = e["evidence"][0] if e.get("evidence") else {}
        anchor = f"{ev0.get('source_id', '')}:{ev0.get('paragraph_id', '')}"
        eid = xml_escape(str(e["id"]), {'"': "&quot;"})
        src = xml_escape(str(e["source"]), {'"': "&quot;"})
        tgt = xml_escape(str(e["target"]), {'"': "&quot;"})
        lines.extend(
            [
                f'    <edge id="{eid}" source="{src}" target="{tgt}">',
                f'      <data key="e0">{xml_escape(str(e.get("relation_type", "")))}</data>',
                f'      <data key="e1">{xml_escape(str(e.get("applicability_condition", "")))}</data>',
                f'      <data key="e2">{xml_escape(",".join(e.get("source_ids", [])))}</data>',
                f'      <data key="e3">{xml_escape(anchor)}</data>',
                "    </edge>",
            ]
        )
    lines.extend(["  </graph>", "</graphml>"])
    write_text_lf(out_path, "\n".join(lines) + "\n")


def export_jsonld(kg: dict[str, Any], out_path: Path) -> None:
    """Export standard JSON-LD 1.1 representation of the validated literature knowledge graph."""
    doc = {
        "@context": {
            "kg": "https://purl.org/bohr/litkg#",
            "prov": "http://www.w3.org/ns/prov#",
            "rdfs": "http://www.w3.org/2000/01/rdf-schema#",
            "id": "@id",
            "canonical_name": "rdfs:label",
            "entity_type": "kg:entityType",
            "node_scope": "kg:nodeScope",
            "mention_role": "kg:mentionRole",
            "relation_type": "kg:relationType",
            "applicability_condition": "kg:applicabilityCondition",
            "evidence": "prov:wasDerivedFrom",
        },
        "kg:caseId": kg.get("case_id"),
        "kg:topic": kg.get("topic"),
        "kg:sources": kg.get("sources", []),
        "kg:alignmentLedger": kg.get("alignment_ledger", {}),
        "kg:undeterminedRelations": kg.get("undetermined_relations", []),
        "@graph": [
            {
                "@id": f"kg:node/{n['id']}",
                "@type": f"kg:{n.get('entity_type', 'entity')}",
                "canonical_name": n.get("canonical_name"),
                "node_scope": n.get("node_scope"),
                "mention_role": n.get("mention_role"),
                "kg:aliases": n.get("aliases", []),
                "kg:sourceIds": n.get("source_ids", []),
                "evidence": n.get("evidence", []),
            }
            for n in kg.get("nodes", [])
        ]
        + [
            {
                "@id": f"kg:edge/{e['id']}",
                "@type": "kg:DirectedConditionalEdge",
                "kg:source": {"@id": f"kg:node/{e['source']}"},
                "kg:target": {"@id": f"kg:node/{e['target']}"},
                "relation_type": e.get("relation_type"),
                "applicability_condition": e.get("applicability_condition"),
                "evidence": e.get("evidence", []),
            }
            for e in kg.get("edges", [])
        ],
    }
    dump_strict_json(out_path, doc)


def render_mermaid_preview(kg: dict[str, Any], max_edges: int = 24) -> list[str]:
    lines = ["", "## 2.3 Concept-Instance Layered Graph Preview (Mermaid)", "", "```mermaid", "flowchart LR"]
    shown_nodes: set[str] = set()
    edge_lines: list[str] = []
    for e in (kg.get("edges") or [])[:max_edges]:
        s = str(e["source"])
        t = str(e["target"])
        rel = str(e.get("relation_type", "rel")).replace('"', "'")
        shown_nodes.add(s)
        shown_nodes.add(t)
        s_safe = re.sub(r"[^A-Za-z0-9_]", "_", s)
        t_safe = re.sub(r"[^A-Za-z0-9_]", "_", t)
        edge_lines.append(f'  {s_safe} -->|"{rel}"| {t_safe}')
    node_map = {str(n["id"]): n for n in kg.get("nodes") or []}
    for nid in sorted(shown_nodes):
        n = node_map.get(nid, {})
        safe = re.sub(r"[^A-Za-z0-9_]", "_", nid)
        lbl = f"{nid}: {str(n.get('canonical_name', nid))[:36]}".replace('"', "'")
        if n.get("node_scope") == "cross_paper_shared_concept":
            lines.append(f'  {safe}(["{lbl} [Shared]"])')
        else:
            lines.append(f'  {safe}["{lbl}"]')
    lines.extend(edge_lines)
    lines.append("```")
    return lines


def render_report_md(kg: dict[str, Any], query_bundle: dict[str, Any], is_example: bool = False) -> str:
    stats = kg.get("stats", {})
    lines: list[str] = []
    if is_example:
        lines.extend(
            [
                "> **EXAMPLE ONLY / 仅作示例参考**：本报告由 `examples/two_paper_jats_kg_example/` 最小双论文仿真示例生成，仅用于展示接口与证据核验闭环，不代表正式评测案例结果。",
                "",
            ]
        )

    lines.extend(
        [
            f"# Literature Knowledge Graph & Executed Queries Report (`{kg.get('case_id')}`)",
            "",
            f"- **Topic**: {kg.get('topic')}",
            f"- **Validation Passed**: `{kg.get('validation_passed')}`",
            f"- **Distinct Canonical Papers**: `{stats.get('distinct_paper_count', 0)}`",
            f"- **Total Nodes**: `{stats.get('node_count', 0)}` | **Total Directed Edges**: `{stats.get('edge_count', 0)}`",
            f"- **Cross-Paper Merged Concepts**: `{stats.get('merged_concept_count', 0)}` | **Non-Merged Boundaries**: `{stats.get('non_merged_boundary_count', 0)}`",
            f"- **Undetermined Relations**: `{stats.get('undetermined_relation_count', 0)}` | **Executed Queries**: `{query_bundle['executed_query_count']}`",
            "",
            "## 1. Isolated Source Metadata (Strict Per-Paper Binding)",
            "",
            "| `source_id` | Role | DOI | Title | Authors | Authentic PDF Pages? | Unified File Views |",
            "|---|---|---|---|---|---|---|",
        ]
    )
    for s in kg.get("sources", []):
        authors = ", ".join(s.get("authors", [])[:3]) + (" et al." if len(s.get("authors", [])) > 3 else "")
        views = ", ".join(f"`{v}`" for v in s.get("alternate_views", []))
        lines.append(
            f"| `{s['source_id']}` | `{s['role']}` | `{s.get('doi') or 'N/A'}` | {s.get('title') or 'N/A'} | {authors or 'N/A'} | `{s.get('has_authentic_pdf_pages')}` | {views} |"
        )

    lines.extend(
        [
            "",
            "## 2. Cross-Paper Entity Alignment Dual Ledger",
            "",
            "### 2.1 Merged Shared Concepts (`merged_concepts`)",
            "",
        ]
    )
    merged = kg.get("alignment_ledger", {}).get("merged_concepts", [])
    if merged:
        for mc in merged:
            forms = ", ".join(f"`{f}`" for f in mc.get("merged_surface_forms", []))
            sids = ", ".join(f"`{sid}`" for sid in mc.get("source_ids", []))
            lines.append(f"- **`{mc['concept_node_id']}` ({mc['canonical_name']})** [`{mc['entity_type']}`] across {sids}")
            lines.append(f"  - **Surface Forms / Aliases**: {forms}")
            lines.append(f"  - **Merge Basis**: {mc['merge_basis']}")
            for ev in mc.get("supporting_evidence", []):
                p_str = f"pdf_page={ev['pdf_page']}" if ev.get("pdf_page") is not None else "pdf_page=null (JATS)"
                lines.append(f"  - *Evidence* (`{ev['source_id']}` | `{ev['paragraph_id']}` | `{p_str}`): \"{ev['short_quote']}\"")
    else:
        lines.append("- *(No cross-paper merged concepts recorded.)*")

    lines.extend(
        [
            "",
            "### 2.2 Non-Merged Boundaries (`non_merged_boundaries` — Distinct Samples, Conditions & Findings)",
            "",
        ]
    )
    non_merged = kg.get("alignment_ledger", {}).get("non_merged_boundaries", [])
    if non_merged:
        for nm in non_merged:
            kids = ", ".join(f"`{k}`" for k in nm.get("kept_separate_node_ids", []))
            lines.append(
                f"- **`{nm['boundary_id']}` — Term `{nm['candidate_term']}`** (Kept Separate: {kids} | Reason: `{nm['non_merge_reason']}`)"
            )
            lines.append(f"  - **Dimension**: `{nm['comparison_dimension']}` — {nm['boundary_explanation']}")
    else:
        lines.append("- *(No non-merged boundaries recorded.)*")

    if kg.get("edges"):
        lines.extend(render_mermaid_preview(kg))

    lines.extend(
        [
            "",
            "## 3. Executed Graph Queries & Evidence Subgraphs",
            "",
        ]
    )
    for qr in query_bundle.get("queries", []):
        sub = qr["matched_subgraph"]
        lines.extend(
            [
                f"### {qr['query_id']}: {qr['title']} (`{qr['query_type']}`)",
                f"- **Question**: {qr['question']}",
                f"- **Answer Summary**: {qr['answer_summary']}",
                f"- **Matched Subgraph**: `{sub['node_count']}` nodes (`{', '.join(sub['node_ids'][:12])}{'...' if len(sub['node_ids']) > 12 else ''}`), `{sub['edge_count']}` directed edges",
            ]
        )
        if sub["multi_hop_paths"]:
            lines.append("- **Key Subgraph Paths**:")
            for p in sub["multi_hop_paths"][:8]:
                lines.append(f"  - `{p}`")
        if qr["supporting_evidence"]:
            lines.append("- **Verifiable Paragraph Evidence**:")
            for ev in qr["supporting_evidence"][:10]:
                p_str = f"pdf_page={ev['pdf_page']}" if ev.get("pdf_page") is not None else "pdf_page=null"
                xml_note = f" *(XML markup: `{ev['xml_formula_context'][:90]}`)*" if ev.get("xml_formula_context") else ""
                lines.append(
                    f"  - [`{ev['element_id']}` | `{ev['source_id']}` | `{ev['paragraph_id']}` | `{p_str}` | `{ev['evidence_strength']}`]: \"{ev['short_quote']}\"{xml_note}"
                )
        if qr["non_merged_boundaries_hit"]:
            lines.append("- **Non-Merged Boundaries Hit**:")
            for b in qr["non_merged_boundaries_hit"]:
                lines.append(f"  - `{b['boundary_id']}` (`{b['candidate_term']}`, `{b['non_merge_reason']}`): {b['boundary_explanation']}")
        if qr["undetermined_relations"]:
            lines.append("- **Undetermined Relations Explicitly Preserved**:")
            for u in qr["undetermined_relations"]:
                lines.append(
                    f"  - `{u['id']}` (`{u.get('subject_node_id')}` ?`{u['candidate_relation']}`? `{u.get('object_node_id')}`): {u['reason_undetermined']}"
                )
        lines.append("")

    lines.extend(["## 4. Unreported Items, In-Source Conflicts & Undetermined Relations", ""])
    for ur in kg.get("undetermined_relations", []):
        lines.append(
            f"- **[Undetermined `{ur['id']}`]** `{ur.get('subject_node_id')}` vs `{ur.get('object_node_id')}` (`{ur['candidate_relation']}`): {ur['reason_undetermined']}"
        )
    for ui in kg.get("unreported_items", []):
        if isinstance(ui, dict):
            lines.append(f"- **[Unreported]** (`{ui.get('source_id', 'corpus')}`): {ui.get('item') or ui.get('detail') or json.dumps(ui, ensure_ascii=False)}")
        else:
            lines.append(f"- **[Unreported]** {ui}")
    for ic in kg.get("in_source_conflicts", []):
        if isinstance(ic, dict):
            lines.append(f"- **[In-Source Conflict/Caveat]** (`{ic.get('source_id', 'corpus')}`): {ic.get('detail') or json.dumps(ic, ensure_ascii=False)}")
        else:
            lines.append(f"- **[In-Source Conflict/Caveat]** {ic}")

    return "\n".join(lines) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(description="Run >= 3 graph queries and export GraphML + Markdown report.")
    parser.add_argument("--kg", required=True, help="Path to validated knowledge_graph.json.")
    parser.add_argument("--queries", default=None, help="Optional JSON file specifying >= 3 queries to run.")
    parser.add_argument("--out-queries", required=True, help="Output path for query_results.json.")
    parser.add_argument("--out-graphml", required=True, help="Output path for knowledge_graph.graphml.")
    parser.add_argument("--out-jsonld", default=None, help="Optional output path for knowledge_graph.jsonld.")
    parser.add_argument("--out-md", required=True, help="Output path for kg_and_queries_report.md.")
    parser.add_argument("--example-banner", action="store_true", help="Prepend Example Only banner in Markdown report.")
    args = parser.parse_args()

    try:
        raw_kg = load_strict_json(args.kg)
    except (OSError, UnicodeDecodeError, ValueError, json.JSONDecodeError) as exc:
        print(json.dumps({"status": "error", "message": f"Failed to load KG '{args.kg}': {type(exc).__name__}: {exc}"}, ensure_ascii=False), file=sys.stderr)
        return 2
    kg = normalize_kg_for_query(raw_kg)
    defaults = build_default_queries(kg)

    queries_to_run: list[dict[str, Any]] = []
    if args.queries:
        try:
            raw_q = load_strict_json(args.queries, allow_list=True)
        except (OSError, UnicodeDecodeError, ValueError, json.JSONDecodeError) as exc:
            print(json.dumps({"status": "error", "message": f"Failed to load queries '{args.queries}': {type(exc).__name__}: {exc}"}, ensure_ascii=False), file=sys.stderr)
            return 2
        if isinstance(raw_q, dict) and isinstance(raw_q.get("queries"), list):
            queries_to_run = list(raw_q["queries"])
        elif isinstance(raw_q, list):
            queries_to_run = list(raw_q)
        else:
            print(json.dumps({"status": "error", "message": "--queries JSON must be a list or an object with a 'queries' list."}, ensure_ascii=False), file=sys.stderr)
            return 2

    if not args.queries:
        queries_to_run = list(defaults)
    else:
        # Guarantee at least 3 executed queries when custom --queries has < 3 entries
        existing_types = {q.get("query_type") for q in queries_to_run if isinstance(q, dict)}
        for dq in defaults:
            if len(queries_to_run) >= 3:
                break
            if dq["query_type"] not in existing_types:
                queries_to_run.append(dq)
        if len(queries_to_run) < 3:
            queries_to_run.extend(defaults[: 3 - len(queries_to_run)])

    g = GraphIndex(kg)
    try:
        executed = [run_single_query(g, q) for q in queries_to_run]
    except ValueError as exc:
        print(json.dumps({"status": "error", "message": f"{type(exc).__name__}: {exc}"}, ensure_ascii=False), file=sys.stderr)
        return 2

    query_bundle = {
        "case_id": kg.get("case_id"),
        "executed_query_count": len(executed),
        "queries": executed,
    }

    out_q_path = Path(args.out_queries)
    dump_strict_json(out_q_path, query_bundle)

    out_gml_path = Path(args.out_graphml)
    export_graphml(kg, out_gml_path)

    out_jsonld_path: Path | None = None
    if args.out_jsonld:
        out_jsonld_path = Path(args.out_jsonld)
        export_jsonld(kg, out_jsonld_path)

    out_md_path = Path(args.out_md)
    write_text_lf(out_md_path, render_report_md(kg, query_bundle, is_example=args.example_banner))

    print(
        json.dumps(
            {
                "status": "ok",
                "executed_query_count": len(executed),
                "queries_summary": [
                    {
                        "query_id": r["query_id"],
                        "query_type": r["query_type"],
                        "nodes": r["matched_subgraph"]["node_count"],
                        "edges": r["matched_subgraph"]["edge_count"],
                        "evidence_items": len(r["supporting_evidence"]),
                        "undetermined": len(r["undetermined_relations"]),
                    }
                    for r in executed
                ],
                "out_queries": out_q_path.as_posix(),
                "out_graphml": out_gml_path.as_posix(),
                "out_jsonld": out_jsonld_path.as_posix() if out_jsonld_path else None,
                "out_md": out_md_path.as_posix(),
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
