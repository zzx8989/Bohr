#!/usr/bin/env python3
"""Shared Single Source of Truth (SSOT) utilities for reference & citation management.

Unifies across ingestion, pre-scan, synchronization, alignment auditing, and result assembly:
- Bytecode suppression (`sys.dont_write_bytecode = True`)
- Strict JSON validation, file existence guards, SHA-256 content binding, & `case_id` extraction
- DOI normalization, extraction, and syntactic validation (without false Wiley `10.1111/` flags)
- Bilingual EN + CJK 2-gram keyword tokenization & Unicode/CJK sentence splitting
- Bidirectional author-year disambiguation suffix codec (`a`..`z`, `aa`...) & sorting
- Manuscript section splitting preserving post-bibliography Markdown appendices & LaTeX tails
- Unified multiline-aware citation span scanning & canonical token resolution
"""

from __future__ import annotations

import sys

sys.dont_write_bytecode = True

import hashlib
import json
import math
import re
import unicodedata
from pathlib import Path
from typing import Any


CJK_RE = re.compile(r"[\u4e00-\u9fff]")
DOI_EXTRACT_RE = re.compile(r"(10\.\d{4,9}/[^\s,;\"'<>\]）)]+)", re.IGNORECASE)
DOI_VALID_RE = re.compile(r"^10\.\d{4,9}/[-._;()/:A-Za-z0-9]+$")
# Note: 10.1111/ is Wiley-Blackwell's real DOI prefix and MUST NOT be flagged as fabricated.
SUSPICIOUS_DOI_RE = re.compile(
    r"^(10\.(?:0000|1234|9999)/|10\.\d{4,9}/.*(?:fake|placeholder|example|dummy|tbd|xxx|todo|test[-_]?doi).*)",
    re.IGNORECASE,
)

STOPWORDS_EN = {
    "the", "and", "for", "with", "that", "this", "from", "using", "based", "study",
    "paper", "method", "approach", "results", "show", "shows", "their", "these",
    "have", "been", "into", "under", "across", "between", "such", "more", "than",
    "were", "which", "when", "where", "while", "also", "over", "each", "both",
    "being", "through", "about", "after", "before", "there", "could",
}
CJK_STOP_BIGRAMS = {
    "研究", "设计", "基于", "分析", "方法", "模型", "系统", "一种", "综述", "实验",
    "结果", "表明", "指出", "提出", "报道", "显示", "进行", "开展", "工作", "文献",
    "参考", "以及", "通过", "针对", "已有", "相关", "现有", "可以", "用于", "具有",
}

NON_CITATION_BRACKET_PREFIXES = (
    "EV-",
    "GAP-",
    "CONFLICT-",
    "TODO",
    "TBD",
    "NOTE",
    "待作者确认",
    "冲突",
)

GBT_TYPE_CODES = {
    "J", "C", "M", "D", "R", "P", "S", "Z", "N", "G", "A",
    "EB/OL", "J/OL", "M/OL", "C/OL", "D/OL", "R/OL",
}

CN_SURNAME_PINYIN: dict[str, set[str]] = {
    "王": {"wang"}, "李": {"li", "lee"}, "张": {"zhang", "chang"}, "刘": {"liu", "lau"},
    "陈": {"chen", "chan"}, "杨": {"yang", "yeung"}, "黄": {"huang", "wong"}, "赵": {"zhao", "chao"},
    "吴": {"wu", "ng"}, "周": {"zhou", "chou", "chow"}, "徐": {"xu", "hsu"}, "孙": {"sun"},
    "马": {"ma"}, "朱": {"zhu", "chu"}, "胡": {"hu"}, "郭": {"guo", "kwok", "kuo"},
    "何": {"he", "ho"}, "高": {"gao", "kao"}, "林": {"lin", "lam"}, "罗": {"luo", "lo"},
    "郑": {"zheng", "cheng"}, "梁": {"liang", "leung"}, "谢": {"xie", "hsieh"}, "宋": {"song", "sung"},
    "唐": {"tang"}, "许": {"xu", "hui"}, "韩": {"han"}, "冯": {"feng", "fung"},
    "邓": {"deng", "tang"}, "曹": {"cao", "tsao"}, "彭": {"peng"}, "曾": {"zeng", "tsang"},
    "肖": {"xiao", "hsiao"}, "田": {"tian"}, "董": {"dong"}, "袁": {"yuan"},
    "潘": {"pan"}, "于": {"yu"}, "蒋": {"jiang", "chiang"}, "蔡": {"cai", "tsai"},
    "余": {"yu"}, "杜": {"du", "tu"}, "叶": {"ye", "yip"}, "程": {"cheng"},
    "苏": {"su"}, "魏": {"wei"}, "吕": {"lv", "lu", "lyu"}, "丁": {"ding"},
    "任": {"ren"}, "沈": {"shen"}, "姚": {"yao"}, "卢": {"lu"},
    "姜": {"jiang"}, "崔": {"cui", "tsui"}, "钟": {"zhong", "chung"}, "谭": {"tan", "tam"},
    "陆": {"lu"}, "汪": {"wang"}, "范": {"fan"}, "金": {"jin", "kim"},
    "石": {"shi"}, "廖": {"liao"}, "贾": {"jia"}, "夏": {"xia"},
    "韦": {"wei"}, "付": {"fu"}, "方": {"fang"}, "白": {"bai"},
    "邹": {"zou"}, "孟": {"meng"}, "熊": {"xiong"}, "秦": {"qin"},
    "邱": {"qiu"}, "江": {"jiang"}, "尹": {"yin"}, "薛": {"xue"},
    "闫": {"yan"}, "段": {"duan"}, "雷": {"lei"}, "侯": {"hou"},
    "龙": {"long"}, "史": {"shi"}, "陶": {"tao"}, "黎": {"li"},
    "贺": {"he"}, "顾": {"gu", "ku"}, "毛": {"mao"}, "郝": {"hao"},
    "龚": {"gong"}, "邵": {"shao"}, "万": {"wan"}, "钱": {"qian"},
    "严": {"yan"}, "覃": {"qin"}, "武": {"wu"}, "戴": {"dai"},
    "莫": {"mo"}, "孔": {"kong"}, "向": {"xiang"}, "汤": {"tang"},
    "牛": {"niu"},
}

REF_HEADING_MD_RE = re.compile(
    r"^\s*(#{1,4})\s*(?:References|Bibliography|Works\s+Cited|参考文献|引用文献)\s*$",
    re.IGNORECASE,
)
APPENDIX_HEADING_MD_RE = re.compile(
    r"^\s*#{1,4}\s*(?:Appendix|Appendices|附录)\b",
    re.IGNORECASE,
)
LATEX_CITE_CMD_RE = re.compile(
    r"\\(cite[a-zA-Z]*|autocite|parencite|textcite|footcite)(\*?)((?:\[[^\]]*\])*)\{([^}]+)\}"
)
MD_CITE_WRAPPER_RE = re.compile(
    r"(\^\[([^\]]+)\]\^|<sup>\[([^\]]+)\]</sup>|\[\^([1-9]\d*)\](?!:)|\[([^\]]+)\])"
)
AUTHOR_YEAR_PAREN_RE = re.compile(r"\(([^()]{5,180})\)")
PROSE_PAREN_LEAD_RE = re.compile(
    r"^(?:e\.g\.|i\.e\.|see|cf\.|approx\.|ca\.|fig\.?|figure|table|eq\.?|section|sec\.?|note|例|如|见|图|表|式)\b",
    re.IGNORECASE,
)
AY_SEGMENT_RE = re.compile(
    r"^\s*([^\W\d_][\w\s'`\-\.&,·]{0,70}?)[,，]\s*((?:1[89]\d{2}|20\d{2})[a-z]{0,3})\s*$",
    re.UNICODE,
)
_EN_ABBREV_RE = re.compile(r"(?:\bet\s+al|\bFig|\bEq|\bSec|\be\.g|\bi\.e|\bDr|\bProf|\bvs|\bNo|\bVol|\bpp|\bp)\.$", re.IGNORECASE)


# ---------------------------------------------------------------------------
# Strict JSON, File & Hash Helpers
# ---------------------------------------------------------------------------
def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def require_existing_file(path: str | None, label: str = "file") -> Path | None:
    if path is None or str(path).strip() == "":
        return None
    p = Path(path)
    if not p.exists() or not p.is_file():
        raise ValueError(f"{label} file not found or not a regular file: '{path}'")
    return p


def _reject_non_finite(token: str) -> Any:
    raise ValueError(f"Non-standard JSON numeric constant '{token}' is not allowed.")


def _parse_finite_float(token: str) -> float:
    val = float(token)
    if not math.isfinite(val):
        raise ValueError(f"Non-finite JSON float '{token}' is not allowed.")
    return val


def assert_json_finite(obj: Any, path: str = "$") -> None:
    if isinstance(obj, float):
        if not math.isfinite(obj):
            raise ValueError(f"Non-finite float at {path} is not allowed.")
    elif isinstance(obj, dict):
        for k, v in obj.items():
            assert_json_finite(v, f"{path}.{k}")
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            assert_json_finite(v, f"{path}[{i}]")


def load_strict_json_object(path: str | None, label: str = "json") -> dict[str, Any]:
    if path is None or str(path).strip() == "":
        return {}
    p = require_existing_file(path, label=label)
    assert p is not None
    try:
        raw = p.read_text(encoding="utf-8-sig")
    except (OSError, UnicodeDecodeError) as exc:
        raise ValueError(f"Cannot read {label} '{path}': {type(exc).__name__}: {exc}") from exc
    try:
        data = json.loads(raw, parse_constant=_reject_non_finite, parse_float=_parse_finite_float)
    except (json.JSONDecodeError, ValueError) as exc:
        raise ValueError(f"Malformed JSON in {label} '{path}': {exc}") from exc
    if not isinstance(data, dict):
        raise ValueError(f"{label} '{path}' must be a JSON object, got {type(data).__name__}.")
    assert_json_finite(data)
    return data


def load_json_optional(path: str | None) -> dict[str, Any]:
    if not path:
        return {}
    p = Path(path)
    if not p.exists():
        return {}
    data = json.loads(
        p.read_text(encoding="utf-8-sig"),
        parse_constant=_reject_non_finite,
        parse_float=_parse_finite_float,
    )
    return data if isinstance(data, dict) else {}


def extract_case_id(case_data: dict[str, Any]) -> str | None:
    for key in ("case_id", "id"):
        val = case_data.get(key)
        if isinstance(val, str) and val.strip():
            return val.strip()
    return None


# ---------------------------------------------------------------------------
# DOI, Author Sorting & Suffix Codec SSOT
# ---------------------------------------------------------------------------
def normalize_doi(raw_doi: str) -> str:
    if not raw_doi:
        return ""
    s = raw_doi.strip()
    s = re.sub(r"^https?://(?:dx\.)?doi\.org/", "", s, flags=re.IGNORECASE)
    s = re.sub(r"^doi\s*[:：]\s*", "", s, flags=re.IGNORECASE)
    s = s.strip().rstrip(".,;；。")
    return s.lower()


def extract_doi_from_text(text: str) -> str:
    if not text:
        return ""
    m = DOI_EXTRACT_RE.search(text)
    if not m:
        return ""
    return normalize_doi(m.group(1))


def is_formal_doi(doi: str) -> bool:
    if not doi:
        return False
    return not doi.lower().startswith("10.48550/arxiv")


def is_suspicious_doi(doi: str) -> bool:
    d = (doi or "").strip()
    if not d:
        return False
    return (not DOI_VALID_RE.match(d)) or bool(SUSPICIOUS_DOI_RE.match(d))


def index_to_alpha_suffix(idx: int) -> str:
    """Convert 0-based index to bijective lowercase suffix: 0->a, 25->z, 26->aa."""
    n = idx + 1
    chars: list[str] = []
    while n > 0:
        n, rem = divmod(n - 1, 26)
        chars.append(chr(ord("a") + rem))
    return "".join(reversed(chars))


def alpha_suffix_to_index(suffix: str) -> int:
    """Convert lowercase suffix ('a'->0, 'z'->25, 'aa'->26) back to 0-based index."""
    s = (suffix or "").strip().lower()
    if not s or not s.isalpha():
        return -1
    val = 0
    for ch in s:
        val = val * 26 + (ord(ch) - ord("a") + 1)
    return val - 1


def first_author_surname(rec: dict[str, Any]) -> str:
    authors = rec.get("authors") or []
    if not authors:
        return ""
    return unicodedata.normalize("NFKC", str(authors[0].get("family") or "")).lower().strip()


def author_sort_key(entry: dict[str, Any], style: str = "apa7") -> tuple[int, str, str, str]:
    lang = entry.get("language", "en")
    lang_group = (0 if lang == "zh" else 1) if style == "gbt7714-2015" else 0
    fa = first_author_surname(entry)
    if fa in CN_SURNAME_PINYIN:
        fa_roman = sorted(CN_SURNAME_PINYIN[fa])[0] + "_" + fa
    else:
        fa_roman = fa
    return (lang_group, fa_roman, entry.get("year") or "9999", (entry.get("title") or "").lower())


# ---------------------------------------------------------------------------
# Keyword Tokenization & Sentence Splitting
# ---------------------------------------------------------------------------
def tokenize_keywords(text: str) -> set[str]:
    """Tokenize English terms and overlapping CJK bigrams for cross-clause matching."""
    t = text or ""
    en = {
        w.lower()
        for w in re.findall(r"[A-Za-z][A-Za-z0-9\-]{2,}", t)
        if w.lower() not in STOPWORDS_EN
    }
    zh_tokens: set[str] = set()
    for run in re.findall(r"[\u4e00-\u9fff]{2,}", t):
        if len(run) <= 3 and run not in CJK_STOP_BIGRAMS:
            zh_tokens.add(run)
        for i in range(len(run) - 1):
            bg = run[i : i + 2]
            if bg not in CJK_STOP_BIGRAMS:
                zh_tokens.add(bg)
    return en | zh_tokens


def split_sentences_preserve(line: str) -> list[str]:
    """Split a paragraph line into sentences, handling both CJK no-space boundaries and English abbreviations."""
    s = line.strip()
    if not s:
        return []
    # First split after Chinese sentence terminators even without whitespace
    zh_chunks = re.split(r"(?<=[。！？])\s*(?=[^\s\]\)）】”\"'])", s)
    out: list[str] = []
    for chunk in zh_chunks:
        chunk = chunk.strip()
        if not chunk:
            continue
        # Split English sentences at whitespace after .!? unless ending with known abbreviation
        parts = re.split(r"(?<=[.!?])\s+(?=[A-Z\u4e00-\u9fff(\[\"“])", chunk)
        buf = ""
        for p in parts:
            if not buf:
                buf = p
            elif _EN_ABBREV_RE.search(buf):
                buf = f"{buf} {p}"
            else:
                out.append(buf.strip())
                buf = p
        if buf.strip():
            out.append(buf.strip())
    return out


# ---------------------------------------------------------------------------
# Manuscript Splitting & Old Bibliography Matching
# ---------------------------------------------------------------------------
def split_manuscript_and_old_refs(text: str, is_latex: bool) -> tuple[str, str, str, str]:
    """Return (before_refs, ref_heading_or_env, old_refs_body, after_refs_tail).

    In Markdown, stops `old_refs_body` at the next heading of level <= the reference heading
    so post-bibliography appendices (`## Appendix A`) are preserved in `after_refs_tail`.
    """
    if is_latex:
        cleaned = re.sub(r"(?m)^\s*\\bibliography(?:style)?\{[^}]*\}\s*\r?\n?", "", text)
        m_bib = re.search(
            r"(\\begin\{thebibliography\}\{[^}]*\})([\s\S]*?)(\\end\{thebibliography\})",
            cleaned,
        )
        if m_bib:
            before = cleaned[: m_bib.start()].rstrip() + "\n"
            after = cleaned[m_bib.end() :].lstrip()
            return before, m_bib.group(1), m_bib.group(2), after
        m_end = re.search(r"\\end\{document\}", cleaned)
        if m_end:
            before = cleaned[: m_end.start()].rstrip() + "\n"
            after = cleaned[m_end.start() :]
            return before, "", "", after
        return cleaned, "", "", ""

    lines = text.splitlines()
    in_fence = False
    ref_idx: int | None = None
    ref_level = 2
    for idx, line in enumerate(lines):
        st = line.strip()
        if st.startswith(("```", "~~~")):
            in_fence = not in_fence
            continue
        if in_fence:
            continue
        m_ref = REF_HEADING_MD_RE.match(line)
        if m_ref:
            ref_idx = idx
            ref_level = len(m_ref.group(1))
            break

    if ref_idx is None:
        return text, "", "", ""

    tail_idx: int | None = None
    in_fence = False
    for idx in range(ref_idx + 1, len(lines)):
        st = lines[idx].strip()
        if st.startswith(("```", "~~~")):
            in_fence = not in_fence
            continue
        if in_fence:
            continue
        m_h = re.match(r"^\s*(#{1,6})\s+\S", lines[idx])
        if m_h and len(m_h.group(1)) <= ref_level:
            tail_idx = idx
            break

    before = "\n".join(lines[:ref_idx]).rstrip() + "\n"
    heading = lines[ref_idx].strip()
    if tail_idx is not None:
        old_body = "\n".join(lines[ref_idx + 1 : tail_idx])
        after = "\n".join(lines[tail_idx:])
    else:
        old_body = "\n".join(lines[ref_idx + 1 :])
        after = ""
    return before, heading, old_body, after


def build_old_ref_map_from_draft(
    old_refs_body: str,
    entries: list[dict[str, Any]],
    normalize_doi_fn: Any = None,
    title_similarity_fn: Any = None,
) -> dict[str, str]:
    """Match numbered/keyed old bibliography lines in a draft to canonical ref_ids."""
    mapping: dict[str, str] = {}
    if not old_refs_body.strip():
        return mapping

    norm_doi = normalize_doi_fn or normalize_doi
    for line in old_refs_body.splitlines():
        s = line.strip()
        if not s:
            continue
        m_num = re.match(r"^(?:\[(\d+)\]|(\d+)\.|\[\^(\d+)\]:)\s+(.+)$", s)
        m_bib = re.match(r"^\\bibitem(?:\[[^\]]*\])?\{([^}]+)\}\s*(.*)$", s)
        if not m_num and not m_bib:
            continue
        if m_num:
            old_token = m_num.group(1) or m_num.group(2) or m_num.group(3)
            rest = m_num.group(4)
        else:
            old_token = m_bib.group(1)
            rest = m_bib.group(2)

        m_doi = DOI_EXTRACT_RE.search(rest)
        if m_doi:
            doi_val = norm_doi(m_doi.group(1))
            for e in entries:
                if e.get("doi") and e["doi"].lower() == doi_val.lower():
                    mapping[old_token] = e["ref_id"]
                    break
            if old_token in mapping:
                continue

        rest_low = rest.lower()
        rest_toks = tokenize_keywords(rest)
        best_id, best_score = "", 0.0
        for e in entries:
            t_main = str(e.get("title") or "")
            score = 0.0
            if t_main and len(t_main) >= 6 and t_main.lower() in rest_low:
                score = 0.96
            elif title_similarity_fn and t_main:
                score = max(score, title_similarity_fn(rest, t_main))
            t_toks = tokenize_keywords(t_main)
            if t_toks:
                ov = len(rest_toks & t_toks) / max(1, len(t_toks))
                score = max(score, ov * 0.92)
            for alt in e.get("alternate_titles") or []:
                if alt and len(alt) >= 4 and alt.lower() in rest_low:
                    score = max(score, 0.95)
                elif title_similarity_fn and alt:
                    score = max(score, title_similarity_fn(rest, alt))
            if score > best_score:
                best_score = score
                best_id = e["ref_id"]

        if best_score >= 0.45 and best_id:
            mapping[old_token] = best_id
    return mapping


# ---------------------------------------------------------------------------
# Unified Citation Span Scanner & Token Resolver
# ---------------------------------------------------------------------------
def expand_numeric_spec(spec: str) -> list[str]:
    """Expand numeric citation specs like '1, 3-5' safely (never dropping middle entries)."""
    out: list[str] = []
    for chunk in re.split(r"[,，;；]\s*", spec.strip()):
        chunk = chunk.strip()
        if not chunk:
            continue
        m_rng = re.fullmatch(r"(\d+)\s*[-–—~～]\s*(\d+)", chunk)
        if m_rng:
            a, b = int(m_rng.group(1)), int(m_rng.group(2))
            if a <= b and a < 1000 and (b - a) <= 200:
                out.extend(str(k) for k in range(a, b + 1))
            else:
                # Over-limit or year-like range: keep verbatim rather than silently dropping middle items
                out.append(chunk)
        else:
            out.append(chunk)
    return out


def compute_multiline_mask_flags(lines: list[str], is_latex: bool = False) -> list[bool]:
    """Track fenced code blocks and multiline display math blocks (`$$...$$`, `\\[...\\]`)."""
    flags: list[bool] = []
    in_fence = False
    in_display_math = False
    for ln in lines:
        st = ln.strip()
        if not is_latex and st.startswith(("```", "~~~")):
            in_fence = not in_fence
            flags.append(True)
            continue
        if in_fence:
            flags.append(True)
            continue
        if st.startswith("$$") and st.endswith("$$") and len(st) > 2:
            flags.append(True)
            continue
        if st == "$$" or (ln.count("$$") % 2 == 1):
            in_display_math = not in_display_math
            flags.append(True)
            continue
        if is_latex:
            if re.search(r"\\\[|\\begin\{(?:equation|align|gather|multline)\*?\}", st):
                in_display_math = True
                flags.append(True)
                continue
            if re.search(r"\\\]|\\end\{(?:equation|align|gather|multline)\*?\}", st):
                flags.append(True)
                in_display_math = False
                continue
        flags.append(in_display_math)
    return flags


def _mask_non_citation_regions(line: str, is_latex: bool) -> list[tuple[int, int]]:
    masked: list[tuple[int, int]] = []
    if is_latex:
        m_com = re.search(r"(?<!\\)%", line)
        if m_com:
            masked.append((m_com.start(), len(line)))
    else:
        for m in re.finditer(r"`[^`]+`", line):
            masked.append((m.start(), m.end()))
    for m in re.finditer(r"\$\$[^$]+\$\$|\$[^$]+\$", line):
        masked.append((m.start(), m.end()))
    return masked


def _overlaps(start: int, end: int, ranges: list[tuple[int, int]]) -> bool:
    return any(not (end <= rs or start >= re_) for rs, re_ in ranges)


def _is_bare_key_list(inner: str, known_keys: set[str]) -> bool:
    if not known_keys:
        return False
    parts = [p.strip().lstrip("@") for p in re.split(r"[,，;；]\s*", inner.strip()) if p.strip()]
    if not parts:
        return False
    return all((p in known_keys) and not p.isdigit() for p in parts)


def _looks_like_explicit_or_numeric_cite(inner: str, known_keys: set[str] | None = None) -> bool:
    s = inner.strip()
    if not s:
        return False
    if s.startswith("@") or s.lower().startswith("cite:") or re.fullmatch(r"(?:REF-\d{3}(?:\s*[,;]\s*REF-\d{3})*)", s):
        return True
    if known_keys and _is_bare_key_list(s, known_keys):
        return True
    if re.fullmatch(r"\d+(?:\s*[-–—~～]\s*\d+)?(?:\s*[,，;；]\s*\d+(?:\s*[-–—~～]\s*\d+)?)*", s):
        return "0" not in re.findall(r"\b0\b", s)
    return False


def is_citation_bracket_candidate(
    inner: str,
    prefix_context: str,
    suffix_context: str,
    known_keys: set[str] | None = None,
) -> bool:
    s = inner.strip()
    if not s:
        return False
    if suffix_context.startswith("("):
        return False
    if suffix_context.startswith("["):
        # Allow adjacent citations like `Evidence [1][2]` or `[p1][p2]`, reject Markdown `[link text][ref]`
        m_next = re.match(r"^\[([^\]]+)\]", suffix_context)
        if not (
            m_next
            and _looks_like_explicit_or_numeric_cite(s, known_keys=known_keys)
            and _looks_like_explicit_or_numeric_cite(m_next.group(1), known_keys=known_keys)
        ):
            return False
    if re.search(r"(?:\\[A-Za-z]+|\\\\)\s*$", prefix_context):
        return False
    if s.upper() in GBT_TYPE_CODES:
        return False
    for pfx in NON_CITATION_BRACKET_PREFIXES:
        if s.upper().startswith(pfx.upper()):
            return False
    if s.startswith("@") or s.lower().startswith("cite:") or re.fullmatch(r"(?:REF-\d{3}(?:\s*[,;]\s*REF-\d{3})*)", s):
        return True
    if known_keys and _is_bare_key_list(s, known_keys):
        return True
    if re.fullmatch(r"\d+(?:\s*[-–—~～]\s*\d+)?(?:\s*[,，;；]\s*\d+(?:\s*[-–—~～]\s*\d+)?)*", s):
        # Guard against math intervals like `x in [1, 2]` while allowing `as shown in [5]`
        if re.search(r"(?:∈|∉|⊂|⊆|=|≈|≤|≥|<|>|\+|-|\*|/)\s*$", prefix_context):
            return False
        if re.search(r"(?:^|[\s(,;])[A-Za-z]\s+in\s+$", prefix_context) and re.fullmatch(r"\d+\s*,\s*\d+", s):
            return False
        # Guard against glued ASCII array/index identifiers like `a[1]`, `values[1]`, `arr_1[1]`
        if re.search(r"[A-Za-z0-9_]$", prefix_context):
            return False
        if "0" in re.findall(r"\b0\b", s):
            return False
        return True
    return False


def parse_bracket_tokens(inner: str, known_keys: set[str] | None = None) -> list[str]:
    s = inner.strip()
    if s.lower().startswith("cite:"):
        s = s[5:].strip()
    if "@" in s or "REF-" in s or (known_keys and _is_bare_key_list(s, known_keys)) or re.search(r"[A-Za-z]", s):
        return [t.strip().lstrip("@") for t in re.split(r"[,，;；]\s*", s) if t.strip()]
    return expand_numeric_spec(s)


def _extract_ay_tokens(inner: str) -> list[str] | None:
    if PROSE_PAREN_LEAD_RE.match(inner.strip()):
        return None
    segments = [seg.strip() for seg in re.split(r"[;；]", inner) if seg.strip()]
    if not segments:
        return None
    for seg in segments:
        if not AY_SEGMENT_RE.match(seg):
            return None
    return segments


def scan_line_citations(
    line: str,
    is_latex: bool = False,
    known_keys: set[str] | None = None,
) -> list[dict[str, Any]]:
    """Scan all citation spans in a single line in exact left-to-right order."""
    masked = _mask_non_citation_regions(line, is_latex=is_latex)
    spans: list[dict[str, Any]] = []
    occupied = list(masked)

    # 1. LaTeX \cite[*][...]{...}
    for m in LATEX_CITE_CMD_RE.finditer(line):
        if _overlaps(m.start(), m.end(), occupied):
            continue
        cmd = m.group(1) + (m.group(2) or "")
        opt_args, inner = m.group(3) or "", m.group(4)
        tokens = [t.strip() for t in inner.split(",") if t.strip()]
        spans.append(
            {
                "start": m.start(),
                "end": m.end(),
                "raw": m.group(0),
                "kind": "latex",
                "cmd": cmd,
                "opt_args": opt_args,
                "tokens": tokens,
            }
        )
        occupied.append((m.start(), m.end()))

    # 2. Markdown bracket / superscript / footnote spans
    for m in MD_CITE_WRAPPER_RE.finditer(line):
        if _overlaps(m.start(), m.end(), occupied):
            continue
        full_raw = m.group(1)
        if m.group(2):
            orig_wrapper, inner = "superscript_caret", m.group(2)
        elif m.group(3):
            orig_wrapper, inner = "superscript_sup", m.group(3)
        elif m.group(4):
            orig_wrapper, inner = "footnote", m.group(4)
        else:
            orig_wrapper, inner = "bracket", m.group(5) or ""

        prefix_ctx = line[: m.start()]
        suffix_ctx = line[m.end() :]
        if orig_wrapper == "bracket" and not is_citation_bracket_candidate(
            inner, prefix_ctx, suffix_ctx, known_keys=known_keys
        ):
            continue

        tokens = [inner.strip()] if orig_wrapper == "footnote" else parse_bracket_tokens(inner, known_keys=known_keys)
        spans.append(
            {
                "start": m.start(),
                "end": m.end(),
                "raw": full_raw,
                "kind": orig_wrapper,
                "tokens": tokens,
            }
        )
        occupied.append((m.start(), m.end()))

    # 3. Inline Author-Year parentheses (Smith & Doe, 2020; 牛晨旭, 2022)
    for m in AUTHOR_YEAR_PAREN_RE.finditer(line):
        if _overlaps(m.start(), m.end(), occupied):
            continue
        ay_tokens = _extract_ay_tokens(m.group(1))
        if not ay_tokens:
            continue
        spans.append(
            {
                "start": m.start(),
                "end": m.end(),
                "raw": m.group(0),
                "kind": "author_year",
                "tokens": ay_tokens,
            }
        )
        occupied.append((m.start(), m.end()))

    spans.sort(key=lambda x: x["start"])
    return spans


def resolve_citation_token(
    tok: str,
    entry_by_id: dict[str, dict[str, Any]],
    alias_map: dict[str, str],
    draft_old_map: dict[str, str],
    explicit_old_map: dict[str, str] | None = None,
    ambiguous_numeric_keys: set[str] | None = None,
    year_suffix_map: dict[str, str] | None = None,
) -> str | None:
    """Canonical token resolution shared across pre_scan, sync, and audit."""
    t = tok.strip().lstrip("@")
    if not t:
        return None
    if explicit_old_map and t in explicit_old_map and explicit_old_map[t] in entry_by_id:
        return explicit_old_map[t]
    if t in entry_by_id:
        return t
    if not t.isdigit() and t in alias_map and alias_map[t] in entry_by_id:
        return alias_map[t]
    if t in draft_old_map and draft_old_map[t] in entry_by_id:
        return draft_old_map[t]
    if t.isdigit():
        if ambiguous_numeric_keys and t in ambiguous_numeric_keys:
            return None
        if t in alias_map and alias_map[t] in entry_by_id:
            return alias_map[t]
        return None

    m_ay = AY_SEGMENT_RE.match(t)
    if m_ay:
        lead_raw, yr_full = m_ay.group(1).strip(), m_ay.group(2).strip()
        yr_digits = yr_full[:4]
        yr_suffix = yr_full[4:].lower() if len(yr_full) > 4 else ""
        lead_clean = re.split(r"\s+(?:et\s+al\.?|and)\b|\s*&\s*|\s*等\b|[,，]", lead_raw, maxsplit=1)[0].strip().lower()
        candidates: list[dict[str, Any]] = []
        for e in entry_by_id.values():
            if str(e.get("year") or "") != yr_digits:
                continue
            auths = e.get("authors") or []
            if not auths:
                continue
            a0 = auths[0]
            fam = unicodedata.normalize("NFKC", str(a0.get("full") if a0.get("is_cjk") else a0.get("family") or "")).lower().strip()
            if fam and (lead_clean == fam or fam.startswith(lead_clean) or lead_clean.endswith(fam)):
                candidates.append(e)
        if not candidates:
            return None
        if len(candidates) == 1 and not yr_suffix:
            return candidates[0]["ref_id"]

        # Sort deterministically using author_sort_key so suffix order matches bibliography generation
        candidates.sort(key=lambda e: author_sort_key(e))
        if yr_suffix:
            if year_suffix_map:
                for e in candidates:
                    if year_suffix_map.get(e["ref_id"], "").lower() == yr_suffix:
                        return e["ref_id"]
            idx = alpha_suffix_to_index(yr_suffix)
            if 0 <= idx < len(candidates):
                return candidates[idx]["ref_id"]
            return None

        # Narrow by second author when specified ("Smith & Doe, 2020")
        co_matches: list[dict[str, Any]] = []
        for e in candidates:
            auths = e.get("authors") or []
            if len(auths) >= 2:
                a1 = unicodedata.normalize("NFKC", str(auths[1].get("full") if auths[1].get("is_cjk") else auths[1].get("family") or "")).lower().strip()
                if a1 and a1 in lead_raw.lower():
                    co_matches.append(e)
        if len(co_matches) == 1:
            return co_matches[0]["ref_id"]

        # Narrow single-author vs multi-author ("Smith, 2020" vs "Smith & Doe, 2020")
        if "&" not in lead_raw and "and" not in lead_raw.lower() and "et al" not in lead_raw.lower():
            singles = [e for e in candidates if len([a for a in (e.get("authors") or []) if not a.get("is_etal")]) == 1]
            if len(singles) == 1:
                return singles[0]["ref_id"]
        # Ambiguous unsuffixed author-year with >1 indistinguishable works: fail closed instead of silent guess
        return None
    return None
