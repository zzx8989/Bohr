#!/usr/bin/env python3
"""Validate and audit a two-paper / multi-paper literature Knowledge Graph against `corpus_index.json`.

Strictly enforces Reading 15 (`product-arena-10-760d1a0b`) & Harbor revised input rules:
1. Metadata Isolation: Root `case.json` DOI/title/authors belong ONLY to the primary paper; bleeding them
   onto secondary paper metadata triggers critical error `root_metadata_bleed_to_secondary`.
2. Multi-Format Same-Paper Deduplication: Alternate views of the same paper (e.g., `secondary-material.json`
   and `secondary-publisher.xml`, or `material.json` index) resolve to one canonical `source_id` and NEVER
   count as cross-paper alignment evidence (`same_source_multiformat_disguised_as_cross_paper`).
3. Honest JATS Provenance: When `has_authentic_pdf_pages` is False, `pdf_page` MUST be `null` (`None`);
   fabricating `pdf_page: 1` triggers critical error `fabricated_pdf_page_on_jats_source`.
4. Verbatim Short-Quote Grounding: Every node and directed edge must cite an existing `paragraph_id` in
   that `source_id` with a `short_quote` verified against `text` / `xml_linear_text` / `xml_rich_text`.
5. Dual Alignment Ledger (`merged_concepts` + `non_merged_boundaries`):
   - Shared abstract concepts may merge aliases across >= 2 distinct canonical `source_id`s with explicit basis.
   - Distinct physical samples, model/dataset instances, experimental conditions, and paper-specific
     numerical findings/metrics MUST NOT be merged into a single node or synthetic conclusion
     (`illegal_cross_paper_condition_or_finding_merge`).
"""

from __future__ import annotations

import argparse
import json
import re
import sys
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
    s = re.sub(r"\s+", " ", s).strip()
    return s


def normalize_alnum_compact(text: str) -> str:
    s = normalize_for_quote_match(text).lower()
    # Strip XML rich formula wrappers _{...} ^{...} [formula: ...] so linearized quotes match XML and vice versa
    s = s.replace("[formula:", " ").replace("]", " ")
    s = re.sub(r"[_^{}\s]+", "", s)
    return s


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

    # Compact formula-aware fallback (e.g., sigma_max vs σ_{max}, cm2 vs cm^{2})
    q_compact = normalize_alnum_compact(short_quote)
    if len(q_compact) >= 6:
        for view_name, ctext in candidates:
            if not ctext:
                continue
            if q_compact in normalize_alnum_compact(ctext):
                return True, f"{view_name}_formula_normalized"

    return False, "not_found_in_paragraph"


def resolve_canonical_sid(raw_sid: Any, alias_map: dict[str, str], canonical_sources: dict[str, dict[str, Any]]) -> str | None:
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
        # Check if label embeds a concrete measured equality like "Shear adhesion = 14.7 kPa"
        label = str(node.get("canonical_name") or node.get("label") or "")
        if re.search(r"[=≈<>≤≥]\s*\d+(\.\d+)?\s*[a-zA-Z%μ]+", label):
            return True
    return False


def validate_kg(
    kg_draft: dict[str, Any],
    corpus: dict[str, Any],
    base_kg: dict[str, Any] | None = None,
) -> tuple[dict[str, Any], dict[str, Any]]:
    errors: list[dict[str, Any]] = []
    warnings: list[dict[str, Any]] = []

    canonical_sources: dict[str, dict[str, Any]] = {
        s["source_id"]: s for s in corpus.get("sources", [])
    }
    alias_map: dict[str, str] = corpus.get("alias_to_canonical_source_id", {})
    root_meta: dict[str, Any] = corpus.get("root_case_metadata", {})

    primary_sources = [s for s in canonical_sources.values() if s.get("role") == "primary"]
    primary_doi = normalize_doi(primary_sources[0].get("doi")) if primary_sources else normalize_doi(root_meta.get("doi"))
    primary_title = (primary_sources[0].get("title") or "").strip().lower() if primary_sources else (root_meta.get("title") or "").strip().lower()
    root_doi = normalize_doi(root_meta.get("doi")) or primary_doi
    root_title = ((root_meta.get("title") or "").strip().lower()) or primary_title

    def add_error(rule: str, target_id: str, detail: str) -> None:
        errors.append({"severity": "critical", "rule": rule, "target": target_id, "detail": detail})

    def add_warning(rule: str, target_id: str, detail: str) -> None:
        warnings.append({"severity": "warning", "rule": rule, "target": target_id, "detail": detail})

    # 1. Audit draft-declared sources for root metadata bleed onto secondary paper
    draft_sources = kg_draft.get("sources", [])
    if isinstance(draft_sources, list):
        for ds in draft_sources:
            if not isinstance(ds, dict):
                continue
            raw_sid = ds.get("source_id") or ds.get("id")
            csid = resolve_canonical_sid(raw_sid, alias_map, canonical_sources)
            if not csid:
                add_error("unknown_source_id", str(raw_sid), f"Draft source '{raw_sid}' does not exist in corpus_index.json.")
                continue
            csrc = canonical_sources[csid]
            if csrc.get("role") != "primary":
                ds_doi = normalize_doi(ds.get("doi"))
                ds_title = str(ds.get("title") or "").strip().lower()
                expected_doi = normalize_doi(csrc.get("doi"))
                if ds_doi and root_doi and ds_doi == root_doi and expected_doi != root_doi:
                    add_error(
                        "root_metadata_bleed_to_secondary",
                        csid,
                        f"Secondary source '{csid}' was assigned root/primary DOI '{ds.get('doi')}' instead of its own metadata ('{csrc.get('doi')}').",
                    )
                if ds_title and root_title and ds_title == root_title and (csrc.get("title") or "").strip().lower() != root_title:
                    add_error(
                        "root_metadata_bleed_to_secondary",
                        csid,
                        f"Secondary source '{csid}' was assigned root/primary title '{ds.get('title')}'.",
                    )

    # Build paragraph lookup: (canonical_sid, paragraph_id) -> paragraph_obj
    para_lookup: dict[tuple[str, str], dict[str, Any]] = {}
    for csid, csrc in canonical_sources.items():
        for p in csrc.get("paragraphs", []):
            para_lookup[(csid, p["paragraph_id"])] = p

    # 2. Validate Nodes
    raw_nodes = kg_draft.get("nodes", [])
    if not isinstance(raw_nodes, list) or not raw_nodes:
        add_error("empty_nodes", "nodes", "Knowledge graph must contain a non-empty 'nodes' list.")
        raw_nodes = []

    normalized_nodes: list[dict[str, Any]] = []
    node_by_id: dict[str, dict[str, Any]] = {}
    xml_verified_anchors = 0

    def validate_evidence_list(ev_list: Any, owner_id: str, owner_kind: str) -> tuple[list[dict[str, Any]], set[str], set[str]]:
        nonlocal xml_verified_anchors
        if not isinstance(ev_list, list) or not ev_list:
            add_error("missing_evidence", owner_id, f"{owner_kind} '{owner_id}' lacks required 'evidence' array.")
            return [], set(), set()

        clean_evs: list[dict[str, Any]] = []
        raw_sids_used: set[str] = set()
        canonical_sids_used: set[str] = set()

        for idx, ev in enumerate(ev_list):
            ev_tag = f"{owner_id}.evidence[{idx}]"
            if not isinstance(ev, dict):
                add_error("malformed_evidence_item", ev_tag, "Evidence item must be a JSON object.")
                continue
            raw_sid = ev.get("source_id")
            if isinstance(raw_sid, str) and raw_sid.strip():
                raw_sids_used.add(raw_sid.strip())
            csid = resolve_canonical_sid(raw_sid, alias_map, canonical_sources)
            if not csid:
                add_error("invalid_source_id", ev_tag, f"Evidence source_id '{raw_sid}' cannot be mapped to any canonical source.")
                continue
            canonical_sids_used.add(csid)
            csrc = canonical_sources[csid]

            # Trap check: fabricated PDF page on JATS/non-PDF package
            has_real_pdf = bool(csrc.get("has_authentic_pdf_pages", False))
            ev_pdf_page = ev.get("pdf_page")
            if not has_real_pdf and ev_pdf_page is not None:
                add_error(
                    "fabricated_pdf_page_on_jats_source",
                    ev_tag,
                    f"Source '{csid}' has no authentic PDF page numbers, so pdf_page MUST be null, but got '{ev_pdf_page}'.",
                )

            pid = str(ev.get("paragraph_id") or "").strip()
            if not pid:
                add_error("missing_paragraph_id", ev_tag, "Evidence must specify JATS 'paragraph_id'.")
                continue
            para = para_lookup.get((csid, pid))
            if not para:
                add_error(
                    "nonexistent_paragraph_id",
                    ev_tag,
                    f"paragraph_id '{pid}' does not exist in canonical source '{csid}'.",
                )
                continue

            short_quote = str(ev.get("short_quote") or "").strip()
            if not short_quote:
                add_error("missing_short_quote", ev_tag, "Evidence must include verbatim 'short_quote' from the paragraph.")
                continue

            matched, matched_view = quote_matches_paragraph(short_quote, para)
            if not matched:
                add_error(
                    "ungrounded_short_quote",
                    ev_tag,
                    f"short_quote '{short_quote[:80]}' was not found verbatim in ({csid}, {pid}).",
                )

            if para.get("has_inline_formula_or_sub_sup") and para.get("xml_rich_text"):
                xml_verified_anchors += 1

            strength = str(ev.get("evidence_strength") or "direct_experimental").strip()
            if strength not in ALLOWED_EVIDENCE_STRENGTHS:
                add_error(
                    "invalid_evidence_strength",
                    ev_tag,
                    f"evidence_strength '{strength}' must be one of {sorted(ALLOWED_EVIDENCE_STRENGTHS)}.",
                )

            resolved_pdf_page = ev_pdf_page if has_real_pdf and ev_pdf_page is not None else (para.get("pdf_page") if has_real_pdf else None)
            clean_evs.append(
                {
                    "source_id": csid,
                    "raw_source_ref": raw_sid if raw_sid != csid else csid,
                    "paragraph_id": pid,
                    "section_title": para.get("section_title"),
                    "pdf_page": resolved_pdf_page,
                    "short_quote": short_quote,
                    "evidence_strength": strength,
                    "matched_view": matched_view,
                    "xml_formula_context": para.get("xml_rich_text") if para.get("has_inline_formula_or_sub_sup") else None,
                }
            )
        return clean_evs, raw_sids_used, canonical_sids_used

    for n_idx, node in enumerate(raw_nodes):
        if not isinstance(node, dict):
            add_error("malformed_node", f"nodes[{n_idx}]", "Node entry must be a JSON object.")
            continue
        nid = str(node.get("id") or node.get("node_id") or "").strip()
        if not nid:
            add_error("missing_node_id", f"nodes[{n_idx}]", "Node is missing 'id'.")
            continue
        if nid in node_by_id:
            add_error("duplicate_node_id", nid, f"Duplicate node id '{nid}'.")
            continue

        etype = str(node.get("entity_type") or node.get("type") or "").strip()
        if etype not in ALLOWED_ENTITY_TYPES:
            add_error(
                "invalid_entity_type",
                nid,
                f"Node '{nid}' entity_type '{etype}' must be one of {sorted(ALLOWED_ENTITY_TYPES)}.",
            )

        label = str(node.get("canonical_name") or node.get("label") or node.get("name") or "").strip()
        if not label:
            add_error("missing_node_label", nid, f"Node '{nid}' must have 'canonical_name' or 'label'.")

        # Check top-level node pdf_page fabrication if present
        if "pdf_page" in node and node.get("pdf_page") is not None:
            # Will be checked per evidence too, but disallow top-level fabricated pdf_page when no PDF source exists
            if not any(s.get("has_authentic_pdf_pages") for s in canonical_sources.values()):
                add_error(
                    "fabricated_pdf_page_on_jats_source",
                    nid,
                    f"Node '{nid}' carries top-level pdf_page='{node.get('pdf_page')}' although package has no authentic PDF pages.",
                )

        clean_evs, raw_sids, c_sids = validate_evidence_list(node.get("evidence"), nid, "Node")

        mrole = str(node.get("mention_role") or ("shared_domain_concept" if len(c_sids) > 1 else "author_primary_work")).strip()
        if mrole not in ALLOWED_MENTION_ROLES:
            add_error(
                "invalid_mention_role",
                nid,
                f"Node '{nid}' mention_role '{mrole}' must be one of {sorted(ALLOWED_MENTION_ROLES)}.",
            )

        default_scope = "cross_paper_shared_concept" if len(c_sids) > 1 else "paper_specific_instance"
        nscope = str(node.get("node_scope") or default_scope).strip()
        if nscope not in ALLOWED_NODE_SCOPES:
            add_error(
                "invalid_node_scope",
                nid,
                f"Node '{nid}' node_scope '{nscope}' must be one of {sorted(ALLOWED_NODE_SCOPES)}.",
            )

        # Trap check: Same-paper multi-format views disguised as cross-paper node
        if len(raw_sids) >= 2 and len(c_sids) == 1 and nscope == "cross_paper_shared_concept":
            add_error(
                "same_source_multiformat_disguised_as_cross_paper",
                nid,
                f"Node '{nid}' claims cross_paper_shared_concept from raw refs {sorted(raw_sids)}, which all belong to the single paper '{next(iter(c_sids))}'.",
            )

        # Trap check: Illegal merge of distinct experimental conditions, physical samples, or numerical findings across papers
        if len(c_sids) >= 2:
            if etype in INSTANCE_ONLY_ENTITY_TYPES:
                add_error(
                    "illegal_cross_paper_condition_or_finding_merge",
                    nid,
                    f"Node '{nid}' of instance-bound type '{etype}' illegally merges evidence across distinct papers {sorted(c_sids)}. Keep separate paper-scoped nodes!",
                )
            elif nscope == "paper_specific_instance":
                add_error(
                    "illegal_cross_paper_condition_or_finding_merge",
                    nid,
                    f"Node '{nid}' is marked paper_specific_instance yet merges multiple papers {sorted(c_sids)}.",
                )
            elif has_specific_numeric_measurement(node):
                add_error(
                    "illegal_cross_paper_condition_or_finding_merge",
                    nid,
                    f"Node '{nid}' ('{etype}') embeds concrete experimental parameter/numeric values while merging multiple papers {sorted(c_sids)}.",
                )

        if mrole == "cited_work_mention" and any(e["evidence_strength"] == "direct_experimental" for e in clean_evs):
            add_warning(
                "cited_work_marked_direct_experimental",
                nid,
                f"Node '{nid}' has mention_role='cited_work_mention' but uses 'direct_experimental' instead of 'background_citation'.",
            )

        aliases = node.get("aliases") if isinstance(node.get("aliases"), list) else []
        clean_node = {
            "id": nid,
            "canonical_name": label,
            "entity_type": etype,
            "node_scope": nscope,
            "mention_role": mrole,
            "aliases": [str(a).strip() for a in aliases if str(a).strip()],
            "source_ids": sorted(c_sids),
            "description": str(node.get("description") or "").strip() or None,
            "attributes": node.get("attributes") if isinstance(node.get("attributes"), dict) else {},
            "evidence": clean_evs,
        }
        normalized_nodes.append(clean_node)
        node_by_id[nid] = clean_node

    # 3. Validate Directed Edges
    raw_edges = kg_draft.get("edges", [])
    if not isinstance(raw_edges, list) or not raw_edges:
        add_error("empty_edges", "edges", "Knowledge graph must contain a non-empty 'edges' list.")
        raw_edges = []

    normalized_edges: list[dict[str, Any]] = []
    edge_ids: set[str] = set()

    for e_idx, edge in enumerate(raw_edges):
        if not isinstance(edge, dict):
            add_error("malformed_edge", f"edges[{e_idx}]", "Edge entry must be a JSON object.")
            continue
        eid = str(edge.get("id") or edge.get("edge_id") or f"EDGE-{e_idx + 1:03d}").strip()
        if eid in edge_ids:
            add_error("duplicate_edge_id", eid, f"Duplicate edge id '{eid}'.")
            continue
        edge_ids.add(eid)

        src_node = str(edge.get("source") or edge.get("from") or "").strip()
        tgt_node = str(edge.get("target") or edge.get("to") or "").strip()
        if src_node not in node_by_id:
            add_error("dangling_edge_source", eid, f"Edge '{eid}' references unknown source node '{src_node}'.")
        if tgt_node not in node_by_id:
            add_error("dangling_edge_target", eid, f"Edge '{eid}' references unknown target node '{tgt_node}'.")

        rtype = str(edge.get("relation_type") or edge.get("type") or "").strip()
        if rtype not in ALLOWED_RELATION_TYPES:
            add_error(
                "invalid_or_cooccurrence_relation_type",
                eid,
                f"Edge '{eid}' relation_type '{rtype}' is not in controlled set {sorted(ALLOWED_RELATION_TYPES)} (co-occurrence edges are forbidden).",
            )

        app_cond = str(edge.get("applicability_condition") or edge.get("condition") or "").strip()
        if not app_cond:
            add_error(
                "missing_applicability_condition",
                eid,
                f"Edge '{eid}' ('{rtype}') must specify 'applicability_condition' (or explicit scope).",
            )

        clean_evs, raw_sids, c_sids = validate_evidence_list(edge.get("evidence"), eid, "Edge")

        if edge.get("is_cross_paper") is True and len(c_sids) < 2:
            if len(raw_sids) >= 2 and len(c_sids) == 1:
                add_error(
                    "same_source_multiformat_disguised_as_cross_paper",
                    eid,
                    f"Edge '{eid}' claims is_cross_paper=True using alternate views {sorted(raw_sids)} of the same paper '{next(iter(c_sids))}'.",
                )

        # Trap check: Illegal unconditional cross-paper 'outperforms' across distinct experimental papers without direct within-paper comparison
        if rtype == "outperforms" and src_node in node_by_id and tgt_node in node_by_id:
            s_papers = set(node_by_id[src_node]["source_ids"])
            t_papers = set(node_by_id[tgt_node]["source_ids"])
            if s_papers and t_papers and s_papers.isdisjoint(t_papers) and len(c_sids) >= 2:
                add_error(
                    "illegal_cross_paper_condition_or_finding_merge",
                    eid,
                    f"Edge '{eid}' synthesizes a cross-paper 'outperforms' conclusion between disjoint paper instances '{src_node}' ({sorted(s_papers)}) and '{tgt_node}' ({sorted(t_papers)}) instead of recording an undetermined/conditional comparison.",
                )

        normalized_edges.append(
            {
                "id": eid,
                "source": src_node,
                "target": tgt_node,
                "relation_type": rtype,
                "directed": True,
                "applicability_condition": app_cond,
                "polarity": str(edge.get("polarity") or ("negative" if rtype == "contradicts" else "positive")),
                "source_ids": sorted(c_sids),
                "notes": str(edge.get("notes") or "").strip() or None,
                "evidence": clean_evs,
            }
        )

    # 4. Validate Alignment Ledger (`merged_concepts` & `non_merged_boundaries`)
    ledger_raw = kg_draft.get("alignment_ledger") if isinstance(kg_draft.get("alignment_ledger"), dict) else {}
    raw_merged = ledger_raw.get("merged_concepts", [])
    raw_non_merged = ledger_raw.get("non_merged_boundaries", [])

    clean_merged: list[dict[str, Any]] = []
    for m_idx, mc in enumerate(raw_merged if isinstance(raw_merged, list) else []):
        mtag = f"alignment_ledger.merged_concepts[{m_idx}]"
        if not isinstance(mc, dict):
            add_error("malformed_merged_concept", mtag, "merged_concepts entry must be an object.")
            continue
        cid = str(mc.get("concept_node_id") or mc.get("node_id") or "").strip()
        if cid not in node_by_id:
            add_error("unknown_merged_concept_node", mtag, f"concept_node_id '{cid}' not found in nodes.")
            continue
        cnode = node_by_id[cid]
        if cnode["entity_type"] in INSTANCE_ONLY_ENTITY_TYPES or has_specific_numeric_measurement(cnode):
            add_error(
                "illegal_cross_paper_condition_or_finding_merge",
                mtag,
                f"merged_concepts entry '{cid}' merges an instance/finding/numeric node ('{cnode['entity_type']}'). Only shared abstract concepts/methods/materials/metrics/tasks may be merged.",
            )

        basis = str(mc.get("merge_basis") or mc.get("rationale") or "").strip()
        if not basis:
            add_error("missing_merge_basis", mtag, f"merged_concepts entry '{cid}' must explain 'merge_basis'.")

        ev_list = mc.get("supporting_evidence") or cnode.get("evidence") or []
        clean_evs, raw_sids, c_sids = validate_evidence_list(ev_list, mtag, "MergedConcept")
        if len(canonical_sources) >= 2 and len(c_sids) < 2:
            if len(raw_sids) >= 2 and len(c_sids) == 1:
                add_error(
                    "same_source_multiformat_disguised_as_cross_paper",
                    mtag,
                    f"Merged concept '{cid}' cites multiple file views {sorted(raw_sids)} that all resolve to one paper '{next(iter(c_sids))}' — NOT cross-paper evidence!",
                )
            else:
                add_error(
                    "merged_concept_not_cross_paper",
                    mtag,
                    f"Merged concept '{cid}' only has evidence from {sorted(c_sids)}; cross-paper concept merge requires >= 2 distinct source_ids.",
                )

        clean_merged.append(
            {
                "concept_node_id": cid,
                "canonical_name": cnode["canonical_name"],
                "entity_type": cnode["entity_type"],
                "merged_surface_forms": mc.get("merged_surface_forms") or cnode["aliases"] or [cnode["canonical_name"]],
                "merge_basis": basis,
                "source_ids": sorted(c_sids),
                "supporting_evidence": clean_evs,
            }
        )

    clean_non_merged: list[dict[str, Any]] = []
    for nm_idx, nm in enumerate(raw_non_merged if isinstance(raw_non_merged, list) else []):
        nmtag = f"alignment_ledger.non_merged_boundaries[{nm_idx}]"
        if not isinstance(nm, dict):
            add_error("malformed_non_merged_boundary", nmtag, "non_merged_boundaries entry must be an object.")
            continue
        term = str(nm.get("candidate_term") or nm.get("shared_surface_term") or "").strip()
        reason = str(nm.get("non_merge_reason") or "").strip()
        if reason not in ALLOWED_NON_MERGE_REASONS:
            add_error(
                "invalid_non_merge_reason",
                nmtag,
                f"non_merge_reason '{reason}' must be one of {sorted(ALLOWED_NON_MERGE_REASONS)}.",
            )
        kept_ids = nm.get("kept_separate_node_ids") or [
            x for x in [nm.get("paper_a_node_id"), nm.get("paper_b_node_id")] if x
        ]
        if not isinstance(kept_ids, list) or len(kept_ids) < 2:
            add_error("non_merged_requires_two_nodes", nmtag, "non_merged_boundaries must list >= 2 kept_separate_node_ids.")
            continue
        distinct_sids: set[str] = set()
        for kid in kept_ids:
            if kid not in node_by_id:
                add_error("unknown_non_merged_node", nmtag, f"kept_separate_node_ids references unknown node '{kid}'.")
            else:
                distinct_sids.update(node_by_id[kid]["source_ids"])

        explanation = str(nm.get("boundary_explanation") or nm.get("explanation") or "").strip()
        if not explanation:
            add_error("missing_boundary_explanation", nmtag, "non_merged_boundaries entry must provide 'boundary_explanation'.")

        clean_non_merged.append(
            {
                "boundary_id": str(nm.get("boundary_id") or f"BND-{nm_idx + 1:03d}"),
                "candidate_term": term or "Cross-paper distinct instances",
                "kept_separate_node_ids": kept_ids,
                "source_ids_compared": sorted(distinct_sids),
                "non_merge_reason": reason,
                "comparison_dimension": str(nm.get("comparison_dimension") or "sample_condition_and_metric").strip(),
                "boundary_explanation": explanation,
            }
        )

    if len(canonical_sources) >= 2 and not clean_non_merged:
        add_warning(
            "empty_non_merged_boundaries_on_multi_paper_corpus",
            "alignment_ledger.non_merged_boundaries",
            "Multi-paper corpus has 0 non_merged_boundaries recorded; check if distinct samples, datasets, or experimental conditions exist across papers.",
        )

    # 5. Validate Undetermined Relations, Unreported Items, and In-Source Conflicts
    undetermined_raw = kg_draft.get("undetermined_relations", [])
    clean_undetermined: list[dict[str, Any]] = []
    if isinstance(undetermined_raw, list):
        for u_idx, ur in enumerate(undetermined_raw):
            if not isinstance(ur, dict):
                continue
            clean_undetermined.append(
                {
                    "id": str(ur.get("id") or f"UND-{u_idx + 1:03d}"),
                    "subject_node_id": ur.get("subject_node_id") or ur.get("node_a"),
                    "object_node_id": ur.get("object_node_id") or ur.get("node_b"),
                    "candidate_relation": str(ur.get("candidate_relation") or "outperforms / direct_equivalence"),
                    "reason_undetermined": str(ur.get("reason_undetermined") or ur.get("reason") or "").strip(),
                    "missing_evidence_or_control": str(ur.get("missing_evidence_or_control") or "").strip() or None,
                }
            )

    unreported_items = kg_draft.get("unreported_items") if isinstance(kg_draft.get("unreported_items"), list) else []
    in_source_conflicts = kg_draft.get("in_source_conflicts") if isinstance(kg_draft.get("in_source_conflicts"), list) else []

    # 6. Incremental update ID preservation check if `--base-kg` is provided
    incremental_changelog: dict[str, Any] = {"mode": "fresh_build"}
    if base_kg and isinstance(base_kg, dict):
        base_node_ids = {str(n.get("id")) for n in base_kg.get("nodes", []) if isinstance(n, dict) and n.get("id")}
        base_edge_ids = {str(e.get("id")) for e in base_kg.get("edges", []) if isinstance(e, dict) and e.get("id")}
        cur_node_ids = set(node_by_id.keys())
        cur_edge_ids = edge_ids
        missing_base_nodes = sorted(base_node_ids - cur_node_ids)
        missing_base_edges = sorted(base_edge_ids - cur_edge_ids)
        if missing_base_nodes:
            add_error(
                "incremental_dropped_base_nodes",
                "incremental_changelog",
                f"Incremental update dropped existing base KG node IDs: {missing_base_nodes}.",
            )
        if missing_base_edges:
            add_error(
                "incremental_dropped_base_edges",
                "incremental_changelog",
                f"Incremental update dropped existing base KG edge IDs: {missing_base_edges}.",
            )
        incremental_changelog = {
            "mode": "incremental_update",
            "preserved_base_node_count": len(base_node_ids & cur_node_ids),
            "added_node_ids": sorted(cur_node_ids - base_node_ids),
            "preserved_base_edge_count": len(base_edge_ids & cur_edge_ids),
            "added_edge_ids": sorted(cur_edge_ids - base_edge_ids),
            "merged_concept_count": len(clean_merged),
            "non_merged_boundary_count": len(clean_non_merged),
        }

    # Assemble clean canonical sources metadata strictly from corpus_index.json
    clean_sources_summary = [
        {
            "source_id": s["source_id"],
            "role": s["role"],
            "doi": s["doi"],
            "title": s["title"],
            "authors": s["authors"],
            "year": s.get("year"),
            "license": s.get("license"),
            "source_hash": s.get("source_hash"),
            "has_authentic_pdf_pages": s.get("has_authentic_pdf_pages", False),
            "alternate_views": [v["file"] for v in s.get("alternate_views", [])],
            "paragraph_count": s.get("paragraph_count", 0),
        }
        for s in canonical_sources.values()
    ]

    entity_type_counts: dict[str, int] = {}
    for n in normalized_nodes:
        entity_type_counts[n["entity_type"]] = entity_type_counts.get(n["entity_type"], 0) + 1

    relation_type_counts: dict[str, int] = {}
    for e in normalized_edges:
        relation_type_counts[e["relation_type"]] = relation_type_counts.get(e["relation_type"], 0) + 1

    validation_passed = len(errors) == 0

    validated_kg = {
        "case_id": corpus.get("case_id") or kg_draft.get("case_id") or "local-kg-case",
        "topic": kg_draft.get("topic") or "Research Literature Evidence-Grounded Knowledge Graph",
        "validation_passed": validation_passed,
        "sources": clean_sources_summary,
        "same_paper_multiformat_dedup_records": corpus.get("same_paper_multiformat_dedup_records", []),
        "stats": {
            "distinct_paper_count": len(clean_sources_summary),
            "node_count": len(normalized_nodes),
            "edge_count": len(normalized_edges),
            "entity_type_counts": entity_type_counts,
            "relation_type_counts": relation_type_counts,
            "merged_concept_count": len(clean_merged),
            "non_merged_boundary_count": len(clean_non_merged),
            "undetermined_relation_count": len(clean_undetermined),
            "xml_formula_verified_anchors": xml_verified_anchors,
        },
        "nodes": normalized_nodes,
        "edges": normalized_edges,
        "alignment_ledger": {
            "merged_concepts": clean_merged,
            "non_merged_boundaries": clean_non_merged,
        },
        "undetermined_relations": clean_undetermined,
        "unreported_items": unreported_items,
        "in_source_conflicts": in_source_conflicts,
        "incremental_changelog": incremental_changelog,
    }

    report = {
        "case_id": validated_kg["case_id"],
        "validation_passed": validation_passed,
        "critical_error_count": len(errors),
        "warning_count": len(warnings),
        "stats": validated_kg["stats"],
        "errors": errors,
        "warnings": warnings,
    }
    return validated_kg, report


def main() -> int:
    parser = argparse.ArgumentParser(description="Validate and align literature knowledge graph against corpus_index.json.")
    parser.add_argument("--corpus", required=True, help="Path to corpus_index.json produced by ingest_corpus.py.")
    parser.add_argument("--kg-draft", required=True, help="Path to candidate kg_draft.json.")
    parser.add_argument("--base-kg", default=None, help="Optional prior knowledge_graph.json for incremental ID preservation check.")
    parser.add_argument("--out-kg", required=True, help="Output path for validated knowledge_graph.json.")
    parser.add_argument("--out-report", required=True, help="Output path for kg_validation_report.json.")
    parser.add_argument(
        "--allow-invalid",
        action="store_true",
        help="Return exit code 0 even when critical errors exist (useful for recording negative audit reports).",
    )
    args = parser.parse_args()

    corpus = json.loads(Path(args.corpus).read_text(encoding="utf-8-sig"))
    kg_draft = json.loads(Path(args.kg_draft).read_text(encoding="utf-8-sig"))
    base_kg = json.loads(Path(args.base_kg).read_text(encoding="utf-8-sig")) if args.base_kg and Path(args.base_kg).exists() else None

    validated_kg, report = validate_kg(kg_draft, corpus, base_kg=base_kg)

    out_kg_path = Path(args.out_kg)
    out_kg_path.parent.mkdir(parents=True, exist_ok=True)
    out_kg_path.write_text(json.dumps(validated_kg, ensure_ascii=False, indent=2), encoding="utf-8")

    out_rep_path = Path(args.out_report)
    out_rep_path.parent.mkdir(parents=True, exist_ok=True)
    out_rep_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    print(
        json.dumps(
            {
                "validation_passed": report["validation_passed"],
                "critical_error_count": report["critical_error_count"],
                "warning_count": report["warning_count"],
                "error_rules": sorted({e["rule"] for e in report["errors"]}),
                "stats": report["stats"],
                "out_kg": out_kg_path.as_posix(),
                "out_report": out_rep_path.as_posix(),
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    if not report["validation_passed"] and not args.allow_invalid:
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
