#!/usr/bin/env python3
"""Populate locked `glossary.json` and `bilingual_segments.json` cleanly from a compact translation pack."""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from contract_guard import (  # noqa: E402
    ContractGuardError,
    assert_safe_io_paths,
    canonical_json_sha256,
    dump_strict_json,
    extract_strict_zh_locked,
    load_strict_json_object,
)


def _norm_ws(text: str) -> str:
    return re.sub(r"\s+", " ", text.replace("\r\n", "\n").replace("\r", "\n")).strip()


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
    parser.add_argument("--user-glossary", default=None, help="Optional mandatory user glossary JSON to preserve & verify.")
    parser.add_argument(
        "--merge-existing",
        default=None,
        help="Optional existing bilingual_segments.json to preserve previously translated batches during incremental translation.",
    )
    parser.add_argument("--out-glossary", required=True, help="Output path for locked glossary.json")
    parser.add_argument("--out-bilingual", required=True, help="Output path for bilingual_segments.json")
    args = parser.parse_args()

    try:
        p_seg = Path(args.segments)
        p_pack = Path(args.pack)
        p_ug = Path(args.user_glossary) if args.user_glossary else None
        p_prev = Path(args.merge_existing) if args.merge_existing else None
        p_gl = Path(args.out_glossary)
        p_bi = Path(args.out_bilingual)

        # Allow in-place incremental update (--merge-existing == --out-bilingual, --user-glossary == --out-glossary)
        # after strict read; enforce strict collision check for all other inputs.
        same_merge_out = p_prev is not None and p_prev.resolve(strict=False) == p_bi.resolve(strict=False)
        same_ug_out = p_ug is not None and p_ug.resolve(strict=False) == p_gl.resolve(strict=False)
        checked_inputs: list[Path | None] = [p_seg, p_pack]
        if not same_ug_out:
            checked_inputs.append(p_ug)
        if not same_merge_out:
            checked_inputs.append(p_prev)
        assert_safe_io_paths(checked_inputs, [p_gl, p_bi])

        seg_data = load_strict_json_object(p_seg, label="segments.json")
        pack = load_strict_json_object(p_pack, label="translation_pack.json")
        user_gl = load_strict_json_object(p_ug, label="user_glossary.json") if p_ug else None

        cur_segments_sha256 = canonical_json_sha256(seg_data)
        prev_map: dict[str, dict[str, Any]] = {}
        if p_prev is not None:
            prev_data = load_strict_json_object(p_prev, label="merge_existing bilingual_segments.json")
            prev_src = str(prev_data.get("source_file") or "").strip()
            cur_src = str(seg_data.get("source_file") or "").strip()
            if prev_src and cur_src and prev_src != cur_src:
                raise ContractGuardError(
                    f"Refusing cross-document --merge-existing: previous source_file '{prev_src}' != current '{cur_src}'."
                )
            prev_seg_sha = prev_data.get("segments_sha256")
            if not isinstance(prev_seg_sha, str) or prev_seg_sha != cur_segments_sha256:
                raise ContractGuardError(
                    "Refusing --merge-existing: 'segments_sha256' missing or does not match current segments.json (possible different document or re-segmentation)."
                )
            prev_segs = prev_data.get("segments")
            if not isinstance(prev_segs, list):
                raise ContractGuardError("merge_existing bilingual_segments.json 'segments' must be a JSON array.")
            for item in prev_segs:
                if not isinstance(item, dict) or not isinstance(item.get("segment_id"), str) or not item["segment_id"].strip():
                    raise ContractGuardError("merge_existing bilingual_segments.json contains an item without valid 'segment_id'.")
                psid = item["segment_id"].strip()
                if psid in prev_map:
                    raise ContractGuardError(f"merge_existing bilingual_segments.json contains duplicate segment_id '{psid}'.")
                prev_map[psid] = item

        segs = seg_data.get("segments")
        if not isinstance(segs, list) or len(segs) == 0:
            raise ContractGuardError("segments.json 'segments' must be a non-empty JSON array.")

        raw_terms = pack.get("terms") if "terms" in pack else pack.get("locked_terms", [])
        if not isinstance(raw_terms, list):
            raise ContractGuardError("translation_pack.json 'terms' must be a JSON array.")

        trans_map = pack.get("translations", {})
        if not isinstance(trans_map, dict):
            raise ContractGuardError("translation_pack.json 'translations' must be a JSON object.")

        # Validate & merge mandatory user glossary + pack terms (no silent drop or conflict)
        merged_raw: list[dict[str, Any]] = []
        seen_by_canon: dict[str, str] = {}

        if user_gl is not None:
            if "terms" not in user_gl and "locked_terms" not in user_gl:
                raise ContractGuardError("user_glossary.json must contain a 'terms' (or 'locked_terms') array.")
            ug_terms = user_gl.get("terms") if "terms" in user_gl else user_gl.get("locked_terms")
            if not isinstance(ug_terms, list):
                raise ContractGuardError("user_glossary.json 'terms' must be a JSON array.")
            for idx, ut in enumerate(ug_terms, 1):
                if not isinstance(ut, dict) or not isinstance(ut.get("en"), str) or not ut["en"].strip():
                    raise ContractGuardError(f"user_glossary.json term #{idx} must be an object with non-empty string 'en'.")
                zh_val = extract_strict_zh_locked(ut, f"user_glossary.json term #{idx}")
                canon = str(ut.get("canonical_en") or ut["en"]).strip().lower()
                if canon in seen_by_canon and seen_by_canon[canon] != zh_val:
                    raise ContractGuardError(
                        f"Conflicting zh_locked for user term '{canon}': '{seen_by_canon[canon]}' vs '{zh_val}'."
                    )
                seen_by_canon[canon] = zh_val
                merged_raw.append(ut)

        for idx, t in enumerate(raw_terms, 1):
            if not isinstance(t, dict) or not isinstance(t.get("en"), str) or not t["en"].strip():
                raise ContractGuardError(f"translation_pack.json term #{idx} must be an object with non-empty string 'en'.")
            en = t["en"].strip()
            zh_locked = extract_strict_zh_locked(t, f"translation_pack.json term #{idx}")
            canon = str(t.get("canonical_en") or en).strip().lower()
            if canon in seen_by_canon:
                if seen_by_canon[canon] != zh_locked:
                    raise ContractGuardError(
                        f"Conflicting zh_locked for term '{en}': '{seen_by_canon[canon]}' vs '{zh_locked}'."
                    )
                continue
            seen_by_canon[canon] = zh_locked
            merged_raw.append(t)

        locked_terms: list[dict[str, Any]] = []
        for idx, t in enumerate(merged_raw, 1):
            en = str(t["en"]).strip()
            zh_locked = str(t.get("zh_locked") or t.get("zh") or "").strip()
            pat = _compile_term_pattern(en)
            occ_segs: list[str] = []
            sec_roles: list[str] = []
            for s in segs:
                if not isinstance(s, dict) or s.get("unit_type") == "reference":
                    continue
                if pat.search(str(s.get("source_text") or "")):
                    occ_segs.append(str(s.get("segment_id") or ""))
                    r = _role_bucket(str(s.get("unit_type") or "paragraph"), str(s.get("section_title") or ""))
                    if r not in sec_roles:
                        sec_roles.append(r)
            locked_terms.append(
                {
                    "term_id": t.get("term_id") or f"TERM-{idx:03d}",
                    "en": en,
                    "canonical_en": str(t.get("canonical_en") or en.lower()).strip().lower(),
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
            "generated_by": "scientific-paper-translator",
            "source_file": seg_data.get("source_file"),
            "domain": pack.get("domain") or "scientific_literature",
            "lock_policy": "全篇唯一译名：标题、摘要、正文、图表题注与结论强制统一；首次缩写需同时出现锁定中文全称与英文缩写。",
            "terms": locked_terms,
        }

        bi_segments: list[dict[str, Any]] = []
        translated_count = 0
        for s in segs:
            if not isinstance(s, dict) or not isinstance(s.get("segment_id"), str) or not s["segment_id"].strip():
                raise ContractGuardError("segments.json contains an item without a valid string 'segment_id'.")
            sid = s["segment_id"].strip()
            utype = str(s.get("unit_type") or "paragraph")
            src_text = str(s.get("source_text") or "")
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
            elif entry is None:
                prev_item = prev_map.get(sid)
                prev_matches_source = (
                    prev_item is not None
                    and _norm_ws(str(prev_item.get("source_text") or "")) == _norm_ws(src_text)
                    and str(prev_item.get("locator") or "").strip() == str(s.get("locator") or "").strip()
                    and str(prev_item.get("unit_type") or "paragraph") == utype
                )
                if prev_matches_source and str(prev_item.get("target_text") or "").strip():
                    tgt = str(prev_item.get("target_text") or "").strip()
                    notes = str(prev_item.get("translation_notes") or "").strip()
                    uncerts = list(prev_item.get("uncertainties") or [])
                    keep_orig = bool(prev_item.get("keep_original", utype == "reference"))
                else:
                    tgt = src_text if utype == "reference" else ""
                    notes = "参考文献保持原条文溯源。" if utype == "reference" else ""
                    uncerts = []
                    keep_orig = utype == "reference"
            else:
                raise ContractGuardError(
                    f"translation_pack.json entry for '{sid}' must be string or object, got {type(entry).__name__}."
                )

            if keep_orig and utype == "reference":
                tgt = src_text
                if not notes:
                    notes = "参考文献保持原条文溯源。"

            if tgt:
                translated_count += 1

            bi_segments.append(
                {
                    "segment_id": sid,
                    "order": s.get("order_index") if "order_index" in s else s.get("order"),
                    "section_title": s.get("section_title"),
                    "section_level": s.get("section_level"),
                    "unit_type": utype,
                    "locator": s.get("locator"),
                    "invariants": s.get("invariants") or {},
                    "source_text": src_text,
                    "target_text": tgt,
                    "keep_original": keep_orig,
                    "translation_notes": notes,
                    "uncertainties": uncerts,
                }
            )

        bi_payload = {
            "schema_version": "1.0",
            "generated_by": "scientific-paper-translator",
            "case_id": seg_data.get("case_id"),
            "source_file": seg_data.get("source_file"),
            "segments_sha256": cur_segments_sha256,
            "reference_policy": "keep_original",
            "segments": bi_segments,
        }

        dump_strict_json(p_gl, glossary_payload)
        dump_strict_json(p_bi, bi_payload)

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
    except ContractGuardError as exc:
        print(json.dumps({"error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
