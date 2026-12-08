#!/usr/bin/env python3
"""Populate locked `glossary.json` and `bilingual_segments.json` cleanly from a compact translation pack."""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any


def _role_bucket(unit_type: str, section_title: str) -> str:
    sec_low = (section_title or "").lower()
    if unit_type == "title":
        return "title"
    if unit_type == "abstract" or "abstract" in sec_low:
        return "abstract"
    if unit_type == "caption":
        return "caption"
    if "conclusion" in sec_low:
        return "conclusion"
    return "body"


def _compile_term_pattern(en: str) -> re.Pattern[str]:
    parts = [re.escape(w) for w in en.strip().split() if w]
    if not parts:
        return re.compile(r"(?!x)x")
    pat = r"(?<![A-Za-z0-9])" + r"[\s\-]+".join(parts) + r"s?(?![A-Za-z0-9])"
    return re.compile(pat, re.IGNORECASE)


def main() -> int:
    parser = argparse.ArgumentParser(description="Apply compact glossary & segment translations to Reading 03 outputs.")
    parser.add_argument("--segments", required=True, help="Path to segments.json")
    parser.add_argument("--pack", required=True, help="Path to compact translation_pack.json")
    parser.add_argument("--out-glossary", required=True, help="Output path for locked glossary.json")
    parser.add_argument("--out-bilingual", required=True, help="Output path for bilingual_segments.json")
    args = parser.parse_args()

    seg_data = json.loads(Path(args.segments).read_text(encoding="utf-8-sig"))
    pack = json.loads(Path(args.pack).read_text(encoding="utf-8-sig"))

    segs = seg_data.get("segments") or []
    raw_terms = pack.get("terms") or pack.get("locked_terms") or []
    trans_map = pack.get("translations") or {}

    locked_terms: list[dict[str, Any]] = []
    for idx, t in enumerate(raw_terms, 1):
        if not isinstance(t, dict) or not t.get("en"):
            continue
        en = str(t["en"]).strip()
        zh_locked = str(t.get("zh_locked") or t.get("zh") or "").strip()
        if not zh_locked:
            continue
        pat = _compile_term_pattern(en)
        occ_segs: list[str] = []
        sec_roles: list[str] = []
        for s in segs:
            if s.get("unit_type") == "reference":
                continue
            if pat.search(str(s.get("source_text") or "")):
                occ_segs.append(s["segment_id"])
                r = _role_bucket(s.get("unit_type", "paragraph"), s.get("section_title", ""))
                if r not in sec_roles:
                    sec_roles.append(r)
        locked_terms.append(
            {
                "term_id": t.get("term_id") or f"TERM-{idx:03d}",
                "en": en,
                "canonical_en": t.get("canonical_en") or en.lower(),
                "abbr": str(t.get("abbr") or "").strip(),
                "zh_locked": zh_locked,
                "allowed_variants": list(t.get("allowed_variants") or []),
                "forbidden_zh": list(t.get("forbidden_zh") or []),
                "require_first_full_zh": bool(t.get("require_first_full_zh", True)),
                "occurrences": len(occ_segs),
                "segment_ids": occ_segs,
                "sections_present": sec_roles,
                "locked": True,
            }
        )

    glossary_payload = {
        "schema_version": "1.0",
        "source_file": seg_data.get("source_file"),
        "domain": pack.get("domain") or "scientific_literature",
        "lock_policy": "全篇唯一译名：标题、摘要、正文、图表题注与结论强制统一；首次缩写需同时出现锁定中文全称与英文缩写。",
        "terms": locked_terms,
    }

    bi_segments: list[dict[str, Any]] = []
    translated_count = 0
    for s in segs:
        sid = s["segment_id"]
        utype = s.get("unit_type", "paragraph")
        entry = trans_map.get(sid)
        if isinstance(entry, str):
            tgt = entry
            notes = ""
            uncerts: list[Any] = []
            keep_orig = utype == "reference"
        elif isinstance(entry, dict):
            tgt = str(entry.get("target_text") or "").strip()
            notes = str(entry.get("translation_notes") or "").strip()
            uncerts = list(entry.get("uncertainties") or [])
            keep_orig = bool(entry.get("keep_original", utype == "reference"))
        else:
            tgt = s.get("source_text", "") if utype == "reference" else ""
            notes = "参考文献保持原条文溯源。" if utype == "reference" else ""
            uncerts = []
            keep_orig = utype == "reference"

        if utype == "reference" and not tgt:
            tgt = s.get("source_text", "")
            keep_orig = True
        if tgt:
            translated_count += 1

        bi_segments.append(
            {
                "segment_id": sid,
                "order": s.get("order"),
                "section_title": s.get("section_title"),
                "section_level": s.get("section_level"),
                "unit_type": utype,
                "locator": s.get("locator"),
                "invariants": s.get("invariants") or {},
                "source_text": s.get("source_text", ""),
                "target_text": tgt,
                "keep_original": keep_orig,
                "translation_notes": notes,
                "uncertainties": uncerts,
            }
        )

    bi_payload = {
        "schema_version": "1.0",
        "case_id": seg_data.get("case_id"),
        "source_file": seg_data.get("source_file"),
        "reference_policy": "keep_original",
        "segments": bi_segments,
    }

    p_gl = Path(args.out_glossary)
    p_bi = Path(args.out_bilingual)
    p_gl.parent.mkdir(parents=True, exist_ok=True)
    p_bi.parent.mkdir(parents=True, exist_ok=True)
    p_gl.write_text(json.dumps(glossary_payload, ensure_ascii=False, indent=2), encoding="utf-8")
    p_bi.write_text(json.dumps(bi_payload, ensure_ascii=False, indent=2), encoding="utf-8")

    print(
        json.dumps(
            {
                "status": "ok",
                "locked_terms": len(locked_terms),
                "total_segments": len(bi_segments),
                "translated_segments": translated_count,
                "out_glossary": p_gl.as_posix(),
                "out_bilingual": p_bi.as_posix(),
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
