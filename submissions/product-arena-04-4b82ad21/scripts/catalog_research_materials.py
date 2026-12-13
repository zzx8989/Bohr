#!/usr/bin/env python3
"""Catalog research materials into isolated Own-Work Facts (OWN-xxx) and Literature Corpus (LIT-xxx).

Zero hard third-party dependencies (Python 3.9+ stdlib). Adaptively uses `fitz` (PyMuPDF) or
`pypdf` when available to extract metadata, abstracts, conditions, and explicit limitations from
reference PDFs, and gracefully records unreadable/encrypted PDFs in `material_gaps` without crashing.
"""

from __future__ import annotations

import sys

sys.dont_write_bytecode = True

import argparse
import csv
import importlib.util
import json
import re
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

SKIP_DIRS = {".git", "__pycache__", ".venv", "venv", "node_modules", ".antigravity"}
SKIP_FILENAMES = {
    "task.md",
    "skill.md",
    "submission.md",
    "readme.md",
    "github_url.txt",
    "material_catalog.json",
    "intro_audit.json",
    "intro_audit.md",
    "result.json",
    "argument_blueprint.json",
    "argument_blueprint_example.json",
    "challenge.json",
    "config.json",
    "resources.yaml",
    "changelog.md",
    "license",
    "license.md",
    "license.txt",
}
NON_BUSINESS_META_RE = re.compile(
    r"(^|[_\-/])(rubric|instructions|instruction|prompt|guidelines|grading|scoring|output_contract|schema|harbor_contract)([_\-./]|$)",
    re.IGNORECASE,
)

LIT_NAME_PATTERNS = re.compile(
    r"(^|[_\-/])(lit|literature|ref|refs|reference|references|paper|papers|corpus|bib|cards|related_work_notes)([_\-./]|$)",
    re.IGNORECASE,
)
OWN_NAME_PATTERNS = re.compile(
    r"(^|[_\-/])(own|our|method|exp|experiment|experiments|results|metrics|abstract|antigravity|study|bench|rig|config|spec|table|summary)([_\-./]|$)",
    re.IGNORECASE,
)
SAMPLE_OUTPUT_PATTERNS = re.compile(
    r"(sample_intro|intro_and_related_work|manuscript_output|final_draft)",
    re.IGNORECASE,
)

PENDING_HEADING_RE = re.compile(
    r"(next\s*steps?|future\s*work|todo|tbd|pending|planned|待办|下一步|后续计划|尚未完成|拟开展|未完成)",
    re.IGNORECASE,
)
PENDING_INLINE_RE = re.compile(
    r"(\bTODO\b|\bTBD\b|待办|尚未开展|尚未完成|拟开展|待测试|待验证|planned\s+but\s+not\s+yet|not\s+yet\s+tested|pending\s+experiment)",
    re.IGNORECASE,
)
LIT_SECTION_HEADING_RE = re.compile(
    r"(文献调研|相关文献|参考文献|literature\s+survey|prior\s+work\s+notes|reference\s+notes)",
    re.IGNORECASE,
)

FIG_TABLE_RE = re.compile(
    r"\b(Fig(?:ure)?\.?\s*\d+[A-Za-z]?|Table\s*[IVX\d]+|图\s*\d+[A-Za-z]?|表\s*\d+)\b",
    re.IGNORECASE,
)
METRIC_VALUE_RE = re.compile(
    r"(?:±\s*)?\d+(?:\.\d+)?\s*(?:%|kV|MV/m|V|mV|A|mA|μA|uA|Ω|N|mN|kPa|MPa|GPa|Pa|mm|μm|um|nm|cm|ms|ns|ps|s|min|h|Hz|kHz|MHz|GHz|dB|fps|mW|W|°C|K|eV|keV|MeV|mol|mmol|μL|mL|mg|g|kg|GB|MB|TB|x|×)(?![A-Za-z])"
)
DOI_RE = re.compile(r"\b(10\.\d{4,9}/[-._;()/:A-Za-z0-9]+)\b")
YEAR_RE = re.compile(r"\b(19[89]\d|20[0-2]\d)\b")

LIMITATION_SENTENCE_RE = re.compile(
    r"(\bhowever\b|\blimitation|\blimited\s+by\b|\blimited\s+to\b|\bsuffer(?:s|ed)?\s+from\b|"
    r"\bchallenge|\bdifficult|\bresidual\b|\bslow\s+detachment|\brough\s+surface|\bhigh\s+voltage|"
    r"\bhumidity|\bbreakdown|\bcannot\b|\bfail(?:s|ed)?\s+to\b|\bunexplored\b|\blacks?\b|\btrade-off|"
    r"局限|受限|不足|难以|残余|拖尾|衰减|击穿|漏电|尚未解决|未覆盖|缺口|瓶颈)",
    re.IGNORECASE,
)

VENUE_PATTERNS = [
    re.compile(r"(IEEE\s+TRANSACTIONS\s+ON\s+[A-Z\s,&\-]+)", re.IGNORECASE),
    re.compile(r"(International\s+Journal\s+of\s+[A-Za-z\s,&\-]+)"),
    re.compile(r"(Science\s+Robotics|Nature\s+[A-Za-z]+|Soft\s+Robotics|Advanced\s+Materials|Smart\s+Materials\s+and\s+Structures)"),
    re.compile(r"(Proceedings\s+of\s+the\s+[A-Za-z0-9\s,\-]+|ICRA|IROS|NeurIPS|ICML|ICLR|CVPR|ACL|AAAI)"),
]

PROMO_COVER_RE = re.compile(
    r"(OPEN\s+ACCESS\s+BOOKS|INTERNATIONAL\s+AUTHORS\s+AND\s+EDITORS|Terms\s+of\s+service\s+Science\s+Robotics)",
    re.IGNORECASE,
)


def normalize_text(text: str) -> str:
    text = text.replace("\xa0", " ").replace("\ufb01", "fi").replace("\ufb02", "fl").replace("\ufb00", "ff")
    text = text.replace("\u2013", "-").replace("\u2014", "-").replace("\u2212", "-")
    return text


def clean_whitespace(text: str) -> str:
    return re.sub(r"\s+", " ", normalize_text(text)).strip()


def normalize_title_key(title: str) -> str:
    return re.sub(r"[^a-z0-9\u4e00-\u9fff]+", "", title.lower())


def make_cite_key(authors: str, year: str, fallback_stem: str) -> str:
    m_stem = re.match(r"^([A-Za-z]+\d{4}[a-z]?)", fallback_stem)
    if m_stem:
        return m_stem.group(1)
    first_author = "ref"
    if authors:
        first_chunk = re.split(r"\s+and\s+|;|,|&", authors)[0].strip()
        tokens = [t for t in re.split(r"\s+", first_chunk) if re.match(r"^[A-Za-z\u4e00-\u9fff\-]+$", t)]
        if tokens:
            # In BibTeX "Last, First" -> first chunk before comma is Last; otherwise last token is Last
            if "," in authors.split(" and ")[0]:
                first_author = tokens[0].lower()
            else:
                first_author = tokens[-1].lower()
    yr = year if year and year.isdigit() else "nd"
    return re.sub(r"[^a-z0-9\u4e00-\u9fff]+", "", f"{first_author}{yr}") or fallback_stem.lower()


def infer_route_hint(text: str) -> str:
    low = text.lower()
    if re.search(r"(\breview\b|\bsurvey\b|\boverview\b|\bmeta-analysis\b|综述)", low):
        return "comprehensive_review_and_mechanism_taxonomy"
    if re.search(r"(\bdiffusion\b|\bgenerative\b|\btransformer\b|\battention\b|\bllm\b|\bfoundation model\b|\bpretrain|\bgnn\b|\bgraph neural\b)", low):
        return "neural_and_foundation_modeling"
    if re.search(r"(\bretrieval\b|\brag\b|\bknowledge graph\b|\bsymbolic\b|\bontology\b|\breasoning\b)", low):
        return "knowledge_and_retrieval_augmented_paradigm"
    if re.search(r"(\bdft\b|\bab initio\b|\bmolecular dynamics\b|\bmonte carlo\b|\bfinite element\b|\bfem\b|\banalytical\b|\bfirst-principles\b|\bpde\b)", low):
        return "physics_simulation_and_analytical_modeling"
    if re.search(r"(\bclinical\b|\bcohort\b|\brandomized\b|\bin vivo\b|\bin vitro\b|\bassay\b|\bbiomarker\b|\bsequencing\b|\bcrispr\b)", low):
        return "experimental_biomedical_or_clinical_route"
    if re.search(r"(\bsynthesis\b|\bcatalyst\b|\belectrolyte\b|\balloy\b|\bpolymer\b|\bnanoparticle\b|\bperovskite\b|\bbattery\b)", low):
        return "materials_synthesis_and_characterization_route"
    if re.search(r"(\breinforcement learning\b|\bmpc\b|\bpid\b|\bmotion planning\b|\bslam\b|\bkinematics\b|\bcontrol\b)", low):
        return "control_planning_and_autonomy_route"
    if re.search(r"(\bdielectric[- ]elastomer\b|\belastomer\b|\bsilicone\b|\becoflex\b|\bsoft robot|\bsoft actuator|软体)", low):
        return "soft_elastomer_and_compliant_actuation"
    if re.search(r"(\bgecko\b|\bfibrillar\b|\bmicro-pillar\b|\bbiomimetic\b|\bactive detachment\b|\bbipolar pulse\b|仿生|去极化脉冲)", low):
        return "bio_inspired_microstructure_or_active_detachment"
    if re.search(r"(\belectrostatic chuck\b|\bceramic chuck\b|\bwafer chuck\b|\balumina\b|\baln\b|陶瓷夹盘|静电吸盘)", low):
        return "rigid_dielectric_or_ceramic_chuck"
    if re.search(r"(\binterdigital\b|\belectroadhes|\bpolyimide\b|\bfpc\b|\bcomb electrode\b|叉指电极|静电吸附)", low):
        return "flexible_film_interdigital_electrode"
    return "general_prior_route"


def parse_jats_xml_file(path: Path, rel_source: str) -> tuple[list[dict[str, Any]], dict[str, Any] | None]:
    """Parse JATS XML (`.xml` or `.xml.txt`) research article into a literature record."""
    try:
        raw = path.read_text(encoding="utf-8-sig", errors="replace")
        root = ET.fromstring(raw)
    except Exception as exc:
        return (
            [],
            {
                "gap_id": "",
                "category": "corrupted_input_file",
                "severity": "medium",
                "source_file": rel_source,
                "detail": f"Malformed XML in literature file '{rel_source}': {type(exc).__name__}: {exc}",
            },
        )

    def _txt(elem: ET.Element | None) -> str:
        return clean_whitespace("".join(elem.itertext())) if elem is not None else ""

    title = _txt(root.find(".//article-title")) or path.stem
    authors_list: list[str] = []
    for contrib in root.findall(".//contrib[@contrib-type='author']"):
        sn = _txt(contrib.find(".//surname"))
        gn = _txt(contrib.find(".//given-names"))
        if sn:
            authors_list.append(f"{sn}, {gn}".strip(", "))
    authors = " and ".join(authors_list)
    year = _txt(root.find(".//pub-date/year")) or ""
    venue = _txt(root.find(".//journal-title")) or _txt(root.find(".//publisher-name")) or ""
    doi = ""
    for aid in root.findall(".//article-id"):
        if aid.attrib.get("pub-id-type") == "doi":
            doi = _txt(aid)
            break
    abstract = _txt(root.find(".//abstract"))
    body_paras = [_txt(p) for p in root.findall(".//body//p") if _txt(p)]
    combined = " ".join([abstract] + body_paras[:8] + body_paras[-8:])
    lims: list[str] = []
    for sent in re.split(r"(?<=[.!?。；;])\s+", combined):
        s = sent.strip()
        if 30 <= len(s) <= 320 and LIMITATION_SENTENCE_RE.search(s) and s not in lims:
            lims.append(s)
            if len(lims) >= 5:
                break
    conds = list(dict.fromkeys(m.group(0) for m in METRIC_VALUE_RE.finditer(combined)))[:12]
    cite_key = make_cite_key(authors, year, path.stem)
    return (
        [
            {
                "cite_key": cite_key,
                "entry_type": "jats_xml_article",
                "title": title,
                "authors": authors,
                "year": year,
                "venue": venue,
                "doi": doi,
                "route_hint": infer_route_hint(f"{title} {abstract}"),
                "problem_and_method": (abstract or " ".join(body_paras[:2]) or title)[:650],
                "conditions_and_metrics": conds,
                "explicit_limitations": lims,
                "readable": True,
                "source_file": rel_source,
                "locator": f"JATS:{path.name}",
            }
        ],
        None,
    )


# ---------------------------------------------------------------------------
# BibTeX & RIS Parsers (Pure Stdlib)
# ---------------------------------------------------------------------------

def parse_bibtex_file(path: Path, rel_source: str) -> list[dict[str, Any]]:
    raw = path.read_text(encoding="utf-8-sig", errors="replace")
    entries: list[dict[str, Any]] = []
    idx = 0
    n = len(raw)
    while idx < n:
        at_pos = raw.find("@", idx)
        if at_pos == -1:
            break
        m_head = re.match(r"@([A-Za-z]+)\s*\{\s*([^,\s]+)\s*,", raw[at_pos:])
        if not m_head:
            idx = at_pos + 1
            continue
        entry_type = m_head.group(1).lower()
        if entry_type in {"comment", "preamble", "string"}:
            idx = at_pos + m_head.end()
            continue
        cite_key = m_head.group(2).strip()
        body_start = at_pos + m_head.end()
        depth = 1
        pos = body_start
        while pos < n and depth > 0:
            ch = raw[pos]
            if ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
            pos += 1
        body = raw[body_start : max(body_start, pos - 1)]
        line_no = raw[:at_pos].count("\n") + 1
        fields = _parse_bibtex_fields(body)

        title = clean_whitespace(fields.get("title", "").strip("{}"))
        authors = clean_whitespace(fields.get("author", ""))
        year = clean_whitespace(fields.get("year", ""))
        if not year:
            ym = YEAR_RE.search(fields.get("date", ""))
            year = ym.group(1) if ym else ""
        venue = clean_whitespace(
            fields.get("journal")
            or fields.get("booktitle")
            or fields.get("publisher")
            or fields.get("school")
            or ""
        )
        doi = clean_whitespace(fields.get("doi", ""))
        abstract = clean_whitespace(fields.get("abstract", ""))
        note = clean_whitespace(fields.get("note") or fields.get("annote") or "")
        limitations_field = clean_whitespace(fields.get("limitations") or fields.get("limitation") or "")
        route_field = clean_whitespace(fields.get("route") or fields.get("keywords") or "")

        combined_notes = " ".join(x for x in [abstract, note, limitations_field] if x)
        explicit_lims = []
        if limitations_field:
            explicit_lims.append(limitations_field)
        for sent in re.split(r"(?<=[.!?。；;])\s+", combined_notes):
            s = sent.strip()
            if s and LIMITATION_SENTENCE_RE.search(s) and s not in explicit_lims:
                explicit_lims.append(s)

        cond_metrics = [m.group(0) for m in METRIC_VALUE_RE.finditer(combined_notes)]
        entries.append(
            {
                "cite_key": cite_key,
                "entry_type": entry_type,
                "title": title,
                "authors": authors,
                "year": year,
                "venue": venue,
                "doi": doi,
                "route_hint": route_field or infer_route_hint(f"{title} {combined_notes}"),
                "problem_and_method": abstract or note or title,
                "conditions_and_metrics": list(dict.fromkeys(cond_metrics))[:10],
                "explicit_limitations": explicit_lims[:5],
                "readable": True,
                "source_file": rel_source,
                "locator": f"L{line_no}:@{entry_type}{{{cite_key}}}",
            }
        )
        idx = pos
    return entries


def _parse_bibtex_fields(body: str) -> dict[str, str]:
    fields: dict[str, str] = {}
    i = 0
    n = len(body)
    while i < n:
        while i < n and body[i] in " \t\r\n,":
            i += 1
        if i >= n:
            break
        m_key = re.match(r"([A-Za-z0-9_\-]+)\s*=\s*", body[i:])
        if not m_key:
            next_nl = body.find("\n", i)
            i = n if next_nl == -1 else next_nl + 1
            continue
        key = m_key.group(1).lower()
        i += m_key.end()
        if i >= n:
            break
        if body[i] == "{":
            depth = 1
            i += 1
            start = i
            while i < n and depth > 0:
                if body[i] == "{":
                    depth += 1
                elif body[i] == "}":
                    depth -= 1
                i += 1
            val = body[start : max(start, i - 1)]
        elif body[i] == '"':
            i += 1
            start = i
            while i < n:
                if body[i] == '"' and body[i - 1] != "\\":
                    break
                i += 1
            val = body[start:i]
            i += 1
        else:
            start = i
            while i < n and body[i] not in ",\r\n":
                i += 1
            val = body[start:i]
        fields[key] = val.strip()
    return fields


def parse_ris_file(path: Path, rel_source: str) -> list[dict[str, Any]]:
    lines = path.read_text(encoding="utf-8-sig", errors="replace").splitlines()
    entries: list[dict[str, Any]] = []
    cur: dict[str, list[str]] = {}
    start_line = 1
    for lineno, line in enumerate(lines, start=1):
        m = re.match(r"^([A-Z0-9]{2})\s*-\s*(.*)$", line.strip())
        if not m:
            continue
        tag, val = m.group(1), m.group(2).strip()
        if tag == "TY":
            cur = {"TY": [val]}
            start_line = lineno
        elif tag == "ER":
            if cur:
                title = " ".join(cur.get("TI", cur.get("T1", [])))
                authors = " and ".join(cur.get("AU", cur.get("A1", [])))
                year_raw = " ".join(cur.get("PY", cur.get("Y1", [])))
                ym = YEAR_RE.search(year_raw)
                year = ym.group(1) if ym else ""
                venue = " ".join(cur.get("JO", cur.get("T2", cur.get("JF", []))))
                doi = " ".join(cur.get("DO", []))
                abstract = " ".join(cur.get("AB", cur.get("N2", [])))
                notes = " ".join(cur.get("N1", []))
                combined = f"{abstract} {notes}".strip()
                lims = [
                    s.strip()
                    for s in re.split(r"(?<=[.!?。；;])\s+", combined)
                    if s.strip() and LIMITATION_SENTENCE_RE.search(s)
                ]
                cite_key = make_cite_key(authors, year, f"ris_{len(entries)+1}")
                entries.append(
                    {
                        "cite_key": cite_key,
                        "entry_type": "article",
                        "title": clean_whitespace(title),
                        "authors": clean_whitespace(authors),
                        "year": year,
                        "venue": clean_whitespace(venue),
                        "doi": clean_whitespace(doi),
                        "route_hint": infer_route_hint(f"{title} {combined}"),
                        "problem_and_method": clean_whitespace(abstract or notes or title),
                        "conditions_and_metrics": [m2.group(0) for m2 in METRIC_VALUE_RE.finditer(combined)][:10],
                        "explicit_limitations": lims[:5],
                        "readable": True,
                        "source_file": rel_source,
                        "locator": f"L{start_line}-L{lineno}",
                    }
                )
                cur = {}
        else:
            cur.setdefault(tag, []).append(val)
    return entries


# ---------------------------------------------------------------------------
# PDF Reference Parser (Adaptive fitz -> pypdf with Encryption Resilience)
# ---------------------------------------------------------------------------

def detect_pdf_backend() -> str | None:
    if importlib.util.find_spec("fitz") is not None:
        return "fitz"
    if importlib.util.find_spec("pypdf") is not None:
        return "pypdf"
    return None


def parse_pdf_reference(path: Path, rel_source: str, backend: str | None) -> tuple[dict[str, Any], dict[str, Any] | None]:
    stem = path.stem
    if backend is None:
        gap = {
            "gap_id": "",
            "category": "missing_pdf_backend",
            "severity": "medium",
            "source_file": rel_source,
            "detail": f"Reference PDF '{rel_source}' could not be parsed because neither fitz nor pypdf is installed.",
        }
        return (
            {
                "cite_key": make_cite_key("", "", stem),
                "entry_type": "pdf_unparsed",
                "title": stem,
                "authors": "",
                "year": (YEAR_RE.search(stem).group(1) if YEAR_RE.search(stem) else ""),
                "venue": "",
                "doi": "",
                "route_hint": "unparsed_pdf",
                "problem_and_method": "",
                "conditions_and_metrics": [],
                "explicit_limitations": [],
                "readable": False,
                "source_file": rel_source,
                "locator": "PDF (no backend)",
            },
            gap,
        )

    pages_text: list[str] = []
    pdf_meta: dict[str, str] = {}
    try:
        if backend == "fitz":
            import fitz  # type: ignore

            doc = fitz.open(str(path))
            if doc.is_encrypted and not doc.authenticate(""):
                raise RuntimeError("Encrypted PDF requires password or decryption support.")
            pdf_meta = {k: str(v or "") for k, v in (doc.metadata or {}).items()}
            for i in range(len(doc)):
                pages_text.append(normalize_text(doc[i].get_text("text") or ""))
            doc.close()
        else:
            import pypdf  # type: ignore

            reader = pypdf.PdfReader(str(path))
            if reader.is_encrypted:
                try:
                    dec = reader.decrypt("")
                    if dec == 0:
                        raise RuntimeError("Encrypted PDF (empty password rejected).")
                except Exception as exc:
                    raise RuntimeError(f"Encrypted PDF cannot be decoded ({type(exc).__name__}: {exc})") from exc
            raw_meta = reader.metadata or {}
            pdf_meta = {str(k).lstrip("/"): str(v or "") for k, v in raw_meta.items()}
            for page in reader.pages:
                pages_text.append(normalize_text(page.extract_text() or ""))
    except Exception as exc:
        yr_m = YEAR_RE.search(stem)
        gap = {
            "gap_id": "",
            "category": "unreadable_or_encrypted_pdf",
            "severity": "medium",
            "source_file": rel_source,
            "detail": f"Cannot extract text from '{rel_source}': {type(exc).__name__}: {exc}",
        }
        return (
            {
                "cite_key": make_cite_key("", yr_m.group(1) if yr_m else "", stem),
                "entry_type": "pdf_unreadable",
                "title": stem,
                "authors": "",
                "year": yr_m.group(1) if yr_m else "",
                "venue": "",
                "doi": "",
                "route_hint": "unreadable_or_encrypted_pdf",
                "problem_and_method": "",
                "conditions_and_metrics": [],
                "explicit_limitations": [],
                "readable": False,
                "error": f"{type(exc).__name__}: {exc}",
                "source_file": rel_source,
                "locator": "PDF (encrypted/unreadable)",
            },
            gap,
        )

    full_text = "\n".join(pages_text)
    if not clean_whitespace(full_text):
        gap = {
            "gap_id": "",
            "category": "scanned_pdf_without_text_layer",
            "severity": "medium",
            "source_file": rel_source,
            "detail": f"PDF '{rel_source}' has 0 extractable characters (likely scanned image PDF requiring OCR).",
        }
        return (
            {
                "cite_key": make_cite_key("", "", stem),
                "entry_type": "pdf_scanned",
                "title": stem,
                "authors": "",
                "year": (YEAR_RE.search(stem).group(1) if YEAR_RE.search(stem) else ""),
                "venue": "",
                "doi": "",
                "route_hint": "scanned_pdf_needs_ocr",
                "problem_and_method": "",
                "conditions_and_metrics": [],
                "explicit_limitations": [],
                "readable": False,
                "source_file": rel_source,
                "locator": f"PDF ({len(pages_text)} pages, no text layer)",
            },
            gap,
        )

    front_pages = pages_text[: min(3, len(pages_text))]
    front_joined = "\n".join(front_pages)

    # 1. Extract DOI
    doi_m = DOI_RE.search(front_joined) or DOI_RE.search(full_text)
    doi = doi_m.group(1).rstrip(".,;)") if doi_m else ""

    # 2. Check repository citation header if present (e.g. "Citation (Version of Record): Author (Year). Title. Venue...")
    vor_m = re.search(
        r"Citation\s*\(Version of Record\):\s*([^\n]+(?:\n[^\n]+){0,3})",
        front_pages[0],
        re.IGNORECASE,
    )
    vor_text = clean_whitespace(vor_m.group(1)) if vor_m else ""

    # 3. Choose primary content first page (skip promotional cover pages)
    main_page_idx = 0
    if len(pages_text) > 1 and (
        PROMO_COVER_RE.search(pages_text[0]) or "Citation (Version of Record):" in pages_text[0]
    ):
        main_page_idx = 1
    main_first_page = pages_text[main_page_idx]

    # 4. Extract Venue
    venue = ""
    subj = clean_whitespace(pdf_meta.get("Subject", "") or pdf_meta.get("subject", ""))
    if subj and not subj.lower().startswith("http"):
        if "sci. robot" in subj.lower():
            venue = "Science Robotics"
        else:
            venue = subj
    if not venue:
        for vp in VENUE_PATTERNS:
            vm = vp.search(front_joined)
            if vm:
                venue = clean_whitespace(vm.group(1))
                break

    # 5. Extract Year (prefer filename year if 4-digit, or journal header year, or copyright year)
    stem_yr_m = re.search(r"(19[89]\d|20[0-2]\d)", stem)
    header_yr_m = re.search(
        r"(?:VOL\.?\s*\d+.*?|Copyright\s*©\s*|Published\s+|Accepted\s+[^\n]{0,25})(19[89]\d|20[0-2]\d)",
        front_joined,
        re.IGNORECASE,
    )
    year = ""
    if header_yr_m:
        year = header_yr_m.group(1)
    elif stem_yr_m:
        year = stem_yr_m.group(1)
    else:
        any_yr = YEAR_RE.search(front_joined)
        year = any_yr.group(1) if any_yr else ""

    # 6. Extract Title & Authors
    meta_title = clean_whitespace(pdf_meta.get("Title", "") or pdf_meta.get("title", ""))
    title = ""
    if meta_title and len(meta_title) > 8 and not meta_title.lower().endswith(".pdf") and "untitled" not in meta_title.lower():
        title = meta_title

    authors = clean_whitespace(pdf_meta.get("Author", "") or pdf_meta.get("author", ""))
    if vor_text:
        m_vor_parts = re.match(r"^(.+?)\s*\((\d{4})\)\.\s*(.+?)\.\s*([^.]+?\d+.*)$", vor_text)
        if m_vor_parts:
            if not authors:
                authors = clean_whitespace(m_vor_parts.group(1))
            if not title:
                title = clean_whitespace(m_vor_parts.group(3))

    lines = [clean_whitespace(ln) for ln in main_first_page.splitlines() if clean_whitespace(ln)]
    filtered_lines = [
        ln
        for ln in lines[:25]
        if not re.match(
            r"^(IEEE\s+TRANSACTIONS|International\s+Journal|SOFT\s+ROBOTS|Copyright\s*©|Regular\s+Paper|Review\s+Article|\d+\s+IEEE|Downloaded\s+from)",
            ln,
            re.IGNORECASE,
        )
    ]
    if not title and filtered_lines:
        # Collect lines before author/abstract line
        title_parts: list[str] = []
        for ln in filtered_lines[:6]:
            if re.search(r"(\bAbstract\b|Member,\s*IEEE|\d,\*|\bUniversity\b|\bInstitute\b)", ln, re.IGNORECASE):
                break
            title_parts.append(ln)
            if len(" ".join(title_parts)) >= 45 and not ln.endswith((":", "-", "by", "of", "for", "and", "in")):
                break
        title = clean_whitespace(" ".join(title_parts)) or stem

    if not authors:
        for ln in filtered_lines[:10]:
            if ln == title or ln in title:
                continue
            if re.search(r"(Member,\s*IEEE|\d+\*|\band\b.*,|,.*\band\b)", ln) and len(ln) < 160:
                cleaned_auth = re.sub(r",?\s*(?:Senior\s+|Fellow,?\s+|Student\s+)?Member,?\s*IEEE", "", ln)
                cleaned_auth = re.sub(r"[\d\*†‡§]+", "", cleaned_auth)
                authors = clean_whitespace(cleaned_auth)
                break

    # 7. Extract Abstract / Problem & Method summary
    abs_m = re.search(
        r"\bAbstract\s*[—\-:]?\s*(.{80,1400}?)(?:\bIndex\s+Terms\b|\bKeywords\b|\b1\.?\s+Introduction\b|\bI\.?\s+INTRODUCTION\b|\n\n)",
        main_first_page,
        re.IGNORECASE | re.DOTALL,
    )
    if abs_m:
        problem_and_method = clean_whitespace(abs_m.group(1))[:650]
    else:
        body_preview = clean_whitespace(" ".join(filtered_lines[2:14]))
        problem_and_method = body_preview[:600]

    # 8. Extract quantitative conditions/metrics and explicit limitation sentences
    metrics_found = list(dict.fromkeys(m.group(0) for m in METRIC_VALUE_RE.finditer(main_first_page + "\n" + pages_text[-1])))[:12]

    # Prefer limitation sentences from Introduction, Discussion, Conclusion (first 3 pages + last 3 pages)
    candidate_pages = pages_text[: min(4, len(pages_text))] + pages_text[max(4, len(pages_text) - 4) :]
    explicit_lims: list[str] = []
    for pg in candidate_pages:
        flat_pg = clean_whitespace(pg)
        for sent in re.split(r"(?<=[.!?])\s+", flat_pg):
            s = sent.strip()
            if len(s) < 40 or len(s) > 320:
                continue
            if re.match(r"^\[\d+\]", s):
                continue
            if LIMITATION_SENTENCE_RE.search(s) and s not in explicit_lims:
                explicit_lims.append(s)
                if len(explicit_lims) >= 5:
                    break
        if len(explicit_lims) >= 5:
            break

    cite_key = make_cite_key(authors, year, stem)
    return (
        {
            "cite_key": cite_key,
            "entry_type": "pdf_article",
            "title": title or stem,
            "authors": authors,
            "year": year,
            "venue": venue,
            "doi": doi,
            "route_hint": infer_route_hint(f"{title} {problem_and_method}"),
            "problem_and_method": problem_and_method,
            "conditions_and_metrics": metrics_found,
            "explicit_limitations": explicit_lims,
            "page_count": len(pages_text),
            "pdf_backend": backend,
            "readable": True,
            "source_file": rel_source,
            "locator": f"PDF:p{main_page_idx + 1}-p{len(pages_text)}",
        },
        None,
    )


# ---------------------------------------------------------------------------
# Structured Literature Cards (.json / .md / .csv)
# ---------------------------------------------------------------------------

def parse_literature_json(data: Any, rel_source: str, allow_single_object: bool = True) -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    items: list[Any] = []
    if isinstance(data, list):
        items = data
    elif isinstance(data, dict):
        for key in ("literature", "references", "papers", "literature_corpus", "related_works", "items"):
            if isinstance(data.get(key), list):
                items = data[key]
                break
        if not items and allow_single_object and ("title" in data or "cite_key" in data):
            items = [data]
    for idx, item in enumerate(items, start=1):
        if not isinstance(item, dict):
            continue
        title = clean_whitespace(str(item.get("title", "")))
        authors = clean_whitespace(
            ", ".join(item["authors"]) if isinstance(item.get("authors"), list) else str(item.get("authors", item.get("author", "")))
        )
        year = clean_whitespace(str(item.get("year", "")))
        venue = clean_whitespace(str(item.get("venue", item.get("journal", item.get("booktitle", "")))))
        doi = clean_whitespace(str(item.get("doi", "")))
        cite_key = clean_whitespace(str(item.get("cite_key", item.get("id", "")))) or make_cite_key(authors, year, f"jsonref{idx}")
        prob = clean_whitespace(str(item.get("problem_and_method", item.get("abstract", item.get("summary", item.get("finding", ""))))))
        raw_lims = item.get("explicit_limitations", item.get("limitations", item.get("limitation", [])))
        if isinstance(raw_lims, str):
            lims = [clean_whitespace(raw_lims)] if raw_lims.strip() else []
        elif isinstance(raw_lims, list):
            lims = [clean_whitespace(str(x)) for x in raw_lims if str(x).strip()]
        else:
            lims = []
        raw_cond = item.get("conditions_and_metrics", item.get("metrics", item.get("conditions", [])))
        if isinstance(raw_cond, str):
            conds = [clean_whitespace(raw_cond)] if raw_cond.strip() else []
        elif isinstance(raw_cond, list):
            conds = [clean_whitespace(str(x)) for x in raw_cond if str(x).strip()]
        else:
            conds = [m.group(0) for m in METRIC_VALUE_RE.finditer(prob)]
        records.append(
            {
                "cite_key": cite_key,
                "entry_type": str(item.get("entry_type", "card")),
                "title": title,
                "authors": authors,
                "year": year,
                "venue": venue,
                "doi": doi,
                "route_hint": clean_whitespace(str(item.get("route", item.get("route_hint", "")))) or infer_route_hint(f"{title} {prob}"),
                "problem_and_method": prob or title,
                "conditions_and_metrics": conds[:10],
                "explicit_limitations": lims[:5],
                "readable": True,
                "source_file": rel_source,
                "locator": f"JSON[{idx - 1}]:{cite_key}",
            }
        )
    return records


def parse_literature_markdown(path: Path, rel_source: str) -> list[dict[str, Any]]:
    lines = path.read_text(encoding="utf-8-sig", errors="replace").splitlines()
    entries: list[dict[str, Any]] = []
    cur_head = ""
    cur_lines: list[str] = []
    cur_start = 1

    def flush_block(end_line: int) -> None:
        if not cur_head:
            return
        block_text = "\n".join(cur_lines).strip()
        ym = YEAR_RE.search(cur_head) or YEAR_RE.search(block_text)
        year = ym.group(1) if ym else ""
        dm = DOI_RE.search(block_text)
        doi = dm.group(1).rstrip(".,;)") if dm else ""
        key_m = re.search(r"\[([A-Za-z0-9_:\-]+)\]", cur_head)
        cite_key = key_m.group(1) if key_m else make_cite_key(cur_head, year, f"mdref_{len(entries)+1}")
        title = re.sub(r"^#+\s*", "", cur_head).strip()
        authors = ""
        venue = ""
        lims: list[str] = []
        for ln in cur_lines:
            s = ln.strip().lstrip("-*").strip()
            if re.match(r"^(authors?|作者)\s*[:：]", s, re.IGNORECASE):
                authors = clean_whitespace(re.split(r"[:：]", s, maxsplit=1)[1])
            elif re.match(r"^(venue|journal|booktitle|期刊|会议|来源)\s*[:：]", s, re.IGNORECASE):
                venue = clean_whitespace(re.split(r"[:：]", s, maxsplit=1)[1])
            elif re.match(r"^(title|标题)\s*[:：]", s, re.IGNORECASE):
                title = clean_whitespace(re.split(r"[:：]", s, maxsplit=1)[1])
            elif re.match(r"^(limitations?|局限|缺点|未覆盖)\s*[:：]", s, re.IGNORECASE):
                lims.append(clean_whitespace(re.split(r"[:：]", s, maxsplit=1)[1]))
            elif LIMITATION_SENTENCE_RE.search(s):
                lims.append(clean_whitespace(s))
        flat = clean_whitespace(block_text)
        entries.append(
            {
                "cite_key": cite_key,
                "entry_type": "markdown_card",
                "title": title,
                "authors": authors,
                "year": year,
                "venue": venue,
                "doi": doi,
                "route_hint": infer_route_hint(f"{title} {flat}"),
                "problem_and_method": flat[:600] or title,
                "conditions_and_metrics": [m.group(0) for m in METRIC_VALUE_RE.finditer(flat)][:10],
                "explicit_limitations": list(dict.fromkeys(lims))[:5],
                "readable": True,
                "source_file": rel_source,
                "locator": f"L{cur_start}-L{end_line}",
            }
        )

    for lineno, ln in enumerate(lines, start=1):
        if re.match(r"^#{2,4}\s+\S+", ln):
            flush_block(lineno - 1)
            cur_head = ln.strip()
            cur_lines = []
            cur_start = lineno
        elif cur_head:
            cur_lines.append(ln)
    flush_block(len(lines))
    return entries


# ---------------------------------------------------------------------------
# Own-Work Facts Parser (.md / .tex / .json / .csv / .yaml)
# ---------------------------------------------------------------------------

def classify_own_fact_category(text: str, section: str) -> str:
    combined = f"{section} {text}".lower()
    if any(k in combined for k in ["limitation", "boundary", "fail", "not applicable", "constraint", "局限", "边界", "防坑", "约束"]):
        return "boundary_or_constraint"
    if FIG_TABLE_RE.search(text) or any(k in combined for k in ["result", "accuracy", "force", "f1", "auc", "rmse", "验证结果", "实验结果", "指标", "峰值"]):
        return "experimental_result_or_metric"
    if any(k in combined for k in ["dataset", "benchmark", "specimen", "工况", "试样", "数据集", "模具", "规格"]):
        return "dataset_specimen_or_setup"
    return "method_or_mechanism"


def parse_own_markdown_or_tex(path: Path, rel_source: str) -> list[dict[str, Any]]:
    lines = path.read_text(encoding="utf-8-sig", errors="replace").splitlines()
    facts: list[dict[str, Any]] = []
    current_headings: list[str] = []

    for lineno, raw_line in enumerate(lines, start=1):
        stripped = raw_line.strip()
        if not stripped or stripped.startswith("<!--"):
            continue
        m_md_h = re.match(r"^(#{1,4})\s+(.+)$", stripped)
        m_tex_h = re.match(r"^\\(section|subsection|subsubsection)\*?\{([^}]+)\}", stripped)
        if m_md_h:
            level = len(m_md_h.group(1))
            title = clean_whitespace(m_md_h.group(2))
            current_headings = current_headings[: level - 1] + [title]
            continue
        if m_tex_h:
            cmd, title = m_tex_h.group(1), clean_whitespace(m_tex_h.group(2))
            level = {"section": 1, "subsection": 2, "subsubsection": 3}[cmd]
            current_headings = current_headings[: level - 1] + [title]
            continue

        section_ctx = " > ".join(current_headings)
        # Skip literature survey notes embedded inside own project context so they don't masquerade as own contributions!
        if LIT_SECTION_HEADING_RE.search(section_ctx):
            continue

        # Skip pure markdown table separator lines or display math delimiters
        if re.match(r"^[\|\-:\s]+$", stripped) or stripped in {"$$", "---", "***"}:
            continue

        cleaned = clean_whitespace(re.sub(r"^[\-\*\+]\s+|\d+\.\s+", "", stripped))
        is_pending = bool(PENDING_HEADING_RE.search(section_ctx) or PENDING_INLINE_RE.search(cleaned))
        min_len = 6 if is_pending else 14
        if len(cleaned) < min_len:
            continue

        status = "planned_or_pending" if is_pending else "verified_fact"
        fig_tables = [m.group(1) for m in FIG_TABLE_RE.finditer(cleaned)]
        metrics = [m.group(0) for m in METRIC_VALUE_RE.finditer(cleaned)]
        category = "planned_future_or_pending_work" if is_pending else classify_own_fact_category(cleaned, section_ctx)

        # Keep informative lines (with metrics, fig/table refs, mechanisms, structured bullets, or pending items)
        if metrics or fig_tables or is_pending or stripped.startswith(("*", "-", "|")) or len(cleaned) >= 28:
            facts.append(
                {
                    "status": status,
                    "category": category,
                    "section": section_ctx or "root",
                    "statement": cleaned[:420],
                    "metrics_and_values": list(dict.fromkeys(metrics))[:10],
                    "figure_or_table_refs": list(dict.fromkeys(fig_tables)),
                    "source_file": rel_source,
                    "locator": f"L{lineno}",
                }
            )
    return facts


def parse_own_csv(path: Path, rel_source: str) -> list[dict[str, Any]]:
    text = path.read_text(encoding="utf-8-sig", errors="replace")
    reader = csv.DictReader(text.splitlines())
    facts: list[dict[str, Any]] = []
    for row_idx, row in enumerate(reader, start=2):
        pairs = [f"{k.strip()}={v.strip()}" for k, v in row.items() if k and v and str(v).strip()]
        if not pairs:
            continue
        stmt = "; ".join(pairs)
        is_pending = bool(PENDING_INLINE_RE.search(stmt))
        facts.append(
            {
                "status": "planned_or_pending" if is_pending else "verified_fact",
                "category": "experimental_result_or_metric",
                "section": f"CSV:{path.name}",
                "statement": stmt[:420],
                "metrics_and_values": [m.group(0) for m in METRIC_VALUE_RE.finditer(stmt)][:10],
                "figure_or_table_refs": [f"Table ({path.name})"],
                "source_file": rel_source,
                "locator": f"row:{row_idx}",
            }
        )
    return facts


def parse_own_json_or_yaml(path: Path, rel_source: str) -> list[dict[str, Any]]:
    facts: list[dict[str, Any]] = []
    raw = path.read_text(encoding="utf-8-sig", errors="replace")
    if path.suffix.lower() == ".json":
        try:
            data = json.loads(raw)
        except json.JSONDecodeError:
            return facts
        flat_items = _flatten_dict(data)
        for key_path, val in flat_items[:80]:
            if any(skip in key_path.lower() for skip in ["output_contract", "literature", "references"]):
                continue
            stmt = f"{key_path}: {val}"
            is_pending = bool(PENDING_INLINE_RE.search(stmt))
            facts.append(
                {
                    "status": "planned_or_pending" if is_pending else "verified_fact",
                    "category": classify_own_fact_category(stmt, key_path),
                    "section": "JSON",
                    "statement": clean_whitespace(stmt)[:420],
                    "metrics_and_values": [m.group(0) for m in METRIC_VALUE_RE.finditer(str(val))][:8],
                    "figure_or_table_refs": [m.group(1) for m in FIG_TABLE_RE.finditer(str(val))],
                    "source_file": rel_source,
                    "locator": f"$.{key_path}",
                }
            )
    else:
        for lineno, ln in enumerate(raw.splitlines(), start=1):
            s = ln.strip()
            if not s or s.startswith("#") or ":" not in s:
                continue
            is_pending = bool(PENDING_INLINE_RE.search(s))
            facts.append(
                {
                    "status": "planned_or_pending" if is_pending else "verified_fact",
                    "category": classify_own_fact_category(s, "YAML"),
                    "section": "YAML",
                    "statement": clean_whitespace(s)[:420],
                    "metrics_and_values": [m.group(0) for m in METRIC_VALUE_RE.finditer(s)][:8],
                    "figure_or_table_refs": [],
                    "source_file": rel_source,
                    "locator": f"L{lineno}",
                }
            )
    return facts


def _flatten_dict(obj: Any, prefix: str = "") -> list[tuple[str, Any]]:
    out: list[tuple[str, Any]] = []
    if isinstance(obj, dict):
        for k, v in obj.items():
            p = f"{prefix}.{k}" if prefix else str(k)
            out.extend(_flatten_dict(v, p))
    elif isinstance(obj, list):
        if all(not isinstance(x, (dict, list)) for x in obj):
            out.append((prefix, ", ".join(str(x) for x in obj)))
        else:
            for idx, v in enumerate(obj):
                out.extend(_flatten_dict(v, f"{prefix}[{idx}]"))
    elif obj is not None and str(obj).strip() != "":
        out.append((prefix, obj))
    return out


# ---------------------------------------------------------------------------
# Deduplication & Material Gap Diagnosis
# ---------------------------------------------------------------------------

def deduplicate_literature(raw_entries: list[dict[str, Any]]) -> list[dict[str, Any]]:
    merged: list[dict[str, Any]] = []
    by_doi: dict[str, int] = {}
    by_key: dict[str, int] = {}
    by_title: dict[str, int] = {}

    for entry in raw_entries:
        doi_norm = entry.get("doi", "").lower().strip()
        key_norm = entry.get("cite_key", "").lower().strip()
        title_norm = normalize_title_key(entry.get("title", ""))

        target_idx: int | None = None
        if doi_norm and doi_norm in by_doi:
            target_idx = by_doi[doi_norm]
        elif key_norm and key_norm in by_key:
            target_idx = by_key[key_norm]
        elif len(title_norm) >= 16 and title_norm in by_title:
            target_idx = by_title[title_norm]

        if target_idx is None:
            idx = len(merged)
            merged.append(dict(entry))
            if doi_norm:
                by_doi[doi_norm] = idx
            if key_norm:
                by_key[key_norm] = idx
            if len(title_norm) >= 16:
                by_title[title_norm] = idx
        else:
            existing = merged[target_idx]
            # Enrich missing fields from secondary source (e.g., .bib + .pdf or .md card)
            for field in ("title", "authors", "year", "venue", "doi", "problem_and_method", "route_hint"):
                if not existing.get(field) and entry.get(field):
                    existing[field] = entry[field]
            existing["conditions_and_metrics"] = list(
                dict.fromkeys(existing.get("conditions_and_metrics", []) + entry.get("conditions_and_metrics", []))
            )[:12]
            existing["explicit_limitations"] = list(
                dict.fromkeys(existing.get("explicit_limitations", []) + entry.get("explicit_limitations", []))
            )[:6]
            if entry.get("source_file") and entry["source_file"] not in existing["source_file"]:
                existing["source_file"] = f"{existing['source_file']}; {entry['source_file']}"

    used_keys: set[str] = set()
    for idx, item in enumerate(merged, start=1):
        item["lit_id"] = f"LIT-{idx:03d}"
        ck = item.get("cite_key") or f"ref{idx}"
        if ck.lower() in used_keys:
            ck = f"{ck}_{idx}"
        used_keys.add(ck.lower())
        item["cite_key"] = ck
        missing_meta = [f for f in ("title", "authors", "year", "venue") if not str(item.get(f, "")).strip()]
        item["missing_metadata_fields"] = missing_meta
        item["metadata_complete"] = len(missing_meta) == 0 and bool(item.get("readable", True))
    return merged


def diagnose_material_gaps(
    own_facts: list[dict[str, Any]],
    lit_corpus: list[dict[str, Any]],
    preset_gaps: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    gaps: list[dict[str, Any]] = list(preset_gaps)

    readable_lits = [x for x in lit_corpus if x.get("readable", True)]
    if not readable_lits:
        gaps.append(
            {
                "gap_id": "",
                "category": "empty_literature_corpus",
                "severity": "high",
                "source_file": "(input_corpus)",
                "detail": "No readable reference papers or bibliography entries were found. Do not fabricate citations; mark literature slots as [待补充文献证据].",
            }
        )
    else:
        for item in readable_lits:
            missing = item.get("missing_metadata_fields", [])
            if missing:
                gaps.append(
                    {
                        "gap_id": "",
                        "category": "incomplete_citation_metadata",
                        "severity": "low",
                        "source_file": item.get("source_file", ""),
                        "lit_id": item["lit_id"],
                        "detail": f"{item['lit_id']} ({item['cite_key']}) is missing metadata fields: {', '.join(missing)}.",
                    }
                )
            if not item.get("explicit_limitations"):
                gaps.append(
                    {
                        "gap_id": "",
                        "category": "missing_explicit_limitation_in_source",
                        "severity": "low",
                        "source_file": item.get("source_file", ""),
                        "lit_id": item["lit_id"],
                        "detail": f"{item['lit_id']} ({item['cite_key']}) has no extracted limitation sentence; avoid attributing unverified flaws to it without manual reading.",
                    }
                )

    verified_own = [f for f in own_facts if f.get("status") == "verified_fact"]
    pending_own = [f for f in own_facts if f.get("status") == "planned_or_pending"]
    if not verified_own:
        gaps.append(
            {
                "gap_id": "",
                "category": "missing_own_work_facts",
                "severity": "high",
                "source_file": "(own_work)",
                "detail": "No verified own-work method or experimental facts were found. Contributions cannot claim empirical gains without own-work evidence.",
            }
        )
    else:
        has_quant_result = any(
            f.get("category") == "experimental_result_or_metric" and f.get("metrics_and_values")
            for f in verified_own
        )
        if not has_quant_result:
            gaps.append(
                {
                    "gap_id": "",
                    "category": "missing_own_quantitative_results",
                    "severity": "medium",
                    "source_file": "(own_work)",
                    "detail": "Own-work materials describe mechanisms/setup but lack verified quantitative experimental metrics; frame contributions around verified design/formulation only.",
                }
            )
    if pending_own:
        gaps.append(
            {
                "gap_id": "",
                "category": "pending_own_work_must_not_be_claimed_as_completed",
                "severity": "medium",
                "source_file": pending_own[0].get("source_file", ""),
                "detail": (
                    f"Detected {len(pending_own)} planned/pending item(s) in own-work materials "
                    f"(e.g., {pending_own[0]['id']} at {pending_own[0]['locator']}). "
                    "Must NOT claim these pending experiments as completed paper contributions."
                ),
            }
        )

    for idx, g in enumerate(gaps, start=1):
        g["gap_id"] = f"MGAP-{idx:03d}"
    return gaps


# ---------------------------------------------------------------------------
# File Discovery & Main CLI
# ---------------------------------------------------------------------------

def discover_files(input_dirs: list[Path]) -> list[tuple[Path, str]]:
    found: list[tuple[Path, str]] = []
    seen: set[Path] = set()
    for base in input_dirs:
        if not base.exists():
            continue
        if base.is_file():
            resolved = base.resolve()
            if resolved not in seen:
                seen.add(resolved)
                found.append((base, base.name))
            continue
        base_resolved = base.resolve()
        for p in sorted(base.rglob("*")):
            if p.is_symlink() or not p.is_file():
                continue
            if any(part in SKIP_DIRS for part in p.parts):
                continue
            if p.name.lower() in SKIP_FILENAMES or SAMPLE_OUTPUT_PATTERNS.search(p.name) or NON_BUSINESS_META_RE.search(p.name):
                continue
            resolved = p.resolve()
            try:
                resolved.relative_to(base_resolved)
            except ValueError:
                continue
            if resolved in seen:
                continue
            seen.add(resolved)
            rel = p.relative_to(base).as_posix()
            found.append((p, rel))
    return found


def classify_input_role(path: Path, rel_path: str) -> str:
    ext = path.suffix.lower()
    name_low = path.name.lower()
    if ext in {".bib", ".ris", ".pdf", ".xml"} or name_low.endswith((".xml.txt", ".ris.txt")):
        return "literature"
    if ext in {".pptx", ".docx", ".xlsx", ".png", ".jpg", ".jpeg", ".zip", ".pyc"}:
        return "skip_binary"
    if name_low == "case.json":
        return "case_json"
    if LIT_NAME_PATTERNS.search(rel_path) and not OWN_NAME_PATTERNS.search(path.name):
        return "literature"
    if OWN_NAME_PATTERNS.search(rel_path) or ext in {".yaml", ".yml", ".tex", ".csv"}:
        return "own_work"
    if ext in {".md", ".txt", ".json"}:
        return "own_work"
    return "skip_other"


def render_catalog_summary_md(
    catalog: dict[str, Any],
    max_own: int = 40,
    max_lit: int = 30,
    max_gaps: int = 25,
    max_chars: int = 18000,
) -> str:
    st = catalog.get("corpus_stats") or {}
    figs_preview = list(st.get("own_figures_and_tables") or [])
    figs_str = str(figs_preview[:25]) + (f" (+{len(figs_preview) - 25} more)" if len(figs_preview) > 25 else "")
    lines = [
        "# Research Material Catalog Summary (`OWN-xxx` vs `LIT-xxx`)",
        "",
        f"- **Verified Own-Work Facts**: `{st.get('own_verified_facts_count', 0)}` | **Excluded Planned/Pending**: `{st.get('own_pending_items_count', 0)}`",
        f"- **Verified Own Figures/Tables**: `{figs_str}`",
        f"- **Readable Literature**: `{st.get('literature_readable_count', 0)}/{st.get('literature_total_count', 0)}` (Years: `{st.get('year_range', [])}`)",
        f"- **Material Gaps**: `{st.get('material_gaps_count', 0)}`",
        "",
    ]
    sev_rank = {"high": 0, "medium": 1, "low": 2}
    gaps = sorted(catalog.get("material_gaps") or [], key=lambda g: sev_rank.get(str(g.get("severity", "low")).lower(), 2))
    high_gaps = [g for g in gaps if str(g.get("severity", "")).lower() == "high"]
    if high_gaps:
        lines.extend(["## 0. High-Severity Material Gaps (Priority Alerts)", ""])
        for g in high_gaps[:10]:
            lines.append(f"- **`{g['gap_id']}`** [HIGH · `{g.get('category')}`]: {str(g.get('detail', ''))[:260]}")
        lines.append("")
    lines.extend([
        "## 1. Verified Own-Work Facts (SAFE to ground Contributions)",
        "",
    ])
    verified = [f for f in catalog.get("own_work_facts", []) if f.get("status") == "verified_fact"]
    pending = [f for f in catalog.get("own_work_facts", []) if f.get("status") != "verified_fact"]
    if not verified:
        lines.append("- *(None detected — do not claim unverified empirical contributions.)*")
    for f in verified[:max_own]:
        extras = []
        if f.get("metrics_and_values"):
            extras.append(f"metrics={f['metrics_and_values']}")
        if f.get("figure_or_table_refs"):
            extras.append(f"figs={f['figure_or_table_refs']}")
        ext_str = f" | {'; '.join(extras)}" if extras else ""
        lines.append(f"- **`{f['id']}`** (`{f['source_file']}:{f['locator']}`): {f['statement']}{ext_str}")
    if len(verified) > max_own:
        lines.append(f"- *... ({len(verified) - max_own} additional verified own-work facts omitted for context budget; see `material_catalog.json`)*")

    if pending:
        lines.extend(["", "## 2. Planned / Pending Own Items (STRICTLY EXCLUDE from Completed Contributions)", ""])
        for f in pending[:20]:
            lines.append(f"- **`{f['id']}` [PENDING]** (`{f['source_file']}:{f['locator']}`): {f['statement']}")
        if len(pending) > 20:
            lines.append(f"- *... ({len(pending) - 20} additional pending items omitted; see `material_catalog.json`)*")

    lines.extend(["", "## 3. Readable Literature Corpus (`LIT-xxx`)", ""])
    # Prioritize readable entries first so unreadable PDFs never crowd out readable literature
    all_lits = sorted(catalog.get("literature_corpus", []), key=lambda x: (not x.get("readable", True), x.get("lit_id", "")))
    for item in all_lits[:max_lit]:
        flag = "" if item.get("readable", True) else " **[UNREADABLE - DO NOT CITE]**"
        lines.append(
            f"- **`{item['lit_id']}`** (`cite_key={item['cite_key']}`, `{item.get('year') or 'n.d.'}`, route=`{item.get('route_hint')}`){flag}: "
            f"**{item.get('title')}** — {item.get('authors') or 'Unknown author'} ({item.get('venue') or 'Venue N/A'})"
        )
        if item.get("problem_and_method"):
            lines.append(f"  - *Method/Findings*: {item['problem_and_method'][:260]}")
        if item.get("conditions_and_metrics"):
            lines.append(f"  - *Metrics*: `{item['conditions_and_metrics'][:8]}`")
        if item.get("explicit_limitations"):
            lines.append(f"  - *Limitations*: {'; '.join(item['explicit_limitations'][:2])}")
    if len(all_lits) > max_lit:
        lines.append(f"- *... ({len(all_lits) - max_lit} additional literature records omitted for context budget; see `material_catalog.json`)*")

    if gaps:
        lines.extend(["", "## 4. Material Gaps & Boundary Warnings", ""])
        for g in gaps[:max_gaps]:
            lines.append(f"- **`{g['gap_id']}`** [{g.get('severity', 'low').upper()} · `{g.get('category')}`]: {str(g.get('detail', ''))[:260]}")
        if len(gaps) > max_gaps:
            lines.append(f"- *... ({len(gaps) - max_gaps} additional lower-priority gaps omitted; see `material_catalog.json`)*")

    text = "\n".join(lines) + "\n"
    if len(text) > max_chars:
        text = text[: max_chars - 120].rstrip() + "\n\n*(Summary truncated to context budget; inspect `material_catalog.json` by ID if needed.)*\n"
    return text


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Catalog research inputs into own_work_facts (OWN-xxx) and literature_corpus (LIT-xxx)."
    )
    parser.add_argument(
        "--input-dir",
        action="append",
        default=[],
        help="Input directory (repeatable) containing own research materials and reference papers/bib.",
    )
    parser.add_argument(
        "--own-file",
        action="append",
        default=[],
        help="Explicit file path(s) to classify as own-work facts.",
    )
    parser.add_argument(
        "--lit-file",
        action="append",
        default=[],
        help="Explicit file path(s) to classify as literature corpus.",
    )
    parser.add_argument(
        "--out",
        required=True,
        help="Output JSON path for material_catalog.json.",
    )
    parser.add_argument(
        "--out-md",
        default=None,
        help="Optional concise Markdown summary path (material_catalog_summary.md).",
    )
    args = parser.parse_args()

    pdf_backend = detect_pdf_backend()
    own_facts_raw: list[dict[str, Any]] = []
    lit_entries_raw: list[dict[str, Any]] = []
    preset_gaps: list[dict[str, Any]] = []
    scanned_files: list[dict[str, str]] = []

    def _has_symlink_ancestor(path: Path) -> bool:
        return any(anc.is_symlink() for anc in [path] + list(path.parents))

    def _accept_explicit_file(raw_path: str, role: str) -> None:
        p = Path(raw_path)
        if not p.exists():
            preset_gaps.append(
                {
                    "gap_id": "",
                    "category": "missing_explicit_input_file",
                    "severity": "medium",
                    "source_file": raw_path,
                    "detail": f"Explicit --{role} path does not exist: '{raw_path}'.",
                }
            )
            return
        if _has_symlink_ancestor(p) or not p.is_file():
            preset_gaps.append(
                {
                    "gap_id": "",
                    "category": "rejected_unsafe_explicit_input",
                    "severity": "medium",
                    "source_file": raw_path,
                    "detail": f"Rejected explicit --{role} path (symlink component or non-regular file): '{raw_path}'.",
                }
            )
            return
        if p.name.lower() in SKIP_FILENAMES or NON_BUSINESS_META_RE.search(p.name):
            preset_gaps.append(
                {
                    "gap_id": "",
                    "category": "rejected_meta_explicit_input",
                    "severity": "low",
                    "source_file": p.name,
                    "detail": f"Skipped platform/meta file passed to --{role}: '{p.name}'.",
                }
            )
            return
        explicit_items.append((p, p.name, role))

    explicit_items: list[tuple[Path, str, str]] = []
    for f in args.own_file:
        _accept_explicit_file(f, "own_work")
    for f in args.lit_file:
        _accept_explicit_file(f, "literature")

    discovered = discover_files([Path(d) for d in args.input_dir])
    explicit_resolved = {p.resolve() for p, _, _ in explicit_items}

    worklist: list[tuple[Path, str, str]] = list(explicit_items)
    for p, rel in discovered:
        if p.resolve() in explicit_resolved:
            continue
        role = classify_input_role(p, rel)
        worklist.append((p, rel, role))

    for p, rel, role in worklist:
        ext = p.suffix.lower()
        scanned_files.append({"file": rel, "role": role, "ext": ext})
        if role.startswith("skip_"):
            continue
        if role == "case_json":
            try:
                cdata = json.loads(p.read_text(encoding="utf-8-sig", errors="replace"))
            except json.JSONDecodeError as exc:
                preset_gaps.append(
                    {
                        "gap_id": "",
                        "category": "corrupted_input_file",
                        "severity": "medium",
                        "source_file": rel,
                        "detail": f"Malformed JSON in case file '{rel}': {exc}",
                    }
                )
                continue
            if not isinstance(cdata, dict):
                preset_gaps.append(
                    {
                        "gap_id": "",
                        "category": "corrupted_input_file",
                        "severity": "medium",
                        "source_file": rel,
                        "detail": f"Expected JSON object in case file '{rel}', got {type(cdata).__name__}.",
                    }
                )
                continue
            # Never treat top-level case.json metadata (e.g., case title) as a literature paper!
            lit_entries_raw.extend(parse_literature_json(cdata, rel, allow_single_object=False))
            # Only ingest explicitly declared structured `own_facts` in case.json to prevent task/rubric spec contamination
            if isinstance(cdata.get("own_facts"), (dict, list)):
                for kp, val in _flatten_dict(cdata["own_facts"], "own_facts"):
                    is_pend = bool(PENDING_INLINE_RE.search(f"{kp} {val}"))
                    own_facts_raw.append(
                        {
                            "status": "planned_or_pending" if is_pend else "verified_fact",
                            "category": "planned_future_or_pending_work" if is_pend else classify_own_fact_category(str(val), kp),
                            "section": "case.json",
                            "statement": clean_whitespace(f"{kp}: {val}")[:420],
                            "metrics_and_values": [m.group(0) for m in METRIC_VALUE_RE.finditer(str(val))][:8],
                            "figure_or_table_refs": [m.group(1) for m in FIG_TABLE_RE.finditer(str(val))],
                            "source_file": rel,
                            "locator": f"$.{kp}",
                        }
                    )
            continue

        if role == "literature":
            name_low = p.name.lower()
            if ext == ".bib":
                lit_entries_raw.extend(parse_bibtex_file(p, rel))
            elif ext == ".ris" or name_low.endswith(".ris.txt"):
                lit_entries_raw.extend(parse_ris_file(p, rel))
            elif ext == ".xml" or name_low.endswith(".xml.txt"):
                xml_entries, xml_gap = parse_jats_xml_file(p, rel)
                lit_entries_raw.extend(xml_entries)
                if xml_gap is not None:
                    preset_gaps.append(xml_gap)
            elif ext == ".pdf":
                entry, gap = parse_pdf_reference(p, rel, pdf_backend)
                lit_entries_raw.append(entry)
                if gap is not None:
                    preset_gaps.append(gap)
            elif ext == ".json":
                try:
                    jdata = json.loads(p.read_text(encoding="utf-8-sig", errors="replace"))
                    lit_entries_raw.extend(parse_literature_json(jdata, rel))
                except json.JSONDecodeError as exc:
                    preset_gaps.append(
                        {
                            "gap_id": "",
                            "category": "corrupted_input_file",
                            "severity": "medium",
                            "source_file": rel,
                            "detail": f"Malformed JSON in literature file '{rel}': {exc}",
                        }
                    )
            elif ext in {".md", ".txt"}:
                lit_entries_raw.extend(parse_literature_markdown(p, rel))
            continue

        if role == "own_work":
            if ext in {".md", ".txt", ".tex"}:
                own_facts_raw.extend(parse_own_markdown_or_tex(p, rel))
            elif ext == ".csv":
                own_facts_raw.extend(parse_own_csv(p, rel))
            elif ext in {".json", ".yaml", ".yml"}:
                if ext == ".json":
                    try:
                        jdata = json.loads(p.read_text(encoding="utf-8-sig", errors="replace"))
                        maybe_lits = parse_literature_json(jdata, rel)
                        if maybe_lits:
                            lit_entries_raw.extend(maybe_lits)
                    except json.JSONDecodeError:
                        pass
                own_facts_raw.extend(parse_own_json_or_yaml(p, rel))

    for idx, fact in enumerate(own_facts_raw, start=1):
        fact["id"] = f"OWN-{idx:03d}"

    lit_corpus = deduplicate_literature(lit_entries_raw)
    material_gaps = diagnose_material_gaps(own_facts_raw, lit_corpus, preset_gaps)

    years = [int(x["year"]) for x in lit_corpus if str(x.get("year", "")).isdigit()]
    max_year = max(years) if years else None
    recent_cutoff = max(2020, (max_year - 4)) if max_year else 2020
    recent_count = sum(1 for y in years if y >= recent_cutoff)
    readable_lits = [x for x in lit_corpus if x.get("readable", True)]
    own_verified = [f for f in own_facts_raw if f.get("status") == "verified_fact"]
    own_pending = [f for f in own_facts_raw if f.get("status") == "planned_or_pending"]
    all_fig_tables = sorted(
        {ref for f in own_verified for ref in f.get("figure_or_table_refs", [])}
    )
    route_groups = sorted({x.get("route_hint", "general_prior_route") for x in readable_lits})

    catalog = {
        "schema_version": "1.0",
        "pdf_backend_detected": pdf_backend,
        "scanned_files": scanned_files,
        "corpus_stats": {
            "own_verified_facts_count": len(own_verified),
            "own_pending_items_count": len(own_pending),
            "own_figures_and_tables": all_fig_tables,
            "literature_total_count": len(lit_corpus),
            "literature_readable_count": len(readable_lits),
            "literature_metadata_complete_count": sum(1 for x in readable_lits if x.get("metadata_complete")),
            "literature_with_explicit_limitations_count": sum(1 for x in readable_lits if x.get("explicit_limitations")),
            "year_range": [min(years), max(years)] if years else [],
            "recent_literature_cutoff_year": recent_cutoff,
            "recent_literature_count": recent_count,
            "detected_route_hints": route_groups,
            "material_gaps_count": len(material_gaps),
        },
        "own_work_facts": own_facts_raw,
        "literature_corpus": lit_corpus,
        "material_gaps": material_gaps,
    }

    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(catalog, ensure_ascii=False, indent=2), encoding="utf-8")

    out_md_posix = None
    if args.out_md:
        out_md_p = Path(args.out_md)
        out_md_p.parent.mkdir(parents=True, exist_ok=True)
        out_md_p.write_text(render_catalog_summary_md(catalog), encoding="utf-8")
        out_md_posix = out_md_p.as_posix()

    print(
        json.dumps(
            {
                "status": "cataloged",
                "out": out_path.as_posix(),
                "out_md": out_md_posix,
                "pdf_backend": pdf_backend,
                "own_verified_facts": len(own_verified),
                "own_pending_items": len(own_pending),
                "literature_readable": len(readable_lits),
                "literature_total": len(lit_corpus),
                "material_gaps": len(material_gaps),
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
