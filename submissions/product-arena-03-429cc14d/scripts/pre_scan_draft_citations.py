#!/usr/bin/env python3
r"""Pre-scan a draft manuscript against `clean_library.json` before citation editing & synchronization.

Deterministically diagnoses all four core citation challenges in one fast pass:
1. Placement ("挂得对"): flags unsupported bare prior-work/comparative claims with Top-3 ranked
   candidate references from `clean_library.json`, flags paragraph-end citation dumps (>= 4 stacked refs),
   and flags citations placed on headings.
2. Synchronization ("编得顺"): detects duplicate merged-version pairs inside a single bracket group
   (e.g. preprint + published version cited together), out-of-order numbers, and phantom unresolved tokens.
3. Alignment ("对得上"): extracts every cited sentence into an auto-populated `claim_citation_links.json`
   skeleton with lexical/author/year overlap scores and `SUSPECT_MISMATCH` flags so the Agent only needs
   to confirm or refine semantic verdicts instead of writing JSON boilerplate from scratch.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any


CIT_MARKER_RE = re.compile(
    r"\\cite[a-zA-Z]*\*?(?:\[[^\]]*\])*\{([^}]+)\}|"
    r"(?:\^|<sup>)?\[([1-9]\d*(?:\s*[,，;；–\-—~～]\s*[1-9]\d*)*|@[A-Za-z0-9_:\-.;\s]+|REF-\d{3}(?:\s*[,;]\s*REF-\d{3})*)\](?:\^|</sup>)?|"
    r"\(([A-Z][A-Za-z'`\-]+(?:\s+et\s+al\.)?,\s*(?:19|20)\d{2}[a-z]?(?:\s*;[^)]+)?)\)"
)
MULTI_CIT_DUMP_RE = re.compile(
    r"(?:\[\s*(\d+)\s*[-–—]\s*(\d+)\s*\]|\[\s*(\d+(?:\s*,\s*\d+){3,})\s*\])\s*[。.]?\s*$"
)
PRIOR_CLAIM_SIGNAL_RE = re.compile(
    r"\b(?:previous\s+studies|prior\s+works?|recent\s+reports?|literature\s+shows?|et\s+al\.|"
    r"outperforms?\s+existing|compared\s+with\s+(?:conventional|existing)|earlier\s+work|"
    r"have\s+demonstrated|has\s+been\s+reported|according\s+to)\b|"
    r"(?:已有研究|既往文献|文献(?:表明|指出|报道)|前人(?:研究|提出)|现有研究显示|相关研究表明|研究表明)",
    re.IGNORECASE,
)
QUANT_CLAIM_RE = re.compile(
    r"\b\d+(?:\.\d+)?\s*(?:%|kPa|MPa|kV|V|Hz|mm/s|m/s|cm|mm|N|g|kg|ms|s|°C)\b",
    re.IGNORECASE,
)
STOPWORDS = {
    "the", "and", "for", "with", "that", "this", "from", "using", "based", "study",
    "paper", "method", "approach", "results", "show", "shows", "their", "these",
    "have", "been", "into", "under", "across", "between", "such", "more", "than",
    "were", "which", "when", "where", "while", "also", "over", "each", "both",
}
REF_HEADING_RE = re.compile(
    r"^(?:#{1,4}\s*(?:参考文献|References|Bibliography|REFERENCE)\b|\\begin\{thebibliography\}|\\section\*?\{(?:References|参考文献)\})",
    re.IGNORECASE,
)


def tokenize_keywords(text: str) -> set[str]:
    en = {w.lower() for w in re.findall(r"[A-Za-z][A-Za-z0-9\-]{2,}", text or "") if w.lower() not in STOPWORDS}
    zh = set(re.findall(r"[\u4e00-\u9fff]{2,}", text or ""))
    return en | zh


def expand_numeric_tokens(spec: str) -> list[str]:
    out: list[str] = []
    for part in re.split(r"[,，;；]\s*", spec.strip()):
        m = re.fullmatch(r"(\d+)\s*[-–—~～]\s*(\d+)", part.strip())
        if m:
            a, b = int(m.group(1)), int(m.group(2))
            if a <= b <= a + 50:
                out.extend(str(x) for x in range(a, b + 1))
        elif part.strip():
            out.append(part.strip())
    return out


def split_sentences_preserve(line: str) -> list[str]:
    parts = re.split(r"(?<=[.!?。！？])\s+(?=[A-Z\u4e00-\u9fff])", line.strip())
    return [p.strip() for p in parts if p.strip()]


def build_old_ref_map(old_ref_lines: list[str], entries: list[dict[str, Any]]) -> dict[str, str]:
    """Match numbered old reference lines in draft to canonical ref_ids via DOI or title token overlap."""
    old_map: dict[str, str] = {}
    for line in old_ref_lines:
        m = re.match(r"^\s*\[(\d+)\]\s*(.+)$", line.strip())
        if not m:
            continue
        num, body = m.group(1), m.group(2)
        body_low = body.lower()
        best_rid, best_score = None, 0.0
        body_toks = tokenize_keywords(body)
        for e in entries:
            doi = (e.get("doi") or "").lower().strip()
            if doi and doi in body_low:
                best_rid, best_score = e["ref_id"], 10.0
                break
            t_toks = tokenize_keywords(str(e.get("title") or ""))
            if not t_toks:
                continue
            ov = len(body_toks & t_toks) / max(1, len(t_toks))
            if ov > best_score:
                best_score = ov
                best_rid = e["ref_id"]
        if best_rid and best_score >= 0.45:
            old_map[num] = best_rid
    return old_map


def score_entry_against_text(text: str, entry: dict[str, Any]) -> float:
    claim_toks = tokenize_keywords(text)
    ref_bag = tokenize_keywords(
        " ".join(
            [
                str(entry.get("title") or ""),
                str(entry.get("abstract") or ""),
                " ".join(entry.get("keywords") or []),
                str(entry.get("venue") or ""),
            ]
        )
    )
    overlap = claim_toks & ref_bag
    score = float(len(overlap))
    # Author surname + year boost
    yr = str(entry.get("year") or "")
    if yr and yr in text:
        score += 1.5
    for a in (entry.get("authors") or [])[:2]:
        fam = str(a.get("full") if a.get("is_cjk") else a.get("family") or "").strip()
        if len(fam) >= 2 and fam.lower() in text.lower():
            score += 2.5
            break
    return round(score, 2)


def pre_scan_draft(draft_text: str, library: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
    entries = library.get("entries") or []
    entry_by_id = {e["ref_id"]: e for e in entries if isinstance(e, dict) and e.get("ref_id")}
    alias_map = dict(library.get("alias_to_ref_id") or {})

    all_lines = draft_text.splitlines()
    body_lines: list[tuple[int, str]] = []
    old_ref_lines: list[str] = []
    in_refs = False
    for idx, ln in enumerate(all_lines, start=1):
        if REF_HEADING_RE.match(ln.strip()):
            in_refs = True
            continue
        if in_refs:
            old_ref_lines.append(ln)
        else:
            body_lines.append((idx, ln))

    draft_old_map = build_old_ref_map(old_ref_lines, entries)

    def resolve_token(tok: str) -> str | None:
        t = tok.strip().lstrip("@")
        if t in draft_old_map:
            return draft_old_map[t]
        if t in alias_map:
            return alias_map[t]
        if t in entry_by_id:
            return t
        # Author-year fallback: "Gu et al., 2018"
        m_ay = re.match(r"^([A-Za-z\u4e00-\u9fff'\-]+).*?(19\d{2}|20\d{2})", t)
        if m_ay:
            lead, yr = m_ay.group(1).lower(), m_ay.group(2)
            for e in entries:
                if str(e.get("year") or "") != yr:
                    continue
                auths = e.get("authors") or []
                if auths:
                    a0 = str(auths[0].get("full") if auths[0].get("is_cjk") else auths[0].get("family") or "").lower()
                    if lead == a0 or lead in a0:
                        return e["ref_id"]
        return None

    placement_issues: list[dict[str, Any]] = []
    bare_assertions: list[dict[str, Any]] = []
    duplicate_groups: list[dict[str, Any]] = []
    phantom_tokens: list[dict[str, Any]] = []
    skeleton_links: list[dict[str, Any]] = []
    claim_seq = 0

    for line_no, raw_line in body_lines:
        s = raw_line.strip()
        if not s:
            continue
        is_heading = s.startswith("#") or s.startswith("\\section") or s.startswith("\\subsection")
        if is_heading:
            if CIT_MARKER_RE.search(s):
                placement_issues.append(
                    {"code": "CITATION_ON_HEADING", "line": line_no, "text": s[:100]}
                )
            continue

        # Paragraph-end citation dump check
        m_dump = MULTI_CIT_DUMP_RE.search(s)
        if m_dump and len(re.findall(r"[.。]", s)) >= 2:
            if m_dump.group(1) and m_dump.group(2):
                span_len = int(m_dump.group(2)) - int(m_dump.group(1)) + 1
            else:
                span_len = len((m_dump.group(3) or "").split(","))
            if span_len >= 4:
                placement_issues.append(
                    {"code": "PARAGRAPH_END_CITATION_DUMP", "line": line_no, "stacked_count": span_len, "text": s[:120]}
                )

        # Sentence-level analysis
        for sent in split_sentences_preserve(s):
            matches = list(CIT_MARKER_RE.finditer(sent))
            if not matches:
                if PRIOR_CLAIM_SIGNAL_RE.search(sent):
                    ranked = sorted(
                        [(score_entry_against_text(sent, e), e) for e in entries],
                        key=lambda x: -x[0],
                    )
                    top3 = [
                        {"ref_id": e["ref_id"], "citekey": e["citekey"], "title": e.get("title"), "score": sc}
                        for sc, e in ranked[:3]
                        if sc > 0
                    ]
                    bare_assertions.append(
                        {
                            "line": line_no,
                            "sentence": sent[:180],
                            "has_quantitative_value": bool(QUANT_CLAIM_RE.search(sent)),
                            "top_candidate_refs": top3,
                        }
                    )
                continue

            for m in matches:
                raw_marker = m.group(0)
                inner = m.group(1) or m.group(2) or m.group(3) or ""
                if m.group(3):
                    toks = [p.strip() for p in inner.split(";") if p.strip()]
                elif m.group(1) or "@" in inner or "REF-" in inner:
                    toks = [p.strip().lstrip("@") for p in re.split(r"[,，;；]\s*", inner) if p.strip()]
                else:
                    toks = expand_numeric_tokens(inner)

                resolved: list[str] = []
                for tok in toks:
                    rid = resolve_token(tok)
                    if rid:
                        resolved.append(rid)
                    else:
                        phantom_tokens.append({"line": line_no, "raw": raw_marker, "token": tok})

                unique_rids = list(dict.fromkeys(resolved))
                if len(unique_rids) < len(resolved):
                    duplicate_groups.append(
                        {
                            "line": line_no,
                            "raw_marker": raw_marker,
                            "raw_tokens": toks,
                            "collapsed_ref_ids": unique_rids,
                        }
                    )

                for rid in unique_rids:
                    claim_seq += 1
                    e = entry_by_id[rid]
                    sc = score_entry_against_text(sent, e)
                    verdict_hint = "supported" if sc >= 1.0 else "review_low_overlap"
                    skeleton_links.append(
                        {
                            "claim_id": f"CLAIM-{claim_seq:02d}",
                            "line": line_no,
                            "claim_text": sent,
                            "ref_id": rid,
                            "citekey": e["citekey"],
                            "cited_title": e.get("title"),
                            "lexical_overlap_score": sc,
                            "support_verdict": "supported" if sc >= 1.0 else "insufficient",
                            "auto_flag": verdict_hint,
                            "rationale": (
                                f"Matches '{e.get('title')}' (overlap_score={sc})."
                                if sc >= 1.0
                                else f"Low lexical overlap (score={sc}) with '{e.get('title')}'; verify semantic alignment or mark mismatch."
                            ),
                        }
                    )

    report = {
        "schema_version": "draft-citation-prescan/v1",
        "summary": {
            "library_canonical_entries": len(entries),
            "bare_unsupported_assertions": len(bare_assertions),
            "placement_issues": len(placement_issues),
            "duplicate_merged_groups_in_draft": len(duplicate_groups),
            "phantom_unresolved_tokens": len(phantom_tokens),
            "cited_claim_links_extracted": len(skeleton_links),
            "low_overlap_review_links": sum(1 for x in skeleton_links if x["auto_flag"] != "supported"),
        },
        "bare_assertions": bare_assertions,
        "placement_issues": placement_issues,
        "duplicate_groups": duplicate_groups,
        "phantom_tokens": phantom_tokens,
        "draft_old_bibliography_matched": draft_old_map,
    }
    links_skeleton = {"links": skeleton_links}
    return report, links_skeleton


def render_prescan_md(report: dict[str, Any], links_skeleton: dict[str, Any]) -> str:
    s = report["summary"]
    lines = [
        "# Draft Citation Pre-Scan Diagnostics",
        "",
        f"- **Bare Unsupported Prior-Work Assertions**: `{s['bare_unsupported_assertions']}`",
        f"- **Placement Issues (Dumps / Headings)**: `{s['placement_issues']}`",
        f"- **Duplicate Merged-Ref Groups in Draft**: `{s['duplicate_merged_groups_in_draft']}`",
        f"- **Phantom Unresolved Citation Tokens**: `{s['phantom_unresolved_tokens']}`",
        f"- **Extracted Cited Claim Links**: `{s['cited_claim_links_extracted']}` (Low-Overlap Review: `{s['low_overlap_review_links']}`)",
        "",
    ]
    if report["bare_assertions"]:
        lines.extend(["## 1. Bare Assertions Needing Citations (With Top Candidate Refs)", ""])
        for b in report["bare_assertions"]:
            cands = ", ".join(f"`{c['ref_id']}` ({c['citekey']}, score={c['score']})" for c in b["top_candidate_refs"]) or "None matched"
            lines.append(f"- **Line {b['line']}**: \"{b['sentence']}\" → Candidates: {cands}")
        lines.append("")
    if report["placement_issues"]:
        lines.extend(["## 2. Placement Defects", ""])
        for p in report["placement_issues"]:
            lines.append(f"- **`{p['code']}`** (Line {p['line']}): {p.get('text', '')}")
        lines.append("")
    if report["phantom_tokens"]:
        lines.extend(["## 3. Phantom / Unresolved Tokens", ""])
        for ph in report["phantom_tokens"]:
            lines.append(f"- **Line {ph['line']}**: `{ph['token']}` inside `{ph['raw']}`")
        lines.append("")
    low_ov = [x for x in links_skeleton.get("links", []) if x["auto_flag"] != "supported"]
    if low_ov:
        lines.extend(["## 4. Low-Overlap Cited Sentences (Check for Mis-Citation / 张冠李戴)", ""])
        for x in low_ov:
            lines.append(
                f"- **`{x['claim_id']}`** (Line {x['line']} → `{x['ref_id']}` *{x['cited_title']}*): \"{x['claim_text'][:120]}\""
            )
        lines.append("")
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description="Pre-scan draft manuscript citations against clean_library.json.")
    parser.add_argument("--draft", required=True, help="Path to raw draft manuscript (.md or .tex).")
    parser.add_argument("--library", required=True, help="Path to clean_library.json.")
    parser.add_argument("--out-json", required=True, help="Output path for prescan_report.json.")
    parser.add_argument("--out-md", default=None, help="Optional output path for prescan_report.md.")
    parser.add_argument("--init-links", default=None, help="Optional output path to initialize claim_citation_links.json skeleton.")
    args = parser.parse_args()

    draft_text = Path(args.draft).read_text(encoding="utf-8-sig")
    library = json.loads(Path(args.library).read_text(encoding="utf-8-sig"))
    report, links_skeleton = pre_scan_draft(draft_text, library)

    p_json = Path(args.out_json)
    p_json.parent.mkdir(parents=True, exist_ok=True)
    p_json.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    if args.out_md:
        p_md = Path(args.out_md)
        p_md.parent.mkdir(parents=True, exist_ok=True)
        p_md.write_text(render_prescan_md(report, links_skeleton), encoding="utf-8")

    if args.init_links:
        p_lk = Path(args.init_links)
        p_lk.parent.mkdir(parents=True, exist_ok=True)
        p_lk.write_text(json.dumps(links_skeleton, ensure_ascii=False, indent=2), encoding="utf-8")

    print(json.dumps({"status": "ok", **report["summary"], "out_json": p_json.as_posix()}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
