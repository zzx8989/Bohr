#!/usr/bin/env python3
r"""Audit citation placement ("挂得对"), numbering synchronization ("编得顺"), and claim alignment ("对得上").

Checks:
1. Placement diagnostics: flags unsupported quantitative/comparative/prior-work claims
   (bare assertions missing citations), paragraph-end citation dumps (>= 4 stacked refs at
   end of a multi-sentence paragraph), and citations stranded on bare headings.
2. Sequence & completeness: verifies sequential 1..N first-appearance numbering without gaps,
   detects phantom/unresolved tokens, and flags uncited library entries & metadata defects.
3. Claim-to-citation alignment: evaluates `claim_citation_links.json` (plus lexical/topical
   overlap against `clean_library.json`) to detect topical mismatches ("张冠李戴"),
   suspicious/fabricated DOIs, and insufficient-evidence links.
"""

from __future__ import annotations

import sys

sys.dont_write_bytecode = True

import argparse
import json
import re
from pathlib import Path
from typing import Any

from citation_common import (
    compute_multiline_mask_flags,
    is_suspicious_doi,
    load_strict_json_object,
    require_existing_file,
    scan_line_citations,
    sha256_file,
    sha256_text,
    split_manuscript_and_old_refs,
    split_sentences_preserve,
    tokenize_keywords,
)

VALID_VERDICTS = {
    "supported",
    "insufficient",
    "needs_fulltext_check",
    "uncertain",
    "mismatch",
    "topic_mismatch",
    "contradicts",
    "fabricated",
}

MULTI_CIT_DUMP_RE = re.compile(
    r"(?:\[\s*(\d+)\s*[-–—]\s*(\d+)\s*\]|\[\s*(\d+(?:\s*,\s*\d+){3,})\s*\])\s*[。.]?\s*$"
)
PRIOR_CLAIM_SIGNAL_RE = re.compile(
    r"\b(?:previous\s+studies|prior\s+works?|recent\s+reports?|literature\s+shows?|et\s+al\.|"
    r"outperforms?\s+existing|compared\s+with\s+(?:conventional|existing))\b|"
    r"(?:已有研究|既往文献|文献(?:表明|指出|报道)|前人(?:研究|提出)|现有研究显示)",
    re.IGNORECASE,
)


def audit_citations(
    draft_text: str,
    library: dict[str, Any],
    mapping: dict[str, Any] | None = None,
    links_data: dict[str, Any] | None = None,
    is_latex: bool = False,
    integrity_hashes: dict[str, str] | None = None,
) -> dict[str, Any]:
    entries = library.get("entries") or []
    by_ref_id = {e["ref_id"]: e for e in entries if isinstance(e, dict) and e.get("ref_id")}
    by_citekey = {e["citekey"]: e for e in entries if isinstance(e, dict) and e.get("citekey")}
    alias_map = dict(library.get("alias_to_ref_id") or {})
    known_keys = {k for k in alias_map.keys() if not str(k).isdigit()} | set(by_ref_id.keys())
    if not is_latex and ("\\documentclass" in draft_text or "\\begin{thebibliography}" in draft_text):
        is_latex = True

    findings: list[dict[str, Any]] = []

    def add_finding(severity: str, pillar: str, code: str, target: str, detail: str) -> None:
        findings.append(
            {"severity": severity, "pillar": pillar, "code": code, "target": target, "detail": detail}
        )

    before_refs, ref_heading, old_refs_body, after_refs = split_manuscript_and_old_refs(draft_text, is_latex=is_latex)
    before_lines = before_refs.splitlines()
    after_lines = after_refs.splitlines() if after_refs.strip() else []
    body_lines: list[tuple[int, str]] = [(idx, ln) for idx, ln in enumerate(before_lines, start=1)]
    if after_lines:
        after_offset = len(before_lines) + len(old_refs_body.splitlines()) + (2 if ref_heading else 0)
        for offset, ln in enumerate(after_lines, start=1):
            body_lines.append((after_offset + offset, ln))

    mask_flags = compute_multiline_mask_flags([ln for _, ln in body_lines], is_latex=is_latex)
    scanned_numeric_markers: list[int] = []

    # 1. Placement diagnostics ("挂得对") across body + post-bibliography appendices
    for (idx, line), is_masked in zip(body_lines, mask_flags):
        if is_masked:
            continue
        s = line.strip()
        if not s:
            continue
        if is_latex and s.startswith("%"):
            continue
        is_heading = s.startswith("#") or s.startswith("\\section") or s.startswith("\\subsection")
        line_spans = scan_line_citations(line, is_latex=is_latex, known_keys=known_keys)
        for sp in line_spans:
            if sp["kind"] in {"bracket", "superscript_caret", "superscript_sup", "footnote"}:
                for tok in sp["tokens"]:
                    if tok.isdigit():
                        scanned_numeric_markers.append(int(tok))
        if is_heading and line_spans:
            add_finding(
                "warning",
                "placement",
                "CITATION_ON_HEADING",
                f"line:{idx}",
                f"Citation marker placed inside heading '{s[:80]}'; move citation to specific claim sentence.",
            )
            continue

        # Multi-sentence paragraph end citation dump (>= 4 stacked refs at very end)
        m_dump = MULTI_CIT_DUMP_RE.search(s)
        if m_dump and len(re.findall(r"[.。]", s)) >= 2:
            if m_dump.group(1) and m_dump.group(2):
                span_len = int(m_dump.group(2)) - int(m_dump.group(1)) + 1
            else:
                span_len = len((m_dump.group(3) or "").split(","))
            if span_len >= 4:
                add_finding(
                    "warning",
                    "placement",
                    "PARAGRAPH_END_CITATION_DUMP",
                    f"line:{idx}",
                    f"Stacked citation range ({span_len} refs) at paragraph end; verify each prior sentence binds its specific source.",
                )

        # Sentence-level bare prior-work assertion missing any citation
        for sent in split_sentences_preserve(s):
            sent_spans = scan_line_citations(sent, is_latex=is_latex, known_keys=known_keys)
            if PRIOR_CLAIM_SIGNAL_RE.search(sent) and not sent_spans and "\\footnote{" not in sent:
                add_finding(
                    "warning",
                    "placement",
                    "UNSUPPORTED_PRIOR_CLAIM",
                    f"line:{idx}",
                    f"Sentence references prior literature/comparison without citation marker: '{sent[:100]}'.",
                )

    # 2. Sequence & Completeness ("编得顺")
    if mapping:
        expected_out_sha = (mapping.get("integrity") or {}).get("output_draft_sha256")
        if expected_out_sha and expected_out_sha != sha256_text(draft_text):
            add_finding(
                "error",
                "synchronization",
                "STALE_MAPPING_FOR_DRAFT",
                "renumber_mapping",
                "Draft SHA-256 does not match renumber_mapping.integrity.output_draft_sha256; re-run synchronization before auditing.",
            )

    unresolved_tokens = (mapping or {}).get("unresolved_tokens") or []
    for ut in unresolved_tokens:
        add_finding(
            "error",
            "synchronization",
            "PHANTOM_UNRESOLVED_CITATION",
            f"line:{ut.get('line', '?')}",
            f"In-text citation '{ut.get('token')}' ({ut.get('raw')}) does not resolve to any entry in clean_library.json.",
        )

    # Sequential numbering 1..N check in numeric/footnote mode + bibliography parity check across all modes
    if mapping and mapping.get("mode") in {"numeric", "footnote"}:
        seen_order: list[int] = []
        for occ in mapping.get("occurrences") or []:
            for rid in occ.get("resolved_ref_ids") or []:
                num = (mapping.get("ref_id_to_new_number") or {}).get(rid)
                if num and num not in seen_order:
                    seen_order.append(num)
        expected = list(range(1, len(seen_order) + 1))
        if seen_order != expected:
            add_finding(
                "error",
                "synchronization",
                "NON_SEQUENTIAL_FIRST_APPEARANCE",
                "renumber_mapping",
                f"First-appearance numbers {seen_order} deviate from sequential {expected}.",
            )

    if mapping:
        expected_bib_cnt = int((mapping.get("summary") or {}).get("final_bibliography_count") or 0)
        is_latex_footnote_only = is_latex and mapping.get("mode") == "footnote" and not ref_heading
        if expected_bib_cnt > 0 and not is_latex_footnote_only:
            if not ref_heading and not old_refs_body.strip():
                add_finding(
                    "error",
                    "synchronization",
                    "MISSING_BIBLIOGRAPHY_SECTION",
                    "references_section",
                    f"Expected {expected_bib_cnt} bibliography entries from renumber_mapping, but no reference section was found in draft.",
                )
            else:
                rendered_entries = [ln.strip() for ln in old_refs_body.splitlines() if ln.strip()]
                if len(rendered_entries) != expected_bib_cnt:
                    add_finding(
                        "error",
                        "synchronization",
                        "BIBLIOGRAPHY_PARITY_MISMATCH",
                        "references_section",
                        f"Rendered bibliography contains {len(rendered_entries)} entry line(s) vs expected {expected_bib_cnt} from renumber_mapping.",
                    )
                if mapping.get("mode") in {"numeric", "footnote"} and not is_latex and rendered_entries:
                    out_of_range = [n for n in scanned_numeric_markers if n < 1 or n > len(rendered_entries)]
                    if out_of_range:
                        add_finding(
                            "error",
                            "synchronization",
                            "IN_TEXT_NUMBER_OUT_OF_BIBLIOGRAPHY_RANGE",
                            "references_section",
                            f"In-text citation numbers {sorted(set(out_of_range))} exceed rendered bibliography count {len(rendered_entries)}.",
                        )

    # Suspicious / placeholder DOI guard
    for e in entries:
        doi = str(e.get("doi") or "").strip()
        if doi and is_suspicious_doi(doi):
            add_finding(
                "warning",
                "metadata_verification",
                "SUSPICIOUS_OR_PLACEHOLDER_DOI",
                e.get("ref_id", "REF-?"),
                f"Entry '{e.get('citekey')}' carries suspicious/malformed DOI '{doi}'; verify against original publisher record.",
            )

    # Metadata & suspicious DOI checks from clean_library
    for e in entries:
        for iss in e.get("metadata_issues") or []:
            add_finding(
                "warning" if iss.get("severity") != "critical" else "error",
                "metadata_verification",
                f"META_{str(iss.get('code', 'ISSUE')).upper()}",
                e.get("ref_id", "REF-?"),
                iss.get("message", ""),
            )

    # 3. Claim-to-Citation Semantic Alignment ("对得上")
    raw_links = (links_data or {}).get("links") or (links_data or {}).get("claim_citation_links") or []
    if not isinstance(raw_links, list):
        raw_links = []
    cited_occ_count = len((mapping or {}).get("occurrences") or [])
    cited_ref_ids = {
        rid
        for occ in ((mapping or {}).get("occurrences") or [])
        for rid in (occ.get("resolved_ref_ids") or [])
    }
    if cited_occ_count > 0 and not raw_links:
        add_finding(
            "error",
            "alignment",
            "MISSING_CLAIM_ALIGNMENT_LINKS",
            "claim_citation_links",
            f"Draft contains {cited_occ_count} citation occurrence(s) but claim_citation_links is missing or empty.",
        )

    aligned_ok = 0
    mismatch_cnt = 0
    insufficient_cnt = 0
    evaluated_valid_links = 0
    covered_ref_ids: set[str] = set()
    for idx_lk, lk in enumerate(raw_links, start=1):
        if not isinstance(lk, dict):
            add_finding(
                "error",
                "alignment",
                "MALFORMED_CLAIM_LINK",
                f"link[{idx_lk}]",
                f"Claim link entry #{idx_lk} must be a JSON object, got {type(lk).__name__}.",
            )
            mismatch_cnt += 1
            continue
        cid = str(lk.get("claim_id") or lk.get("line") or f"CLAIM-{idx_lk}")
        claim_txt = str(lk.get("claim_text") or "").strip()
        ref_key = str(lk.get("ref_id") or lk.get("citekey") or "").strip()
        entry = by_ref_id.get(ref_key) or by_citekey.get(ref_key)
        if not entry:
            add_finding("error", "alignment", "LINK_UNKNOWN_REFERENCE", cid, f"Claim link targets unknown reference '{ref_key}'.")
            mismatch_cnt += 1
            continue
        if not claim_txt:
            add_finding("error", "alignment", "MISSING_CLAIM_TEXT", cid, f"Claim link '{cid}' for '{entry['ref_id']}' is missing non-empty claim_text.")
            mismatch_cnt += 1
            continue

        if str(lk.get("review_status") or "").lower() == "pending_review":
            add_finding(
                "error",
                "alignment",
                "UNREVIEWED_CLAIM_LINK_SKELETON",
                cid,
                f"Claim link '{cid}' still carries pre-scan status 'pending_review'; confirm semantic verdict and update claim_citation_links.json.",
            )
            insufficient_cnt += 1
            continue

        raw_verdict = lk.get("support_verdict")
        verdict = str(raw_verdict or "").strip().lower()
        if not verdict or verdict not in VALID_VERDICTS:
            add_finding(
                "error",
                "alignment",
                "INVALID_OR_MISSING_VERDICT",
                cid,
                f"Claim link '{cid}' has missing or invalid support_verdict '{raw_verdict}'.",
            )
            mismatch_cnt += 1
            continue

        evaluated_valid_links += 1
        covered_ref_ids.add(entry["ref_id"])

        if verdict in {"mismatch", "topic_mismatch", "contradicts", "fabricated"}:
            add_finding(
                "error",
                "alignment",
                "CLAIM_CITATION_MISMATCH",
                cid,
                f"Claim '{claim_txt[:80]}' mismatches cited reference '{entry['ref_id']}' ({entry.get('title')}): {lk.get('rationale', '')}",
            )
            mismatch_cnt += 1
            continue
        if verdict in {"insufficient", "needs_fulltext_check", "uncertain"}:
            add_finding(
                "warning",
                "alignment",
                "INSUFFICIENT_EVIDENCE_FOR_CLAIM",
                cid,
                f"Claim '{claim_txt[:80]}' needs verification against '{entry['ref_id']}': {lk.get('rationale', '')}",
            )
            insufficient_cnt += 1
            continue

        rationale = str(lk.get("rationale") or "").strip()
        if not rationale:
            add_finding(
                "error",
                "alignment",
                "MISSING_CLAIM_RATIONALE",
                cid,
                f"Supported claim link '{cid}' must provide a non-empty verification rationale.",
            )
            mismatch_cnt += 1
            continue

        # Lexical sanity check when title+abstract/keywords exist on entry
        ref_bag = tokenize_keywords(
            " ".join(
                [
                    str(entry.get("title") or ""),
                    str(entry.get("abstract") or ""),
                    " ".join(entry.get("keywords") or []),
                ]
            )
        )
        claim_bag = tokenize_keywords(claim_txt)
        if claim_bag and ref_bag and not (claim_bag & ref_bag) and not lk.get("bilingual_bridge"):
            add_finding(
                "warning",
                "alignment",
                "LOW_LEXICAL_OVERLAP_REVIEW",
                cid,
                f"Zero keyword overlap between claim '{claim_txt[:70]}' and cited title '{entry.get('title')}'; review for mis-citation.",
            )
            insufficient_cnt += 1
        else:
            aligned_ok += 1

    if cited_ref_ids and raw_links:
        uncovered = sorted(cited_ref_ids - covered_ref_ids)
        if uncovered:
            add_finding(
                "error",
                "alignment",
                "UNCOVERED_CITED_REFERENCE",
                "claim_citation_links",
                f"Cited reference(s) {uncovered} in final manuscript lack an evaluated claim_citation_links entry.",
            )

    err_cnt = sum(1 for f in findings if f["severity"] == "error")
    warn_cnt = sum(1 for f in findings if f["severity"] == "warning")
    status = "pass" if err_cnt == 0 else "needs_revision"
    return {
        "schema_version": "citation-alignment-audit/v1",
        "status": status,
        "error_count": err_cnt,
        "warning_count": warn_cnt,
        "integrity_hashes": integrity_hashes or {"draft_sha256": sha256_text(draft_text)},
        "metrics": {
            "library_entries": len(entries),
            "unresolved_phantom_citations": len(unresolved_tokens),
            "uncited_library_entries": len((mapping or {}).get("uncited_entries") or []),
            "claim_links_evaluated": evaluated_valid_links,
            "claim_links_supported": aligned_ok,
            "claim_links_mismatched": mismatch_cnt,
            "claim_links_insufficient": insufficient_cnt,
            "cited_references_covered": len(covered_ref_ids & cited_ref_ids) if cited_ref_ids else len(covered_ref_ids),
            "cited_references_total": len(cited_ref_ids),
        },
        "findings": findings,
    }


def render_audit_md(audit: dict[str, Any]) -> str:
    m = audit["metrics"]
    lines = [
        "# 参考文献与引用一致性审计报告",
        "",
        f"- **审计状态**：`{audit['status']}`（错误：`{audit['error_count']}`，警告：`{audit['warning_count']}`）",
        "",
        "## 1. 核心核验指标",
        "",
        "| 核验项 | 数值 |",
        "|---|---|",
        f"| 去重规范文献库条目数 | `{m['library_entries']}` |",
        f"| 悬空未解析引用（Phantom Citations） | `{m['unresolved_phantom_citations']}` |",
        f"| 未被正文引用条目数 | `{m['uncited_library_entries']}` |",
        f"| 论断—文献对齐核查（通过 / 错配 / 存疑） | `{m['claim_links_supported']} / {m['claim_links_mismatched']} / {m['claim_links_insufficient']}` |",
        "",
        "## 2. 审计发现与需人工复核清单",
        "",
    ]
    if not audit["findings"]:
        lines.append("- 未发现悬空引用、编号断号、段末堆砌或张冠李戴错配。")
    else:
        for f in audit["findings"]:
            lines.append(
                f"- **[{f['severity'].upper()}] `{f['code']}`** (`{f['target']}`, pillar=`{f['pillar']}`): {f['detail']}"
            )
    return "\n".join(lines) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(description="Audit citation placement, sequence sync, and claim-source alignment.")
    parser.add_argument("--draft", required=True, help="Path to synchronized draft (.md or .tex).")
    parser.add_argument("--library", required=True, help="Path to clean_library.json.")
    parser.add_argument("--mapping", default=None, help="Optional path to renumber_mapping.json.")
    parser.add_argument("--links", default=None, help="Optional path to claim_citation_links.json.")
    parser.add_argument("--out-json", required=True, help="Output path for citation_audit.json.")
    parser.add_argument("--out-md", required=True, help="Output path for citation_audit.md.")
    parser.add_argument("--strict", action="store_true", help="Exit with code 1 if error_count > 0.")
    args = parser.parse_args()

    try:
        draft_path = require_existing_file(args.draft, label="draft")
        lib_path = require_existing_file(args.library, label="library")
        assert draft_path is not None and lib_path is not None
        draft_text = draft_path.read_text(encoding="utf-8-sig")
        library = load_strict_json_object(str(lib_path), label="library")
        mapping = load_strict_json_object(args.mapping, label="mapping") if args.mapping else None
        links = load_strict_json_object(args.links, label="links") if args.links else None
    except ValueError as exc:
        print(json.dumps({"status": "error", "error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 2

    hashes = {
        "draft_sha256": sha256_text(draft_text),
        "library_sha256": sha256_file(lib_path),
    }
    if args.mapping:
        hashes["mapping_sha256"] = sha256_file(Path(args.mapping))
    if args.links:
        hashes["links_sha256"] = sha256_file(Path(args.links))

    audit = audit_citations(
        draft_text,
        library,
        mapping=mapping,
        links_data=links,
        is_latex=(draft_path.suffix.lower() == ".tex"),
        integrity_hashes=hashes,
    )

    p_json = Path(args.out_json)
    p_md = Path(args.out_md)
    p_json.parent.mkdir(parents=True, exist_ok=True)
    p_md.parent.mkdir(parents=True, exist_ok=True)
    p_json.write_text(json.dumps(audit, ensure_ascii=False, indent=2), encoding="utf-8")
    p_md.write_text(render_audit_md(audit), encoding="utf-8")

    print(
        json.dumps(
            {
                "status": audit["status"],
                "error_count": audit["error_count"],
                "warning_count": audit["warning_count"],
                "metrics": audit["metrics"],
                "out_json": p_json.as_posix(),
                "out_md": p_md.as_posix(),
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    if args.strict and audit["error_count"] > 0:
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
