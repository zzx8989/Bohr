#!/usr/bin/env python3
"""Validate Nanopublication collections (`nanopubs.json`) against indexed source passages
(`source_passages.json`) and the controlled scientific predicate vocabulary
(`references/predicate_vocabulary.json`).

Audits four core dimensions:
1. Atomicity & Granularity ("拆得细"): rejects paragraph-stuffing & unsplit compound clauses,
   enforces explicit subject/type, controlled predicate/direction, object/quantification, and conditions/scope.
2. Minimum Sufficient Evidence Alignment ("对得上"): verifies exact/normalized substring match in source,
   numeric fidelity, minimum span length, direct vs indirect vs cited evidence distinction.
3. Full-Chain Provenance ("追得回"): audits W3C 4-subgraph completeness (Head/Assertion/Provenance/PubInfo),
   exact non-fabricated locators, paper metadata, confidence + rationale.
4. Anomaly, Deduplication & Conflict Detection: catches subject confusion, unmapped predicates,
   duplicate assertions, and contradictory claims across passages.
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
    extract_numbers,
    normalize_for_match,
    normalize_unit_token,
    number_paired_with_unit,
    quote_matches_text,
    resolve_predicate,
    unit_appears_in_text,
)

VAGUE_SUBJECTS = {
    "it", "they", "this", "that", "these", "those", "we", "authors",
    "the authors", "this paper", "this study", "this work", "our method", "the method",
    "本文", "作者", "该方法", "它", "这",
}

COMPOUND_STMT_RE = re.compile(
    r"(?:;\s+[A-Za-z\u4e00-\u9fff]|,\s*(?:whereas|while\s+simultaneously|and\s+simultaneously)\b|"
    r"不仅.{1,30}而且)",
    re.IGNORECASE,
)
MULTI_SENT_RE = re.compile(r"(?:[.!?]\s+(?=[A-Z\u4e00-\u9fff])|[。！？]\s*(?=[A-Za-z0-9\u4e00-\u9fff]))")
STMT_ABBREV_PROTECT = (
    "Fig.", "Figs.", "Eq.", "Eqs.", "Ref.", "Refs.", "Tab.", "No.", "Vol.",
    "pp.", "et al.", "i.e.", "e.g.", "vs.", "cf.", "approx.", "ca.",
)


def has_multiple_sentences(stmt: str) -> bool:
    protected = stmt.strip()
    for abbr in STMT_ABBREV_PROTECT:
        protected = protected.replace(abbr, abbr.replace(".", "_DOT_"))
    return bool(MULTI_SENT_RE.search(protected))
CITATION_MARKER_RE = re.compile(
    r"(?:\[\s*\d+(?:\s*[,–\-]\s*\d+)*\s*\]|\([A-Z][A-Za-z\-]+\s+et\s+al\.?,?\s*(?:19|20)\d{2}[a-z]?\))"
)
THIRD_PARTY_ATTRIBUTION_RE = re.compile(
    r"\b(?:et\s+al\.?\s*(?:\[\d+\]|\(\d{4}\))?\s*(?:reported|showed|demonstrated|found|proposed|observed)|"
    r"previous\s+(?:studies|work|works|research)|prior\s+(?:studies|work|research)|earlier\s+studies)\b",
    re.IGNORECASE,
)


def norm_entity_key(label: str) -> str:
    s = re.sub(r"\s+", " ", label.lower().strip())
    s = re.sub(r"^(?:the|a|an)\s+", "", s)
    return s


def suggest_predicate(raw_pred: str, vocab_doc: dict[str, Any]) -> str | None:
    pred_obj, _ = resolve_predicate(raw_pred, vocab_doc)
    return pred_obj["id"] if pred_obj else None


def conditions_overlap(c1: dict[str, Any], c2: dict[str, Any]) -> bool:
    """Heuristic check whether two assertions apply to overlapping regimes/conditions."""
    dom1 = norm_entity_key(str(c1.get("material_or_domain") or ""))
    dom2 = norm_entity_key(str(c2.get("material_or_domain") or ""))
    if dom1 and dom2 and dom1 != dom2 and dom1 not in dom2 and dom2 not in dom1:
        return False
    list1 = {norm_entity_key(str(x)) for x in (c1.get("conditions") or []) if str(x).strip()}
    list2 = {norm_entity_key(str(x)) for x in (c2.get("conditions") or []) if str(x).strip()}
    if not list1 or not list2:
        return True
    if list1 == list2 or (list1 & list2):
        return True
    return False


def render_audit_markdown(report: dict[str, Any]) -> str:
    s = report["summary"]
    lines = [
        "# Nanopublication Quality Audit Report",
        "",
        f"- **Audit Status**: `{report['audit_status'].upper()}`",
        f"- **Total Nanopublications Audited**: `{s['total_nanopublications']}`",
        f"- **Valid Nanopublications (0 errors)**: `{s['valid_nanopublications']}`",
        f"- **Errors**: `{s['error_count']}` | **Warnings**: `{s['warning_count']}` | **Info Notes**: `{s['info_count']}`",
        f"- **Unresolved / Honest Boundary Items Recorded**: `{s['unresolved_boundary_items']}`",
        "",
        "## Four-Pillar Quality Scorecard",
        "",
        "| Dimension | Checks Passed | Issues Found | Assessment |",
        "|---|---|---|---|",
        f"| **拆得细 (Atomicity & Granularity)** | `{report['pillar_metrics']['atomicity']['passed']}` | `{report['pillar_metrics']['atomicity']['issues']}` | {'PASS' if report['pillar_metrics']['atomicity']['error_count'] == 0 else 'FAIL'} |",
        f"| **对得上 (Evidence Alignment)** | `{report['pillar_metrics']['evidence_alignment']['passed']}` | `{report['pillar_metrics']['evidence_alignment']['issues']}` | {'PASS' if report['pillar_metrics']['evidence_alignment']['error_count'] == 0 else 'FAIL'} |",
        f"| **追得回 (Provenance Completeness)** | `{report['pillar_metrics']['provenance']['passed']}` | `{report['pillar_metrics']['provenance']['issues']}` | {'PASS' if report['pillar_metrics']['provenance']['error_count'] == 0 else 'FAIL'} |",
        f"| **冲突与去重 (Consistency & Dedup)** | `{report['pillar_metrics']['consistency']['passed']}` | `{report['pillar_metrics']['consistency']['issues']}` | {'PASS' if report['pillar_metrics']['consistency']['error_count'] == 0 else 'FAIL'} |",
        "",
    ]
    if report["findings"]:
        lines.append("## Detailed Findings")
        lines.append("")
        for f in report["findings"]:
            np_tag = f.get("np_id") or "COLLECTION"
            lines.append(
                f"- **[{f['severity'].upper()}] `{f['code']}`** (`{np_tag}`, pillar=`{f['pillar']}`): {f['message']}"
            )
        lines.append("")
    else:
        lines.append("## Detailed Findings")
        lines.append("")
        lines.append("- No errors or warnings detected. All Nanopublications satisfy atomic granularity, verbatim evidence alignment, and 4-subgraph provenance requirements.")
        lines.append("")
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Audit nanopubs.json against source_passages.json and predicate_vocabulary.json."
    )
    parser.add_argument("--nanopubs", required=True, help="Path to nanopubs.json.")
    parser.add_argument("--passages", required=True, help="Path to source_passages.json.")
    parser.add_argument(
        "--vocab",
        default=None,
        help="Path to predicate_vocabulary.json (defaults to ../references/predicate_vocabulary.json).",
    )
    parser.add_argument("--out-json", required=True, help="Output path for nanopub_audit.json.")
    parser.add_argument("--out-md", default=None, help="Optional output path for nanopub_audit.md.")
    parser.add_argument(
        "--strict",
        action="store_true",
        help="Return non-zero exit code (1) if any error-severity finding is present.",
    )
    args = parser.parse_args()

    np_path = Path(args.nanopubs)
    pas_path = Path(args.passages)
    default_vocab = Path(__file__).resolve().parent.parent / "references" / "predicate_vocabulary.json"
    vocab_path = Path(args.vocab) if args.vocab else default_vocab

    for p, label in ((np_path, "nanopubs"), (pas_path, "passages"), (vocab_path, "vocab")):
        if not p.exists():
            print(json.dumps({"error": f"Missing {label} file: {p.as_posix()}"}, ensure_ascii=False), file=sys.stderr)
            return 2

    np_doc = json.loads(np_path.read_text(encoding="utf-8-sig"))
    pas_doc = json.loads(pas_path.read_text(encoding="utf-8-sig"))
    vocab_doc = json.loads(vocab_path.read_text(encoding="utf-8-sig"))

    passage_map: dict[str, dict[str, Any]] = {
        p["passage_id"]: p for p in (pas_doc.get("passages") or []) if isinstance(p, dict) and p.get("passage_id")
    }
    vocab_preds: dict[str, Any] = vocab_doc.get("predicates") or {}
    allowed_entity_types = set(vocab_doc.get("entity_types") or [])
    allowed_evidence_types = set(vocab_doc.get("evidence_types") or [])
    allowed_epistemic = set(vocab_doc.get("epistemic_statuses") or [])

    findings: list[dict[str, Any]] = []
    pillar_stats: dict[str, dict[str, int]] = {
        "atomicity": {"passed": 0, "issues": 0, "error_count": 0},
        "evidence_alignment": {"passed": 0, "issues": 0, "error_count": 0},
        "provenance": {"passed": 0, "issues": 0, "error_count": 0},
        "consistency": {"passed": 0, "issues": 0, "error_count": 0},
    }

    def add_finding(severity: str, pillar: str, code: str, message: str, np_id: str | None = None) -> None:
        findings.append({
            "severity": severity,
            "pillar": pillar,
            "code": code,
            "np_id": np_id,
            "message": message,
        })
        if severity in ("error", "warning"):
            pillar_stats[pillar]["issues"] += 1
        if severity == "error":
            pillar_stats[pillar]["error_count"] += 1

    src_doc = np_doc.get("source_document") or {}
    if not src_doc.get("source_id") or not src_doc.get("title"):
        add_finding(
            "error",
            "provenance",
            "MISSING_COLLECTION_SOURCE_METADATA",
            "Top-level 'source_document' must include non-empty 'source_id' and 'title'.",
        )

    nanopubs = np_doc.get("nanopublications")
    if not isinstance(nanopubs, list) or len(nanopubs) == 0:
        add_finding(
            "error",
            "provenance",
            "EMPTY_NANOPUBLICATION_LIST",
            "'nanopublications' must be a non-empty list of Nanopublication records.",
        )
        nanopubs = []

    seen_ids: set[str] = set()
    seen_uris: set[str] = set()
    valid_np_count = 0
    per_np_errors: dict[str, int] = {}

    # Index for cross-assertion duplicate and conflict detection
    indexed_assertions: list[dict[str, Any]] = []

    for idx, item in enumerate(nanopubs, start=1):
        np_id = str(item.get("np_id") or f"ITEM-{idx}")
        per_np_errors[np_id] = 0
        err_before = len([f for f in findings if f["severity"] == "error"])

        # --- Pillar 3: Provenance & 4-Subgraph Structure ("追得回") ---
        if np_id in seen_ids:
            add_finding("error", "consistency", "DUPLICATE_NP_ID", f"Duplicate np_id '{np_id}'.", np_id)
        seen_ids.add(np_id)

        np_uri = str(item.get("uri") or (item.get("head") or {}).get("np_uri") or "").strip()
        if not np_uri or not (np_uri.startswith("http://") or np_uri.startswith("https://") or np_uri.startswith("urn:")):
            add_finding("error", "provenance", "INVALID_NP_URI", "Nanopublication requires a valid HTTP(S)/URN URI.", np_id)
        elif np_uri in seen_uris:
            add_finding("error", "consistency", "DUPLICATE_NP_URI", f"Duplicate Nanopublication URI '{np_uri}'.", np_id)
        else:
            seen_uris.add(np_uri)

        head = item.get("head")
        assertion = item.get("assertion")
        provenance = item.get("provenance")
        pubinfo = item.get("pubinfo")
        missing_graphs = [
            name for name, obj in (("head", head), ("assertion", assertion), ("provenance", provenance), ("pubinfo", pubinfo))
            if not isinstance(obj, dict)
        ]
        if missing_graphs:
            add_finding(
                "error",
                "provenance",
                "MISSING_W3C_SUBGRAPHS",
                f"Missing required W3C Nanopublication subgraphs: {', '.join(missing_graphs)}.",
                np_id,
            )
            continue

        assert isinstance(head, dict) and isinstance(assertion, dict) and isinstance(provenance, dict) and isinstance(pubinfo, dict)

        for g_key in ("assertion_graph", "provenance_graph", "pubinfo_graph"):
            if not head.get(g_key):
                add_finding("error", "provenance", "INCOMPLETE_HEAD_LINKS", f"head.{g_key} is missing.", np_id)

        if not pubinfo.get("created_at") or not pubinfo.get("creator"):
            add_finding("error", "provenance", "INCOMPLETE_PUBINFO", "pubinfo must specify 'created_at' and 'creator'.", np_id)

        attr_src = provenance.get("attributed_source") or {}
        for req_meta in ("source_id", "title", "version"):
            if not attr_src.get(req_meta):
                add_finding(
                    "error",
                    "provenance",
                    "MISSING_SOURCE_PROVENANCE_FIELD",
                    f"provenance.attributed_source.{req_meta} is required for full traceability.",
                    np_id,
                )
        if attr_src.get("year") is None and (pas_doc.get("source_document") or {}).get("year") is not None:
            add_finding(
                "warning",
                "provenance",
                "MISSING_PUBLICATION_YEAR",
                "Source publication year exists in source_passages.json but is omitted in attributed_source.year.",
                np_id,
            )
        if not isinstance(attr_src.get("authors"), list) or (
            len(attr_src.get("authors", [])) == 0 and len((pas_doc.get("source_document") or {}).get("authors") or []) > 0
        ):
            add_finding(
                "warning",
                "provenance",
                "MISSING_AUTHORS_LIST",
                "Author list exists in source metadata but is empty in attributed_source.authors.",
                np_id,
            )

        conf = provenance.get("confidence")
        rationale = str(provenance.get("confidence_rationale") or "").strip()
        if conf not in {"high", "medium", "low", "unverifiable"}:
            add_finding(
                "error",
                "provenance",
                "INVALID_CONFIDENCE_LEVEL",
                f"provenance.confidence '{conf}' must be one of high/medium/low/unverifiable.",
                np_id,
            )
        if len(rationale) < 12:
            add_finding(
                "error",
                "provenance",
                "MISSING_CONFIDENCE_RATIONALE",
                "provenance.confidence_rationale must provide an explicit reproducible basis (>= 12 chars).",
                np_id,
            )

        if len([f for f in findings if f["np_id"] == np_id and f["pillar"] == "provenance" and f["severity"] == "error"]) == 0:
            pillar_stats["provenance"]["passed"] += 1

        # --- Pillar 1: Atomicity & Granularity ("拆得细") ---
        stmt = str(assertion.get("statement") or "").strip()
        en_words = len(re.findall(r"[A-Za-z0-9]+(?:[-./][A-Za-z0-9]+)*", stmt))
        cjk_chars = len(re.findall(r"[\u4e00-\u9fff]", stmt))
        if not stmt:
            add_finding("error", "atomicity", "EMPTY_ASSERTION_STATEMENT", "assertion.statement is empty.", np_id)
        elif en_words > 48 or len(stmt) > 340 or cjk_chars > 150:
            add_finding(
                "error",
                "atomicity",
                "STATEMENT_TOO_LONG_NON_ATOMIC",
                f"assertion.statement is overlong (words={en_words}, chars={len(stmt)}); split paragraph/multi-claim text into atomic assertions.",
                np_id,
            )
        if has_multiple_sentences(stmt):
            add_finding(
                "error",
                "atomicity",
                "MULTI_SENTENCE_ASSERTION",
                "assertion.statement contains multiple independent sentences; each Nanopublication must hold a single atomic claim.",
                np_id,
            )
        if COMPOUND_STMT_RE.search(stmt):
            add_finding(
                "warning",
                "atomicity",
                "UNSPLIT_COMPOUND_CLAUSE",
                "assertion.statement contains compound coordination (';' / 'whereas' / 'while simultaneously'); consider splitting into separate atomic assertions.",
                np_id,
            )

        epistemic = assertion.get("epistemic_status")
        if epistemic not in allowed_epistemic:
            add_finding(
                "error",
                "atomicity",
                "INVALID_EPISTEMIC_STATUS",
                f"epistemic_status '{epistemic}' must be one of {sorted(allowed_epistemic)}.",
                np_id,
            )

        subj = assertion.get("subject") or {}
        subj_label = str(subj.get("label") or "").strip()
        subj_type = str(subj.get("entity_type") or "").strip()
        if not subj_label or subj_label.lower() in VAGUE_SUBJECTS:
            add_finding(
                "error",
                "atomicity",
                "SUBJECT_VAGUE_OR_MISSING",
                f"subject.label '{subj_label}' is missing or an unresolved pronoun/meta-reference; specify explicit scientific subject.",
                np_id,
            )
        if subj_type not in allowed_entity_types:
            add_finding(
                "error",
                "atomicity",
                "INVALID_SUBJECT_ENTITY_TYPE",
                f"subject.entity_type '{subj_type}' not in controlled entity_types.",
                np_id,
            )

        pred = assertion.get("predicate") or {}
        pred_id = str(pred.get("id") or "").strip()
        pred_dir = str(pred.get("direction") or "").strip()
        pred_pol = str(pred.get("polarity") or "").strip()
        if pred_id not in vocab_preds:
            suggestion = suggest_predicate(pred_id or str(pred.get("surface_form") or ""), vocab_doc)
            hint = f" Closest controlled predicate: '{suggestion}'." if suggestion else ""
            add_finding(
                "error",
                "atomicity",
                "PREDICATE_NOT_IN_CONTROLLED_VOCAB",
                f"predicate.id '{pred_id}' is not in predicate_vocabulary.json.{hint}",
                np_id,
            )
        else:
            p_spec = vocab_preds[pred_id]
            expected_dir = p_spec.get("direction")
            if pred_dir not in {"forward", "symmetric"} or (expected_dir == "symmetric" and pred_dir != "symmetric"):
                add_finding(
                    "warning",
                    "atomicity",
                    "PREDICATE_DIRECTION_MISMATCH",
                    f"predicate.direction '{pred_dir}' differs from vocabulary specification '{expected_dir}' for '{pred_id}'.",
                    np_id,
                )
            if pred_pol not in {"positive", "negative", "neutral"}:
                add_finding(
                    "error",
                    "atomicity",
                    "INVALID_PREDICATE_POLARITY",
                    f"predicate.polarity '{pred_pol}' must be positive/negative/neutral.",
                    np_id,
                )
            if subj_type in allowed_entity_types and subj_type not in p_spec.get("domain_types", []):
                add_finding(
                    "info",
                    "atomicity",
                    "PREDICATE_ATYPICAL_DOMAIN",
                    f"Subject entity_type '{subj_type}' is atypical for predicate '{pred_id}' (usual: {p_spec.get('domain_types')}).",
                    np_id,
                )

        obj = assertion.get("object") or {}
        obj_label = str(obj.get("label") or "").strip()
        obj_type = str(obj.get("entity_type") or "").strip()
        if not obj_label or obj_label.lower() in VAGUE_SUBJECTS:
            add_finding(
                "error",
                "atomicity",
                "OBJECT_VAGUE_OR_MISSING",
                f"object.label '{obj_label}' is missing or unresolved.",
                np_id,
            )
        if obj_type not in allowed_entity_types:
            add_finding(
                "error",
                "atomicity",
                "INVALID_OBJECT_ENTITY_TYPE",
                f"object.entity_type '{obj_type}' not in controlled entity_types.",
                np_id,
            )

        quant = obj.get("quantification")
        if quant is not None:
            if not isinstance(quant, dict):
                add_finding("error", "atomicity", "INVALID_QUANTIFICATION_OBJECT", "object.quantification must be an object or null.", np_id)
            else:
                has_val = any(quant.get(k) is not None for k in ("value", "min_value", "max_value"))
                if not has_val or not quant.get("unit"):
                    add_finding(
                        "warning",
                        "atomicity",
                        "INCOMPLETE_QUANTIFICATION_UNIT_OR_VALUE",
                        "object.quantification should include numeric value/range and explicit unit.",
                        np_id,
                    )

        scope = assertion.get("conditions_and_scope")
        if not isinstance(scope, dict):
            add_finding(
                "error",
                "atomicity",
                "MISSING_CONDITIONS_AND_SCOPE",
                "assertion.conditions_and_scope is mandatory to prevent over-generalizing local findings.",
                np_id,
            )
            scope = {}
        else:
            st_type = scope.get("scope_type")
            conds = scope.get("conditions")
            mat_dom = str(scope.get("material_or_domain") or "").strip()
            if st_type not in {"conditional", "domain_bounded", "unrestricted_in_source"}:
                add_finding(
                    "error",
                    "atomicity",
                    "INVALID_SCOPE_TYPE",
                    f"conditions_and_scope.scope_type '{st_type}' must be conditional/domain_bounded/unrestricted_in_source.",
                    np_id,
                )
            if st_type == "conditional" and (not isinstance(conds, list) or len(conds) == 0) and not mat_dom:
                add_finding(
                    "error",
                    "atomicity",
                    "SCOPE_DROPPED_OVERGENERALIZATION",
                    "scope_type is 'conditional' but both 'conditions' and 'material_or_domain' are empty.",
                    np_id,
                )

        if len([f for f in findings if f["np_id"] == np_id and f["pillar"] == "atomicity" and f["severity"] == "error"]) == 0:
            pillar_stats["atomicity"]["passed"] += 1

        # --- Pillar 2: Minimum Sufficient Evidence Alignment ("对得上") ---
        ev_type = provenance.get("evidence_type")
        if ev_type not in allowed_evidence_types:
            add_finding(
                "error",
                "evidence_alignment",
                "INVALID_EVIDENCE_TYPE",
                f"provenance.evidence_type '{ev_type}' must be one of {sorted(allowed_evidence_types)}.",
                np_id,
            )

        if ev_type == "cited_claim" and not attr_src.get("cited_work_reference"):
            add_finding(
                "error",
                "evidence_alignment",
                "CITED_CLAIM_MISSING_REFERENCE",
                "evidence_type is 'cited_claim' but attributed_source.cited_work_reference is null/empty; risk of attributing prior work to current paper.",
                np_id,
            )

        bindings = provenance.get("evidence_bindings")
        if not isinstance(bindings, list) or len(bindings) == 0:
            add_finding(
                "error",
                "evidence_alignment",
                "MISSING_EVIDENCE_BINDINGS",
                "Each Nanopublication must bind at least one evidence record in provenance.evidence_bindings.",
                np_id,
            )
            bindings = []

        combined_evidence_text = ""
        bound_quotes_text = ""
        source_has_conditional_signal = False

        for b_idx, b in enumerate(bindings, start=1):
            if not isinstance(b, dict):
                add_finding(
                    "error",
                    "evidence_alignment",
                    "INVALID_EVIDENCE_BINDING_FORMAT",
                    f"Binding #{b_idx} must be a JSON object, got {type(b).__name__}.",
                    np_id,
                )
                continue
            pid = str(b.get("passage_id") or "").strip()
            quote = str(b.get("evidence_quote") or "").strip()
            loc = b.get("locator") or {}

            if pid not in passage_map:
                add_finding(
                    "error",
                    "evidence_alignment",
                    "PASSAGE_ID_NOT_FOUND",
                    f"Binding #{b_idx} references passage_id '{pid}' which does not exist in source_passages.json.",
                    np_id,
                )
                continue

            src_pas = passage_map[pid]
            src_text = src_pas["text"]
            src_loc = src_pas.get("locator") or {}
            combined_evidence_text += " " + src_text
            if quote:
                bound_quotes_text += " " + quote
            if "conditional_scope" in (src_pas.get("claim_signals") or {}).get("signals", []):
                source_has_conditional_signal = True

            # Verify sentence_ids if provided
            valid_sids = {s["sentence_id"] for s in (src_pas.get("sentences") or [])}
            for sid in (b.get("sentence_ids") or []):
                if sid not in valid_sids:
                    add_finding(
                        "warning",
                        "evidence_alignment",
                        "SENTENCE_ID_NOT_IN_PASSAGE",
                        f"Sentence ID '{sid}' not found in passage '{pid}' (available: {sorted(valid_sids)}).",
                        np_id,
                    )

            # Anti-fabrication check on page locators
            src_pdf_pg = src_loc.get("pdf_page")
            claim_pdf_pg = loc.get("pdf_page")
            if src_pdf_pg is None and claim_pdf_pg is not None:
                add_finding(
                    "error",
                    "provenance",
                    "FABRICATED_PAGE_LOCATOR",
                    f"Binding #{b_idx} specifies pdf_page={claim_pdf_pg}, but source passage '{pid}' comes from a non-paginated format ({src_loc.get('locator_type')}).",
                    np_id,
                )
            elif src_pdf_pg is not None and claim_pdf_pg != src_pdf_pg:
                add_finding(
                    "error",
                    "provenance",
                    "PAGE_LOCATOR_MISMATCH",
                    f"Binding #{b_idx} specifies pdf_page={claim_pdf_pg}, which disagrees with passage '{pid}' pdf_page={src_pdf_pg}.",
                    np_id,
                )

            # Verbatim / normalized quote matching
            is_unreported_marker = (
                ev_type == "insufficient_or_unreported"
                and quote.startswith("[UNREPORTED_IN_PASSAGE]")
            )
            if not quote:
                add_finding(
                    "error",
                    "evidence_alignment",
                    "EMPTY_EVIDENCE_QUOTE",
                    f"Binding #{b_idx} has an empty evidence_quote.",
                    np_id,
                )
            elif not is_unreported_marker:
                matched = quote_matches_text(quote, src_text)
                if not matched:
                    add_finding(
                        "error",
                        "evidence_alignment",
                        "EVIDENCE_QUOTE_MISMATCH",
                        f"Binding #{b_idx} evidence_quote could not be matched to passage '{pid}' verbatim or after whitespace/hyphen normalization.",
                        np_id,
                    )
                elif "char_span" in b and b["char_span"] is not None:
                    cs = b["char_span"]
                    if (
                        not isinstance(cs, list)
                        or len(cs) != 2
                        or not all(isinstance(x, int) for x in cs)
                        or cs[0] < 0
                        or cs[1] <= cs[0]
                        or cs[1] > len(src_text)
                        or not quote_matches_text(quote, src_text[cs[0]:cs[1]])
                    ):
                        add_finding(
                            "error",
                            "evidence_alignment",
                            "INVALID_CHAR_SPAN",
                            f"Binding #{b_idx} char_span={cs} does not align with evidence_quote in passage '{pid}'.",
                            np_id,
                        )

                q_words = len(re.findall(r"[A-Za-z0-9]+", quote))
                q_sent_count = len([s for s in re.split(r"[.!?。！？]\s+", quote.strip()) if s.strip()])
                src_len = max(1, len(src_text))
                coverage_ratio = len(quote) / src_len
                if q_words > 120 or len(quote) > 650:
                    add_finding(
                        "warning",
                        "evidence_alignment",
                        "OVERLONG_EVIDENCE_SPAN",
                        f"Binding #{b_idx} quote is overly broad ({q_words} words, {len(quote)} chars); trim to minimum sufficient evidence span.",
                        np_id,
                    )
                elif q_sent_count > 2 and coverage_ratio >= 0.80 and len(src_text) >= 320:
                    add_finding(
                        "warning",
                        "evidence_alignment",
                        "EVIDENCE_QUOTE_TOO_BROAD",
                        f"Binding #{b_idx} copies {coverage_ratio:.0%} of passage '{pid}' ({q_sent_count} sentences); narrow to the minimum sufficient clause supporting this atomic assertion.",
                        np_id,
                    )

                if (CITATION_MARKER_RE.search(quote) or THIRD_PARTY_ATTRIBUTION_RE.search(quote)) and ev_type == "direct_evidence":
                    add_finding(
                        "warning",
                        "evidence_alignment",
                        "CITATION_MARKER_IN_DIRECT_EVIDENCE",
                        f"Binding #{b_idx} quote contains citation or third-party attribution while evidence_type is 'direct_evidence'; verify whether evidence_type should be 'cited_claim'.",
                        np_id,
                    )

        # Check dropped condition risk
        if (
            isinstance(scope, dict)
            and scope.get("scope_type") == "unrestricted_in_source"
            and source_has_conditional_signal
            and epistemic == "asserted"
        ):
            add_finding(
                "warning",
                "atomicity",
                "POTENTIAL_DROPPED_CONDITION",
                "Source passage contains conditional/regime markers, yet assertion marks scope_type='unrestricted_in_source'.",
                np_id,
            )

        # Check numeric & unit fidelity directly against bound evidence_quote(s)
        if combined_evidence_text and ev_type != "insufficient_or_unreported":
            ev_numbers = set(extract_numbers(combined_evidence_text)) | set(
                extract_numbers(combined_evidence_text, allow_attached_prefix=True)
            )
            quote_numbers = set(extract_numbers(bound_quotes_text)) | set(
                extract_numbers(bound_quotes_text, allow_attached_prefix=True)
            )
            claim_nums = set(extract_numbers(stmt, allow_attached_prefix=True))
            quant_nums: list[str] = []
            q_unit = ""
            if isinstance(quant, dict):
                for qk in ("value", "min_value", "max_value"):
                    if quant.get(qk) is not None:
                        extracted = extract_numbers(str(quant[qk]), allow_attached_prefix=True)
                        claim_nums.update(extracted)
                        quant_nums.extend(extracted)
                if quant.get("raw_text") is not None:
                    claim_nums.update(extract_numbers(str(quant["raw_text"]), allow_attached_prefix=True))
                q_unit = str(quant.get("unit") or "").strip()
                if q_unit and q_unit.lower() not in {"none", "null", "unitless", "dimensionless", "-"}:
                    if not unit_appears_in_text(q_unit, bound_quotes_text):
                        add_finding(
                            "error",
                            "evidence_alignment",
                            "QUANTIFICATION_UNIT_UNGROUNDED",
                            f"Quantification unit '{q_unit}' is not observed as a valid unit token in bound evidence_quote(s).",
                            np_id,
                        )
                    elif quant_nums:
                        unpaired = [qn for qn in dict.fromkeys(quant_nums) if not number_paired_with_unit(qn, q_unit, bound_quotes_text)]
                        if unpaired:
                            add_finding(
                                "error",
                                "evidence_alignment",
                                "NUMERIC_UNIT_PAIR_MISMATCH",
                                f"Quantification value(s) {unpaired} with unit '{q_unit}' are not paired with that unit in bound evidence_quote(s).",
                                np_id,
                            )
            unmatched_in_quote = sorted(n for n in claim_nums if n not in quote_numbers)
            if unmatched_in_quote:
                unmatched_in_passage = sorted(n for n in unmatched_in_quote if n not in ev_numbers)
                if unmatched_in_passage:
                    msg = f"Numeric value(s) {unmatched_in_passage} in assertion/quantification do not appear in bound source passage(s)."
                else:
                    msg = f"Numeric value(s) {unmatched_in_quote} do not appear in the bound evidence_quote(s) (only found elsewhere in passage)."
                add_finding(
                    "error",
                    "evidence_alignment",
                    "NUMERIC_FIDELITY_MISMATCH",
                    msg,
                    np_id,
                )

        if len([f for f in findings if f["np_id"] == np_id and f["pillar"] == "evidence_alignment" and f["severity"] == "error"]) == 0:
            pillar_stats["evidence_alignment"]["passed"] += 1

        err_after = len([f for f in findings if f["severity"] == "error"])
        per_np_errors[np_id] = err_after - err_before
        if per_np_errors[np_id] == 0:
            valid_np_count += 1

        indexed_assertions.append({
            "np_id": np_id,
            "subj_key": norm_entity_key(subj_label),
            "pred_id": pred_id,
            "polarity": pred_pol,
            "obj_key": norm_entity_key(obj_label),
            "quant_raw": str((quant or {}).get("raw_text") or "").strip().lower(),
            "scope": scope if isinstance(scope, dict) else {},
            "epistemic": epistemic,
        })

    # --- Pillar 4: Cross-Assertion Deduplication & Conflict Detection ---
    for i in range(len(indexed_assertions)):
        a1 = indexed_assertions[i]
        for j in range(i + 1, len(indexed_assertions)):
            a2 = indexed_assertions[j]
            if not a1["subj_key"] or a1["subj_key"] != a2["subj_key"] or a1["obj_key"] != a2["obj_key"]:
                continue
            if not conditions_overlap(a1["scope"], a2["scope"]):
                continue

            # Exact duplicate check
            if (
                a1["pred_id"] == a2["pred_id"]
                and a1["polarity"] == a2["polarity"]
                and a1["quant_raw"] == a2["quant_raw"]
                and a1["scope"].get("conditions") == a2["scope"].get("conditions")
            ):
                add_finding(
                    "warning",
                    "consistency",
                    "DUPLICATE_ASSERTION_CANDIDATE",
                    f"Assertions '{a1['np_id']}' and '{a2['np_id']}' share identical (subject, predicate, object, quantification, conditions); merge evidence bindings instead of duplicating.",
                    a2["np_id"],
                )
                continue

            # Conflict check via controlled predicate vocabulary
            p1_spec = vocab_preds.get(a1["pred_id"]) or {}
            conflicts_set = set(p1_spec.get("conflicts_with") or []) | set(p1_spec.get("antonyms") or [])
            is_pred_conflict = a2["pred_id"] in conflicts_set
            is_pol_conflict = (
                a1["pred_id"] == a2["pred_id"]
                and {a1["polarity"], a2["polarity"]} == {"positive", "negative"}
            )
            if is_pred_conflict or is_pol_conflict:
                if "conflicting_evidence" in {a1["epistemic"], a2["epistemic"]}:
                    add_finding(
                        "info",
                        "consistency",
                        "DOCUMENTED_SOURCE_CONFLICT",
                        f"Explicitly documented conflict between '{a1['np_id']}' ({a1['pred_id']}) and '{a2['np_id']}' ({a2['pred_id']}).",
                        a2["np_id"],
                    )
                else:
                    add_finding(
                        "warning",
                        "consistency",
                        "UNRESOLVED_ASSERTION_CONFLICT",
                        f"Potential conflict under overlapping conditions between '{a1['np_id']}' ({a1['pred_id']}/{a1['polarity']}) and '{a2['np_id']}' ({a2['pred_id']}/{a2['polarity']}); refine conditions_and_scope or mark epistemic_status='conflicting_evidence'.",
                        a2["np_id"],
                    )

    if pillar_stats["consistency"]["error_count"] == 0:
        pillar_stats["consistency"]["passed"] = len(nanopubs)

    err_cnt = sum(1 for f in findings if f["severity"] == "error")
    warn_cnt = sum(1 for f in findings if f["severity"] == "warning")
    info_cnt = sum(1 for f in findings if f["severity"] == "info")
    unresolved_items = len(np_doc.get("unresolved_or_rejected_claims") or [])

    audit_status = "pass" if err_cnt == 0 else "fail"
    report: dict[str, Any] = {
        "schema_version": "1.0.0",
        "audit_status": audit_status,
        "nanopubs_file": np_path.name,
        "passages_file": pas_path.name,
        "summary": {
            "total_nanopublications": len(nanopubs),
            "valid_nanopublications": valid_np_count,
            "invalid_nanopublications": len(nanopubs) - valid_np_count,
            "error_count": err_cnt,
            "warning_count": warn_cnt,
            "info_count": info_cnt,
            "unresolved_boundary_items": unresolved_items,
        },
        "pillar_metrics": pillar_stats,
        "findings": findings,
    }

    out_json = Path(args.out_json)
    out_json.parent.mkdir(parents=True, exist_ok=True)
    out_json.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    if args.out_md:
        out_md = Path(args.out_md)
        out_md.parent.mkdir(parents=True, exist_ok=True)
        out_md.write_text(render_audit_markdown(report), encoding="utf-8")

    print(
        json.dumps(
            {
                "audit_status": audit_status,
                "total_nanopublications": len(nanopubs),
                "valid_nanopublications": valid_np_count,
                "error_count": err_cnt,
                "warning_count": warn_cnt,
                "out_json": out_json.as_posix(),
            },
            ensure_ascii=False,
            indent=2,
        )
    )

    if args.strict and err_cnt > 0:
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
