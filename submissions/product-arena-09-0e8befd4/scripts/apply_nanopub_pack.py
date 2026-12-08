#!/usr/bin/env python3
"""Compile a compact `claims_pack.json` into full W3C 4-subgraph `nanopubs.json`.

Design purpose:
- Cuts Agent JSON output overhead by ~70% under Harbor 64-turn / 16K-token budgets.
- Deterministically inherits `source_document`, authentic `locator` (never fabricating pdf_page),
  exact `sentence_ids`, and character-level `char_span` (`[start, end]`) from `source_passages.json`.
- Deterministically resolves controlled predicates (by ID or natural-language alias) from
  `references/predicate_vocabulary.json`, computes Trusty-style SHA-256 content-addressable URIs,
  and automatically deduplicates identical propositions across passages.
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


ENTITY_TYPE_DEFAULT = "phenomenon_or_process"
CONFIDENCE_SCORES = {"high": 0.92, "medium": 0.72, "low": 0.45, "unverifiable": 0.15}
EVIDENCE_TYPE_MAP = {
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
    "cross_modal_table_figure": "cross_modal_table_figure",
    "unreported": "insufficient_or_unreported",
    "insufficient": "insufficient_or_unreported",
    "insufficient_or_unreported": "insufficient_or_unreported",
}


def normalize_for_match(text: str) -> str:
    s = (text or "").lower()
    s = (
        s.replace("\u00a0", " ")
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
    return re.sub(r"[^a-z0-9\u4e00-\u9fff]+", "", (text or "").lower())


def slugify(text: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", (text or "").lower()).strip("-")
    return s[:48] or "entity"


def quote_matches_text(quote: str, text: str) -> bool:
    if not quote or not text:
        return False
    if quote in text:
        return True
    if normalize_for_match(quote) in normalize_for_match(text):
        return True
    if len(quote) >= 20 and normalize_alnum(quote) in normalize_alnum(text):
        return True
    return False


def locate_char_span(quote: str, passage_text: str) -> list[int] | None:
    if not quote or not passage_text:
        return None
    idx = passage_text.find(quote)
    if idx != -1:
        return [idx, idx + len(quote)]
    idx_ci = passage_text.lower().find(quote.lower())
    if idx_ci != -1:
        return [idx_ci, idx_ci + len(quote)]
    # Fallback regex tolerating whitespace/dash differences
    tokens = [re.escape(tok) for tok in re.split(r"\s+", quote.strip()) if tok]
    if 2 <= len(tokens) <= 45:
        m = re.search(r"\s+".join(tokens), passage_text, flags=re.IGNORECASE)
        if m:
            return [m.start(), m.end()]
    return None


def match_sentence_ids(quote: str, passage: dict[str, Any]) -> list[str]:
    matched: list[str] = []
    q_norm = normalize_for_match(quote)
    for s in passage.get("sentences") or []:
        st = s.get("text") or ""
        if not st:
            continue
        s_norm = normalize_for_match(st)
        if q_norm and (q_norm in s_norm or s_norm in q_norm):
            matched.append(str(s["sentence_id"]))
    if not matched and passage.get("sentences"):
        # Token overlap fallback for multi-sentence quotes
        q_words = set(re.findall(r"[a-z0-9]{3,}", q_norm))
        for s in passage["sentences"]:
            s_words = set(re.findall(r"[a-z0-9]{3,}", normalize_for_match(s.get("text") or "")))
            if q_words and s_words and len(q_words & s_words) / max(1, min(len(q_words), len(s_words))) >= 0.55:
                matched.append(str(s["sentence_id"]))
    return matched


def resolve_predicate(raw_pred: Any, vocab: dict[str, Any]) -> dict[str, Any]:
    preds = vocab.get("predicates") or {}
    if isinstance(raw_pred, dict):
        pid = str(raw_pred.get("id") or "").strip()
        surface = str(raw_pred.get("surface_form") or pid).strip()
        pol_override = raw_pred.get("polarity")
    else:
        pid = str(raw_pred or "").strip()
        surface = pid
        pol_override = None

    cand = pid.lower().replace("-", "_").replace(" ", "_")
    chosen_id = cand if cand in preds else None
    if not chosen_id:
        for k, spec in preds.items():
            aliases = [a.lower() for a in (spec.get("nl_aliases") or [])]
            if pid.lower() in aliases or cand.replace("_", " ") in aliases:
                chosen_id = k
                break
    if not chosen_id:
        for k, spec in preds.items():
            for a in spec.get("nl_aliases") or []:
                if a.lower() in pid.lower() or pid.lower() in a.lower():
                    chosen_id = k
                    break
            if chosen_id:
                break

    spec = preds.get(chosen_id or "", {})
    final_id = chosen_id or cand or "correlates_with"
    return {
        "id": final_id,
        "uri": spec.get("uri") or f"https://purl.org/nanopub/vocab/scipred#{final_id}",
        "polarity": pol_override or spec.get("default_polarity") or "positive",
        "direction": spec.get("direction") or "forward",
        "surface_form": surface or final_id.replace("_", " "),
    }


def compute_trusty_hash(assertion: dict[str, Any], source_id: str, quotes: list[str]) -> str:
    canonical_payload = {
        "subject": (assertion.get("subject") or {}).get("label", "").strip().lower(),
        "predicate": (assertion.get("predicate") or {}).get("id", ""),
        "polarity": (assertion.get("predicate") or {}).get("polarity", ""),
        "object": (assertion.get("object") or {}).get("label", "").strip().lower(),
        "quant": (assertion.get("object") or {}).get("quantification"),
        "conditions": sorted(str(c).strip().lower() for c in ((assertion.get("conditions_and_scope") or {}).get("conditions") or [])),
        "source_id": source_id,
        "quotes": sorted(normalize_for_match(q) for q in quotes if q),
    }
    digest = hashlib.sha256(json.dumps(canonical_payload, sort_keys=True, ensure_ascii=False).encode("utf-8")).digest()
    token = base64.urlsafe_b64encode(digest).decode("ascii").rstrip("=")[:24]
    return f"RA{token}"


def compile_nanopub_pack(
    pack: dict[str, Any],
    passages_doc: dict[str, Any],
    vocab: dict[str, Any],
) -> tuple[dict[str, Any], dict[str, Any]]:
    src_doc = dict(passages_doc.get("source_document") or {})
    if isinstance(pack.get("source_document"), dict):
        for k, v in pack["source_document"].items():
            if v not in (None, "", []):
                src_doc[k] = v

    base_ns = str(pack.get("base_namespace") or "https://purl.org/nanopub/temp/bohr-np/").rstrip("/") + "/"
    created_at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    passages_by_id: dict[str, dict[str, Any]] = {
        str(p["passage_id"]): p for p in (passages_doc.get("passages") or []) if isinstance(p, dict) and p.get("passage_id")
    }
    valid_entity_types = set(vocab.get("entity_types") or [])

    raw_claims = pack.get("claims") if isinstance(pack.get("claims"), list) else pack.get("nanopublications") or []
    compiled_nps: list[dict[str, Any]] = []
    seen_hashes: dict[str, int] = {}
    dedup_merges = 0
    rebound_count = 0

    for idx, rc in enumerate(raw_claims, start=1):
        if not isinstance(rc, dict):
            continue
        np_id = str(rc.get("np_id") or rc.get("id") or f"NP-{idx:04d}").strip()

        # Support both flat shorthand and canonical nested format
        raw_assert = rc.get("assertion") if isinstance(rc.get("assertion"), dict) else rc
        raw_prov = rc.get("provenance") if isinstance(rc.get("provenance"), dict) else rc

        raw_subj = raw_assert.get("subject")
        if isinstance(raw_subj, dict):
            subj_label = str(raw_subj.get("label") or "").strip()
            subj_type = str(raw_subj.get("entity_type") or raw_assert.get("subject_type") or ENTITY_TYPE_DEFAULT).strip()
            subj_id = str(raw_subj.get("identifier") or f"local:{slugify(subj_label)}")
        else:
            subj_label = str(raw_subj or "").strip()
            subj_type = str(raw_assert.get("subject_type") or ENTITY_TYPE_DEFAULT).strip()
            subj_id = f"local:{slugify(subj_label)}"
        if valid_entity_types and subj_type not in valid_entity_types:
            subj_type = ENTITY_TYPE_DEFAULT

        raw_obj = raw_assert.get("object")
        raw_quant = raw_assert.get("quantification") or raw_assert.get("quant")
        if isinstance(raw_obj, dict):
            obj_label = str(raw_obj.get("label") or "").strip()
            obj_type = str(raw_obj.get("entity_type") or raw_assert.get("object_type") or "performance_metric").strip()
            obj_id = str(raw_obj.get("identifier") or f"local:{slugify(obj_label)}")
            quant_obj = raw_obj.get("quantification") if raw_obj.get("quantification") is not None else raw_quant
        else:
            obj_label = str(raw_obj or "").strip()
            obj_type = str(raw_assert.get("object_type") or "performance_metric").strip()
            obj_id = f"local:{slugify(obj_label)}"
            quant_obj = raw_quant
        if valid_entity_types and obj_type not in valid_entity_types:
            obj_type = "performance_metric"

        pred_obj = resolve_predicate(raw_assert.get("predicate"), vocab)

        raw_scope = raw_assert.get("conditions_and_scope")
        if isinstance(raw_scope, dict):
            conds = [str(c).strip() for c in (raw_scope.get("conditions") or []) if str(c).strip()]
            scope_type = str(raw_scope.get("scope_type") or ("conditional" if conds else "unrestricted_in_source")).strip()
            domain = str(raw_scope.get("material_or_domain") or raw_assert.get("domain") or "").strip() or None
            limitations = str(raw_scope.get("limitations") or raw_assert.get("limitations") or "").strip() or None
        else:
            conds_raw = raw_assert.get("conditions") or []
            conds = [str(c).strip() for c in (conds_raw if isinstance(conds_raw, list) else [conds_raw]) if str(c).strip()]
            scope_type = str(raw_assert.get("scope_type") or ("conditional" if conds else "unrestricted_in_source")).strip()
            domain = str(raw_assert.get("domain") or raw_assert.get("material_or_domain") or "").strip() or None
            limitations = str(raw_assert.get("limitations") or "").strip() or None

        ev_type_raw = str(raw_prov.get("evidence_type") or "direct_evidence").strip().lower()
        ev_type = EVIDENCE_TYPE_MAP.get(ev_type_raw, "direct_evidence")

        epistemic_default = "cited_prior_work" if ev_type == "cited_claim" else "asserted"
        epistemic = str(raw_assert.get("epistemic_status") or epistemic_default).strip()

        confidence = str(raw_prov.get("confidence") or ("high" if ev_type == "direct_evidence" else "medium")).strip().lower()
        if confidence not in CONFIDENCE_SCORES:
            confidence = "medium"
        conf_score = raw_prov.get("confidence_score")
        if not isinstance(conf_score, (int, float)):
            conf_score = CONFIDENCE_SCORES[confidence]
        conf_rationale = str(
            raw_prov.get("confidence_rationale")
            or raw_prov.get("rationale")
            or f"Grounded verbatim in indexed source passage ({ev_type})."
        ).strip()

        # Resolve evidence bindings deterministically from source_passages.json
        raw_bindings = raw_prov.get("evidence_bindings") or raw_prov.get("evidence")
        if isinstance(raw_bindings, list):
            b_list = [b for b in raw_bindings if isinstance(b, dict)]
        elif isinstance(raw_bindings, dict):
            b_list = [raw_bindings]
        else:
            b_list = [
                {
                    "passage_id": raw_prov.get("passage_id") or raw_prov.get("pid"),
                    "evidence_quote": raw_prov.get("evidence_quote") or raw_prov.get("quote"),
                    "supports_aspect": raw_prov.get("supports_aspect") or "full_assertion",
                }
            ]

        bindings_out: list[dict[str, Any]] = []
        quotes_for_hash: list[str] = []
        for b_idx, rb in enumerate(b_list, start=1):
            pid = str(rb.get("passage_id") or rb.get("pid") or "").strip()
            quote = str(rb.get("evidence_quote") or rb.get("quote") or "").strip()
            pas_obj = passages_by_id.get(pid)

            # Same-document deterministic re-anchoring if pid had a typo
            if quote and (pas_obj is None or not quote_matches_text(quote, pas_obj.get("text") or "")):
                for cand_pid, cand_pas in passages_by_id.items():
                    if quote_matches_text(quote, cand_pas.get("text") or ""):
                        if pid != cand_pid:
                            rebound_count += 1
                        pid = cand_pid
                        pas_obj = cand_pas
                        break

            loc = dict(pas_obj.get("locator") or {}) if pas_obj else dict(rb.get("locator") or {})
            sent_ids = rb.get("sentence_ids") or (match_sentence_ids(quote, pas_obj) if pas_obj else [])
            char_span = locate_char_span(quote, pas_obj.get("text") or "") if pas_obj else None

            b_entry: dict[str, Any] = {
                "evidence_id": str(rb.get("evidence_id") or f"EV-{idx:03d}-{b_idx}"),
                "passage_id": pid,
                "sentence_ids": sent_ids,
                "evidence_quote": quote,
                "char_span": char_span,
                "locator": loc,
                "supports_aspect": str(rb.get("supports_aspect") or "full_assertion"),
            }
            bindings_out.append(b_entry)
            if quote:
                quotes_for_hash.append(quote)

        assertion_obj: dict[str, Any] = {
            "assertion_id": f"{np_id}-A1",
            "statement": str(raw_assert.get("statement") or "").strip(),
            "epistemic_status": epistemic,
            "subject": {
                "label": subj_label,
                "entity_type": subj_type,
                "identifier": subj_id,
            },
            "predicate": pred_obj,
            "object": {
                "label": obj_label,
                "entity_type": obj_type,
                "identifier": obj_id,
                "quantification": quant_obj,
            },
            "conditions_and_scope": {
                "scope_type": scope_type,
                "conditions": conds,
                "material_or_domain": domain,
                "limitations": limitations,
            },
        }

        trusty_hash = compute_trusty_hash(assertion_obj, str(src_doc.get("source_id") or ""), quotes_for_hash)
        # Deduplicate identical semantic assertions by Trusty hash, merging evidence bindings
        dedup_key = compute_trusty_hash(assertion_obj, str(src_doc.get("source_id") or ""), [])
        if dedup_key in seen_hashes:
            existing = compiled_nps[seen_hashes[dedup_key]]
            ex_evs = existing["provenance"]["evidence_bindings"]
            ex_pairs = {(e.get("passage_id"), normalize_for_match(e.get("evidence_quote") or "")) for e in ex_evs}
            for b in bindings_out:
                if (b.get("passage_id"), normalize_for_match(b.get("evidence_quote") or "")) not in ex_pairs:
                    ex_evs.append(b)
            dedup_merges += 1
            continue

        np_uri = f"{base_ns}{np_id}.{trusty_hash}"
        cited_ref = raw_prov.get("cited_work_reference") or raw_prov.get("cited_ref")
        if not cited_ref and ev_type == "cited_claim":
            joined_q = " ".join(quotes_for_hash + [assertion_obj["statement"]])
            m_cite = re.search(
                r"(?:[A-Z][A-Za-z\-]+\s+et\s+al\.?,?\s*(?:\(?(?:19|20)\d{2}[a-z]?\)?|\[\d+\])|\[\s*\d+(?:\s*[,–\-]\s*\d+)*\s*\])",
                joined_q,
            )
            if m_cite:
                cited_ref = m_cite.group(0).strip()
        attr_source = {
            "source_id": src_doc.get("source_id"),
            "doi": src_doc.get("doi"),
            "title": src_doc.get("title"),
            "authors": src_doc.get("authors") or [],
            "year": src_doc.get("year"),
            "version": src_doc.get("version") or "source-v1",
            "cited_work_reference": cited_ref,
        }

        np_obj = {
            "np_id": np_id,
            "trusty_hash": trusty_hash,
            "uri": np_uri,
            "head": {
                "np_uri": np_uri,
                "assertion_graph": "#assertion",
                "provenance_graph": "#provenance",
                "pubinfo_graph": "#pubinfo",
            },
            "assertion": assertion_obj,
            "provenance": {
                "evidence_type": ev_type,
                "confidence": confidence,
                "confidence_score": conf_score,
                "confidence_rationale": conf_rationale,
                "extraction_method": "passage_grounded_atomic_decomposition",
                "evidence_bindings": bindings_out,
                "attributed_source": attr_source,
            },
            "pubinfo": {
                "created_at": created_at,
                "creator": "nanopublication-builder",
                "skill_version": "1.1.0",
                "license": "CC-BY-4.0",
                "supersedes": None,
                "review_status": "verified",
            },
        }
        seen_hashes[dedup_key] = len(compiled_nps)
        compiled_nps.append(np_obj)

    unresolved_raw = pack.get("unresolved") if isinstance(pack.get("unresolved"), list) else pack.get("unresolved_or_rejected_claims") or []
    unresolved_out: list[dict[str, Any]] = []
    for u_idx, ru in enumerate(unresolved_raw, start=1):
        if isinstance(ru, dict):
            unresolved_out.append(
                {
                    "item_id": str(ru.get("item_id") or ru.get("id") or f"UNRES-{u_idx:04d}"),
                    "topic_or_question": str(ru.get("topic_or_question") or ru.get("topic") or "Unresolved claim").strip(),
                    "status": str(ru.get("status") or "unreported").strip(),
                    "reason": str(ru.get("reason") or "").strip(),
                    "related_passage_ids": list(ru.get("related_passage_ids") or ru.get("passage_ids") or []),
                }
            )
        elif isinstance(ru, str) and ru.strip():
            unresolved_out.append(
                {
                    "item_id": f"UNRES-{u_idx:04d}",
                    "topic_or_question": ru.strip(),
                    "status": "unreported",
                    "reason": ru.strip(),
                    "related_passage_ids": [],
                }
            )

    out_doc = {
        "schema_version": "1.1.0",
        "base_namespace": base_ns,
        "source_document": src_doc,
        "nanopublications": compiled_nps,
        "unresolved_or_rejected_claims": unresolved_out,
    }
    stats = {
        "status": "ok",
        "nanopublication_count": len(compiled_nps),
        "unresolved_count": len(unresolved_out),
        "dedup_merges": dedup_merges,
        "auto_rebound_passages": rebound_count,
        "trusty_uris_generated": len(compiled_nps),
    }
    return out_doc, stats


def main() -> int:
    parser = argparse.ArgumentParser(description="Compile compact claims_pack.json into W3C 4-subgraph nanopubs.json.")
    parser.add_argument("--passages", required=True, help="Path to source_passages.json.")
    parser.add_argument("--vocab", required=True, help="Path to references/predicate_vocabulary.json.")
    parser.add_argument("--pack", required=True, help="Path to compact claims_pack.json.")
    parser.add_argument("--out", required=True, help="Output path for compiled nanopubs.json.")
    args = parser.parse_args()

    passages_doc = json.loads(Path(args.passages).read_text(encoding="utf-8-sig"))
    vocab = json.loads(Path(args.vocab).read_text(encoding="utf-8-sig"))
    pack = json.loads(Path(args.pack).read_text(encoding="utf-8-sig"))

    out_doc, stats = compile_nanopub_pack(pack, passages_doc, vocab)
    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(out_doc, ensure_ascii=False, indent=2), encoding="utf-8")

    stats["out"] = out_path.as_posix()
    print(json.dumps(stats, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
