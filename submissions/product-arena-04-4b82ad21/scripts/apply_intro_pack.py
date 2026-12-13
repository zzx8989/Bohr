#!/usr/bin/env python3
"""Compile compact `intro_pack.json` into publication-ready Introduction & Related Work,
2D taxonomy comparison matrix, verified bibliography, 1:1 evidence traceability map,
four-pillar audit report, and Harbor `result.json` in a single atomic pass.

Uses Python 3.9+ standard library only.
"""

from __future__ import annotations

import sys

sys.dont_write_bytecode = True

import argparse
import json
import re
import shutil
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from build_result_json import assemble_result_json, extract_case_id, load_strict_json_object  # noqa: E402
from verify_intro_and_related_work import (  # noqa: E402
    extract_first_author_surname,
    render_audit_markdown,
    run_verification,
)

LIT_GROUP_BRACKET_RE = re.compile(r"\[((?:LIT-\d{3,4})(?:\s*,\s*LIT-\d{3,4})*)\]")
SINGLE_LIT_RE = re.compile(r"\b(LIT-\d{3,4})\b")


def tex_escape(text: str) -> str:
    """Escape plain prose characters for LaTeX while preserving inline `$ ... $` and `\\cite{...}`."""
    # Protect \cite{...} and inline $...$
    tokens: list[str] = []

    def _stash(m: re.Match[str]) -> str:
        tokens.append(m.group(0))
        return f"@@TOK{len(tokens) - 1}@@"

    s = re.sub(r"\\cite[tp]?\{[^}]+\}|\$[^$]+\$", _stash, text)
    s = s.replace("\\", "@@BSLASH@@")
    s = s.replace("{", "\\{").replace("}", "\\}")
    s = s.replace("@@BSLASH@@", "\\textbackslash{}")
    for ch, rep in (
        ("&", "\\&"),
        ("%", "\\%"),
        ("#", "\\#"),
        ("_", "\\_"),
        ("^", "\\textasciicircum{}"),
        ("~", "\\textasciitilde{}"),
    ):
        s = s.replace(ch, rep)
    for idx, tok in enumerate(tokens):
        s = s.replace(f"@@TOK{idx}@@", tok)
    return s


def format_authors_short(authors: str) -> str:
    if not authors:
        return "Unknown"
    parts = [p.strip() for p in re.split(r"\s+and\s+|;", authors) if p.strip()]
    if not parts:
        return "Unknown"
    surnames: list[str] = []
    for p in parts[:2]:
        if "," in p:
            surnames.append(p.split(",")[0].strip())
        else:
            toks = [t for t in p.split() if t]
            surnames.append(toks[-1] if toks else p)
    if len(parts) == 1:
        return surnames[0]
    if len(parts) == 2:
        return f"{surnames[0]} & {surnames[1]}"
    return f"{surnames[0]} et al."


def format_reference_entry(item: dict[str, Any]) -> str:
    authors = item.get("authors") or "Unknown Author"
    year = item.get("year") or "n.d."
    title = item.get("title") or item.get("cite_key") or item.get("lit_id")
    venue = item.get("venue") or ""
    doi = item.get("doi") or ""
    parts = [f"{authors} ({year}).", f"{title}."]
    if venue:
        parts.append(f"*{venue}*.")
    if doi:
        parts.append(f"DOI: {doi}.")
    return " ".join(parts)


def format_bibtex_entry(item: dict[str, Any]) -> str:
    etype = item.get("entry_type") or "article"
    if etype not in {"article", "inproceedings", "book", "incollection", "phdthesis", "mastersthesis", "misc"}:
        etype = "article"
    ck = item.get("cite_key") or item["lit_id"].lower()
    fields: list[tuple[str, str]] = []
    if item.get("authors"):
        fields.append(("author", item["authors"]))
    if item.get("title"):
        fields.append(("title", "{" + item["title"] + "}"))
    if item.get("venue"):
        vkey = "booktitle" if etype == "inproceedings" else "journal"
        fields.append((vkey, item["venue"]))
    if item.get("year"):
        fields.append(("year", str(item["year"])))
    if item.get("doi"):
        fields.append(("doi", item["doi"]))
    lines = [f"@{etype}{{{ck},"]
    for idx, (k, v) in enumerate(fields):
        comma = "," if idx < len(fields) - 1 else ""
        lines.append(f"  {k} = {{{v}}}{comma}")
    lines.append("}")
    return "\n".join(lines)


class CitationRegistry:
    """Deterministic citation numbering & formatting from verified `material_catalog.json`."""

    def __init__(self, lit_by_id: dict[str, dict[str, Any]], style: str = "numeric") -> None:
        self.lit_by_id = lit_by_id
        self.style = style
        self.order: list[str] = []
        self.num_map: dict[str, int] = {}
        self.errors: list[str] = []

    def register(self, lit_id: str) -> int | None:
        item = self.lit_by_id.get(lit_id)
        if item is None or not item.get("readable", True):
            self.errors.append(f"INVALID_OR_UNREADABLE_LIT_ID: '{lit_id}' is not a readable entry in material_catalog.json.")
            return None
        if lit_id not in self.num_map:
            self.order.append(lit_id)
            self.num_map[lit_id] = len(self.order)
        return self.num_map[lit_id]

    def format_ids(self, lit_ids: list[str], latex_mode: bool = False) -> str:
        valid_ids: list[str] = []
        for lid in lit_ids:
            if self.register(lid) is not None and lid not in valid_ids:
                valid_ids.append(lid)
        if not valid_ids:
            return "[待补充文献证据]"
        if latex_mode or self.style == "latex_cite":
            keys = [self.lit_by_id[lid]["cite_key"] for lid in valid_ids]
            return "\\cite{" + ",".join(keys) + "}"
        if self.style == "author_year":
            chunks = []
            for lid in valid_ids:
                it = self.lit_by_id[lid]
                chunks.append(f"{format_authors_short(it.get('authors', ''))}, {it.get('year') or 'n.d.'}")
            return "(" + "; ".join(chunks) + ")"
        nums = sorted(self.num_map[lid] for lid in valid_ids)
        return "[" + ", ".join(str(n) for n in nums) + "]"

    def rewrite_prose(self, text: str, latex_mode: bool = False) -> str:
        def _repl_bracket(m: re.Match[str]) -> str:
            ids = [x.strip() for x in m.group(1).split(",") if x.strip()]
            return self.format_ids(ids, latex_mode=latex_mode)

        rewritten = LIT_GROUP_BRACKET_RE.sub(_repl_bracket, text)
        # Also catch bare LIT-xxx outside brackets if any
        def _repl_bare(m: re.Match[str]) -> str:
            return self.format_ids([m.group(1)], latex_mode=latex_mode)

        return SINGLE_LIT_RE.sub(_repl_bare, rewritten)


def validate_pack_semantics(pack: dict[str, Any], catalog: dict[str, Any]) -> list[str]:
    errors: list[str] = []
    own_by_id = {f["id"]: f for f in catalog.get("own_work_facts", [])}
    lit_by_id = {x["lit_id"]: x for x in catalog.get("literature_corpus", [])}
    readable_lits = [x for x in catalog.get("literature_corpus", []) if x.get("readable", True)]

    if not pack.get("background_paragraphs"):
        errors.append("MISSING_BACKGROUND_PARAGRAPHS: intro_pack.json requires at least 1 background paragraph.")

    groups = pack.get("taxonomy_groups") or []
    if len(readable_lits) >= 3 and len(groups) < 2:
        errors.append(f"INSUFFICIENT_TAXONOMY_GROUPS: got {len(groups)}, need >= 2 for {len(readable_lits)} readable papers.")
    for grp in groups:
        gid = grp.get("group_id", "ROUTE-?")
        for lid in grp.get("lit_ids") or []:
            if lid not in lit_by_id or not lit_by_id[lid].get("readable", True):
                errors.append(f"INVALID_LIT_ID_IN_GROUP:{gid}: '{lid}' is not a readable literature entry.")

    gaps = pack.get("research_gaps") or []
    if not gaps:
        errors.append("MISSING_RESEARCH_GAPS: intro_pack.json must include at least 1 research_gaps entry.")
    for gap in gaps:
        gid = gap.get("gap_id", "GAP-?")
        from_lits = gap.get("derived_from_lit_ids") or []
        if readable_lits and not from_lits and not gap.get("is_author_judgment"):
            errors.append(f"GAP_NOT_DERIVED_FROM_LIT:{gid}: link derived_from_lit_ids or set is_author_judgment=true.")
        for lid in from_lits:
            if lid not in lit_by_id or not lit_by_id[lid].get("readable", True):
                errors.append(f"INVALID_LIT_ID_IN_GAP:{gid}: '{lid}' not readable.")
        for oid in gap.get("addressed_by_own_ids") or []:
            if oid not in own_by_id:
                errors.append(f"INVALID_OWN_ID_IN_GAP:{gid}: '{oid}' not in own_work_facts.")
            elif own_by_id[oid].get("status") == "planned_or_pending":
                errors.append(f"PENDING_OWN_ID_IN_GAP:{gid}: '{oid}' is planned_or_pending.")

    contribs = pack.get("contributions") or []
    has_verified_own = any(f.get("status") == "verified_fact" for f in catalog.get("own_work_facts", []))
    if not contribs:
        errors.append("MISSING_CONTRIBUTIONS: intro_pack.json must include at least 1 verifiable contribution.")
    for c in contribs:
        cid = c.get("contrib_id", "C?")
        g_oids = c.get("grounded_own_ids") or []
        if has_verified_own and not g_oids:
            errors.append(f"MISSING_OWN_ID_IN_CONTRIB:{cid}: every contribution must bind to at least 1 verified OWN-xxx when verified own_work_facts exist.")
        for oid in g_oids:
            fact = own_by_id.get(oid)
            if fact is None:
                errors.append(f"INVALID_OWN_ID_IN_CONTRIB:{cid}: '{oid}' not in own_work_facts.")
            elif fact.get("status") == "planned_or_pending":
                errors.append(f"PENDING_WORK_IN_CONTRIBUTION:{cid}: '{oid}' is planned_or_pending and must NOT be claimed as completed.")

    return errors


def compile_markdown_and_latex(
    pack: dict[str, Any],
    catalog: dict[str, Any],
    reg: CitationRegistry,
) -> tuple[str, str | None, dict[str, Any]]:
    lang = (pack.get("language") or "en").lower()
    is_zh = lang.startswith("zh")
    output_format = (pack.get("output_format") or "md").lower()
    want_tex = output_format in {"tex", "both"}

    title = pack.get("title") or ("引言与相关工作" if is_zh else "Introduction and Related Work")
    bg_paras = pack.get("background_paragraphs") or []
    groups = pack.get("taxonomy_groups") or []
    takeaway = (pack.get("comparison_takeaway") or "").strip()
    gaps = pack.get("research_gaps") or []
    contribs = pack.get("contributions") or []
    boundaries_note = (pack.get("planned_or_boundaries_note") or "").strip()
    org_note = (pack.get("paper_organization") or "").strip()

    # Determine comparison matrix axes
    raw_axes = list(pack.get("comparison_axes") or [])
    if not raw_axes:
        for grp in groups:
            for d in grp.get("comparison_dimensions") or []:
                if d not in raw_axes:
                    raw_axes.append(d)
    axes = [a for a in raw_axes if a.lower() not in {"shared limitations", "shared_limitations", "共同局限", "route", "representative works"}]

    # Headings
    h_intro = "## 1. 引言与研究背景" if is_zh else "## 1. Introduction"
    h_rw = "## 2. 相关工作（按技术路线分组比较）" if is_zh else "## 2. Related Work"
    h_matrix = "### 2.0 跨路线横向对比矩阵" if is_zh else "### Comparative Taxonomy Matrix"
    h_gap = "## 3. 研究空白推导" if is_zh else "## 3. Research Gaps and Motivation"
    h_contrib = "## 4. 本文主要贡献" if is_zh else "## 4. Main Contributions"
    h_bounds = "## 5. 适用边界与未开展计划说明" if is_zh else "## 5. Scope Boundaries and Excluded Planned Work"
    h_refs = "## References" if not is_zh else "## 参考文献"

    md: list[str] = [f"# {title}", "", h_intro, ""]
    for p in bg_paras:
        md.append(reg.rewrite_prose(str(p).strip(), latex_mode=False))
        md.append("")

    md.extend([h_rw, ""])
    for idx, grp in enumerate(groups, start=1):
        gname = grp.get("group_name") or grp.get("group_id") or f"Route {idx}"
        md.append(f"### 2.{idx} {gname}")
        md.append("")
        synth = (grp.get("synthesis_paragraph") or "").strip()
        if synth:
            md.append(reg.rewrite_prose(synth, latex_mode=False))
            md.append("")
        elif grp.get("lit_ids"):
            cstr = reg.format_ids(grp["lit_ids"], latex_mode=False)
            lim = grp.get("shared_limitations") or ""
            md.append(f"Representative works {cstr} share the following limitation: {lim}")
            md.append("")

    # 2D Comparison Matrix Table
    if groups:
        md.append(h_matrix)
        md.append("")
        col_route = "技术路线" if is_zh else "Technical Route"
        col_refs = "代表文献" if is_zh else "Representative Works"
        col_lim = "共同局限与适用边界" if is_zh else "Shared Limitations"
        header_cols = [col_route, col_refs, *axes, col_lim]
        md.append("| " + " | ".join(header_cols) + " |")
        md.append("| " + " | ".join(["---"] * len(header_cols)) + " |")
        for grp in groups:
            gname = str(grp.get("group_name") or grp.get("group_id") or "")
            lids = grp.get("lit_ids") or []
            ref_cell = reg.format_ids(lids, latex_mode=False) if lids else "-"
            dcells = grp.get("dimension_cells") or {}
            row_vals = [gname, ref_cell]
            for ax in axes:
                val = str(dcells.get(ax) or "—").replace("|", "/")
                row_vals.append(reg.rewrite_prose(val, latex_mode=False))
            lim_val = str(grp.get("shared_limitations") or "—").replace("|", "/")
            row_vals.append(reg.rewrite_prose(lim_val, latex_mode=False))
            md.append("| " + " | ".join(row_vals) + " |")
        md.append("")
        if takeaway:
            md.append(reg.rewrite_prose(takeaway, latex_mode=False))
            md.append("")

    # Research Gaps
    md.extend([h_gap, ""])
    for gap in gaps:
        gid = gap.get("gap_id") or "GAP"
        stmt = reg.rewrite_prose(str(gap.get("statement") or "").strip(), latex_mode=False)
        prose = reg.rewrite_prose(str(gap.get("derivation_prose") or "").strip(), latex_mode=False)
        from_lits = gap.get("derived_from_lit_ids") or []
        cite_str = reg.format_ids(from_lits, latex_mode=False) if from_lits else ("[作者判断]" if is_zh else "[Author Judgment]")
        tag_suffix = (" [作者判断]" if is_zh else " [Author Judgment]") if gap.get("is_author_judgment") else ""
        if prose:
            md.append(f"**{gid} ({stmt})**{tag_suffix}: {prose}")
        else:
            md.append(f"**{gid}**{tag_suffix}: {stmt} ({cite_str}).")
        md.append("")

    # Main Contributions
    md.extend([h_contrib, ""])
    has_verified_own = any(f.get("status") == "verified_fact" for f in catalog.get("own_work_facts", []))
    if has_verified_own:
        intro_line = (
            "针对上述研究空白，本文已完成并经实测/分析验证的主要贡献如下："
            if is_zh
            else "To bridge these gaps, the verified contributions of this paper are summarized as follows:"
        )
    else:
        intro_line = (
            "针对上述研究空白，本文当前仅梳理问题边界与待补证据（输入材料中暂无已验证本文实测数据）："
            if is_zh
            else "Given the absence of verified own-work experimental data in the provided inputs, the scoped problem boundaries and preliminary claims are summarized below:"
        )
    md.append(intro_line)
    md.append("")
    for idx, c in enumerate(contribs, start=1):
        claim = reg.rewrite_prose(str(c.get("claim") or "").strip(), latex_mode=False)
        scope = (c.get("scope_boundary") or "").strip()
        if scope and scope.lower() not in claim.lower():
            claim = f"{claim.rstrip('.。')}{'；适用范围：' if is_zh else ' (scope: '}{scope}{'' if is_zh else ')'}{'.' if not is_zh else '。'}"
        md.append(f"- **C{idx}.** {claim}")
    md.append("")

    if boundaries_note:
        md.extend([h_bounds, "", reg.rewrite_prose(boundaries_note, latex_mode=False), ""])
    if org_note:
        md.extend([reg.rewrite_prose(org_note, latex_mode=False), ""])

    # Verified References section (1:1 synchronized with CitationRegistry order)
    if reg.order:
        md.extend([h_refs, ""])
        for lid in reg.order:
            num = reg.num_map[lid]
            item = reg.lit_by_id[lid]
            if reg.style == "numeric":
                md.append(f"[{num}] {format_reference_entry(item)}")
            else:
                md.append(f"- {format_reference_entry(item)}")
        md.append("")

    md_text = "\n".join(md)

    # Optional LaTeX rendering
    tex_text: str | None = None
    if want_tex:
        t: list[str] = [
            f"% Auto-compiled by intro-and-related-work-writer",
            f"\\section{{{tex_escape('引言' if is_zh else 'Introduction')}}}",
            "",
        ]
        for p in bg_paras:
            t.append(tex_escape(reg.rewrite_prose(str(p).strip(), latex_mode=True)))
            t.append("")
        t.append(f"\\section{{{tex_escape('相关工作' if is_zh else 'Related Work')}}}")
        t.append("")
        for grp in groups:
            gname = grp.get("group_name") or grp.get("group_id") or "Route"
            t.append(f"\\subsection{{{tex_escape(str(gname))}}}")
            synth = (grp.get("synthesis_paragraph") or "").strip()
            if synth:
                t.append(tex_escape(reg.rewrite_prose(synth, latex_mode=True)))
                t.append("")
        if groups:
            ncols = 3 + len(axes)
            colspec = "l l " + " ".join(["X"] * (len(axes) + 1))
            t.extend(
                [
                    "\\begin{table*}[htbp]",
                    "  \\centering",
                    f"  \\caption{{{tex_escape('相关工作技术路线横向对比矩阵' if is_zh else 'Comparative taxonomy of prior technical routes.')}}}",
                    "  \\label{tab:related_work_taxonomy}",
                    f"  \\begin{{tabularx}}{{\\textwidth}}{{{colspec}}}",
                    "    \\toprule",
                    "    " + " & ".join(tex_escape(c) for c in ["Route", "Works", *axes, "Shared Limitations"]) + " \\\\",
                    "    \\midrule",
                ]
            )
            for grp in groups:
                lids = grp.get("lit_ids") or []
                rcell = reg.format_ids(lids, latex_mode=True) if lids else "--"
                dcells = grp.get("dimension_cells") or {}
                cells = [
                    tex_escape(str(grp.get("group_name") or "")),
                    rcell,
                    *[tex_escape(reg.rewrite_prose(str(dcells.get(ax) or "--"), latex_mode=True)) for ax in axes],
                    tex_escape(reg.rewrite_prose(str(grp.get("shared_limitations") or "--"), latex_mode=True)),
                ]
                t.append("    " + " & ".join(cells) + " \\\\")
            t.extend(["    \\bottomrule", "  \\end{tabularx}", "\\end{table*}", ""])
            if takeaway:
                t.append(tex_escape(reg.rewrite_prose(takeaway, latex_mode=True)))
                t.append("")
        t.append(f"\\subsection{{{tex_escape('研究空白与本文贡献' if is_zh else 'Research Gaps and Contributions')}}}")
        for gap in gaps:
            prose = str(gap.get("derivation_prose") or gap.get("statement") or "").strip()
            t.append(tex_escape(reg.rewrite_prose(prose, latex_mode=True)))
            t.append("")
        t.append("\\begin{itemize}")
        for c in contribs:
            c_claim = str(c.get("claim") or "").strip()
            c_scope = str(c.get("scope_boundary") or "").strip()
            if c_scope and c_scope.lower() not in c_claim.lower():
                c_claim = f"{c_claim.rstrip('.。')}{'；适用范围：' if is_zh else ' (scope: '}{c_scope}{'' if is_zh else ')'}{'.' if not is_zh else '。'}"
            t.append("  \\item " + tex_escape(reg.rewrite_prose(c_claim, latex_mode=True)))
        t.append("\\end{itemize}")
        if boundaries_note:
            t.append("")
            t.append(tex_escape(reg.rewrite_prose(boundaries_note, latex_mode=True)))
        if org_note:
            t.append("")
            t.append(tex_escape(reg.rewrite_prose(org_note, latex_mode=True)))
        tex_text = "\n".join(t) + "\n"

    # Build canonical argument_blueprint.json
    blueprint = {
        "schema_version": "2.0",
        "language": lang,
        "citation_style": reg.style,
        "taxonomy_groups": [
            {
                "group_id": g.get("group_id", f"ROUTE-{i}"),
                "group_name": g.get("group_name", ""),
                "comparison_dimensions": g.get("comparison_dimensions") or axes,
                "lit_ids": g.get("lit_ids") or [],
                "shared_limitations": g.get("shared_limitations", ""),
            }
            for i, g in enumerate(groups, start=1)
        ],
        "research_gaps": [
            {
                "gap_id": g.get("gap_id", f"GAP-{i:02d}"),
                "statement": g.get("statement", ""),
                "derived_from_lit_ids": g.get("derived_from_lit_ids") or [],
                "is_author_judgment": bool(g.get("is_author_judgment", False)),
                "addressed_by_own_ids": g.get("addressed_by_own_ids") or [],
            }
            for i, g in enumerate(gaps, start=1)
        ],
        "contributions": [
            {
                "contrib_id": c.get("contrib_id", f"C{i}"),
                "claim": c.get("claim", ""),
                "grounded_own_ids": c.get("grounded_own_ids") or [],
                "figure_or_table_refs": c.get("figure_or_table_refs") or [],
                "scope_boundary": c.get("scope_boundary", ""),
            }
            for i, c in enumerate(contribs, start=1)
        ],
        "citation_numbering_map": [
            {
                "number": reg.num_map[lid],
                "lit_id": lid,
                "cite_key": reg.lit_by_id[lid]["cite_key"],
                "title": reg.lit_by_id[lid].get("title", ""),
                "year": reg.lit_by_id[lid].get("year", ""),
                "source_file": reg.lit_by_id[lid].get("source_file", ""),
                "locator": reg.lit_by_id[lid].get("locator", ""),
            }
            for lid in reg.order
        ],
    }
    return md_text, tex_text, blueprint


def render_traceability_map(
    blueprint: dict[str, Any],
    catalog: dict[str, Any],
    reg: CitationRegistry,
) -> str:
    own_by_id = {f["id"]: f for f in catalog.get("own_work_facts", [])}
    lit_by_id = {x["lit_id"]: x for x in catalog.get("literature_corpus", [])}

    lines = [
        "# Evidence & Traceability Map（论断—来源—边界 1:1 核查表）",
        "",
        "## 1. Contribution ↔ Verified Own-Work Fact (`OWN-xxx`) Mapping",
        "",
        "| ID | Contribution Claim | Grounded `OWN-xxx` | Source Locator & Status | Figures / Tables | Scope Boundary |",
        "|---|---|---|---|---|---|",
    ]
    for c in blueprint.get("contributions") or []:
        oids = c.get("grounded_own_ids") or []
        locs = [
            f"`{oid}` ({own_by_id[oid]['source_file']}:{own_by_id[oid]['locator']}, `{own_by_id[oid]['status']}`)"
            if oid in own_by_id
            else f"`{oid}` (MISSING)"
            for oid in oids
        ]
        figs = ", ".join(c.get("figure_or_table_refs") or []) or "—"
        claim_clean = str(c.get("claim", "")).replace("|", "/")
        scope_clean = str(c.get("scope_boundary", "") or "—").replace("|", "/")
        lines.append(
            f"| `{c.get('contrib_id')}` | {claim_clean} | {', '.join(oids) or '—'} | {'; '.join(locs) or '—'} | {figs} | {scope_clean} |"
        )

    lines.extend(
        [
            "",
            "## 2. Research Gap Derivation Chain (`LIT-xxx` → `GAP-xx` → `OWN-xxx`)",
            "",
            "| Gap ID | Research Gap Statement | Derived From (`LIT-xxx` / `[n]`) | Author Judgment? | Addressed By (`OWN-xxx`) |",
            "|---|---|---|---|---|",
        ]
    )
    for g in blueprint.get("research_gaps") or []:
        lits = [
            f"`{lid}` ([{reg.num_map[lid]}])" if lid in reg.num_map else f"`{lid}`"
            for lid in (g.get("derived_from_lit_ids") or [])
        ]
        owns = ", ".join(f"`{o}`" for o in (g.get("addressed_by_own_ids") or [])) or "—"
        stmt = str(g.get("statement", "")).replace("|", "/")
        lines.append(
            f"| `{g.get('gap_id')}` | {stmt} | {', '.join(lits) or '—'} | `{g.get('is_author_judgment', False)}` | {owns} |"
        )

    lines.extend(
        [
            "",
            "## 3. Verified Citation Registry (`[n]` ↔ `LIT-xxx` ↔ Source File)",
            "",
            "| Ref # | `LIT-xxx` | `cite_key` | Year | First Author | Source File & Locator |",
            "|---|---|---|---|---|---|",
        ]
    )
    for lid in reg.order:
        it = lit_by_id[lid]
        lines.append(
            f"| `[{reg.num_map[lid]}]` | `{lid}` | `{it.get('cite_key')}` | {it.get('year') or 'n.d.'} | "
            f"{extract_first_author_surname(it.get('authors', '')).title() or '—'} | `{it.get('source_file')}:{it.get('locator')}` |"
        )

    pending = [f for f in catalog.get("own_work_facts", []) if f.get("status") != "verified_fact"]
    gaps = catalog.get("material_gaps") or []
    lines.extend(["", "## 4. Excluded Planned/Pending Items & Material Gaps", ""])
    if pending:
        for f in pending:
            lines.append(f"- **Excluded Pending `{f['id']}`** (`{f['source_file']}:{f['locator']}`): {f['statement']}")
    else:
        lines.append("- No pending/planned own-work items detected.")
    for mg in gaps:
        lines.append(f"- **Material Gap `{mg['gap_id']}`** [{mg.get('severity', 'low').upper()} · `{mg.get('category')}`]: {mg.get('detail')}")

    return "\n".join(lines) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(description="Compile compact intro_pack.json, verify four pillars, and finalize Harbor outputs.")
    parser.add_argument("--catalog", required=True, help="Path to material_catalog.json.")
    parser.add_argument("--pack", required=True, help="Path to compact intro_pack.json.")
    parser.add_argument("--finalize-dir", required=True, help="Output directory (e.g. /app/output).")
    parser.add_argument("--out-draft", default=None, help="Optional custom output path for main Markdown draft.")
    parser.add_argument("--case-json", default=None, help="Optional /input/case.json for Harbor result.json.")
    parser.add_argument("--overrides-json", default=None, help="Optional JSON overrides for custom output_contract fields in result.json.")
    parser.add_argument("--strict", action="store_true", help="Exit with code 2 when any error exists.")
    args = parser.parse_args()

    cat_path = Path(args.catalog).resolve()
    pack_path = Path(args.pack).resolve()
    out_dir = Path(args.finalize_dir).resolve()
    draft_md_path = Path(args.out_draft).resolve() if args.out_draft else (out_dir / "intro_and_related_work.md")

    preflight_errors: list[str] = []
    catalog: dict[str, Any] | None = None
    pack: dict[str, Any] | None = None
    case_data_obj: dict[str, Any] | None = None
    overrides_obj: dict[str, Any] | None = None

    try:
        catalog = load_strict_json_object(args.catalog, label="catalog")
    except ValueError as exc:
        preflight_errors.append(f"[catalog_json_invalid] {exc}")
    try:
        pack = load_strict_json_object(args.pack, label="pack")
    except ValueError as exc:
        preflight_errors.append(f"[pack_json_invalid] {exc}")
    if args.case_json:
        try:
            case_data_obj = load_strict_json_object(args.case_json, label="case-json")
            if extract_case_id(case_data_obj) is None:
                preflight_errors.append(
                    f"[case_json_missing_id] Explicit --case-json '{args.case_json}' lacks a non-empty 'case_id' (or 'id')."
                )
        except ValueError as exc:
            preflight_errors.append(f"[case_json_invalid] {exc}")
    if args.overrides_json:
        try:
            overrides_obj = load_strict_json_object(args.overrides_json, label="overrides-json")
        except ValueError as exc:
            preflight_errors.append(f"[overrides_json_invalid] {exc}")

    # Unified input-vs-output and output-vs-output collision preflight across ALL planned outputs
    input_paths: set[Path] = {cat_path, pack_path}
    if args.case_json:
        input_paths.add(Path(args.case_json).resolve())
    if args.overrides_json:
        input_paths.add(Path(args.overrides_json).resolve())

    want_tex = ((pack.get("output_format") or "md").lower() in {"tex", "both"}) if pack else False
    out_cat_path = (out_dir / "material_catalog.json").resolve()
    fixed_outputs: list[Path] = [
        (out_dir / "argument_blueprint.json").resolve(),
        (out_dir / "evidence_traceability_map.md").resolve(),
        (out_dir / "intro_audit.json").resolve(),
        (out_dir / "intro_audit.md").resolve(),
        (out_dir / "result.json").resolve(),
    ]
    if want_tex:
        fixed_outputs.extend([
            (out_dir / "intro_and_related_work.tex").resolve(),
            (out_dir / "references.bib").resolve(),
        ])

    if draft_md_path in input_paths or draft_md_path in set(fixed_outputs) or draft_md_path == out_cat_path:
        preflight_errors.append(
            f"[out_draft_path_conflict] --out-draft '{draft_md_path.as_posix()}' collides with an input file or reserved output artifact."
        )
    for fout in fixed_outputs:
        if fout in input_paths:
            preflight_errors.append(
                f"[output_input_path_conflict] Planned output '{fout.as_posix()}' collides with an input file."
            )
    if out_cat_path != cat_path and out_cat_path in (input_paths - {cat_path}):
        preflight_errors.append(
            f"[output_input_path_conflict] Planned output '{out_cat_path.as_posix()}' collides with an input file."
        )

    if preflight_errors or catalog is None or pack is None:
        print(
            json.dumps(
                {
                    "status": "error",
                    "strict_pass": False,
                    "contract_valid": False,
                    "error_count": len(preflight_errors),
                    "blocking_errors": preflight_errors,
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        return 2

    out_dir.mkdir(parents=True, exist_ok=True)
    written_paths: list[Path] = []

    pack_errors = validate_pack_semantics(pack, catalog)
    lit_by_id = {x["lit_id"]: x for x in catalog.get("literature_corpus", [])}
    style = (pack.get("citation_style") or "numeric").lower()
    reg = CitationRegistry(lit_by_id, style=style)

    md_text, tex_text, blueprint = compile_markdown_and_latex(pack, catalog, reg)
    pack_errors = list(dict.fromkeys(pack_errors + reg.errors))

    draft_md_path.parent.mkdir(parents=True, exist_ok=True)
    draft_md_path.write_text(md_text, encoding="utf-8")
    written_paths.append(draft_md_path)

    tex_out_path: Path | None = None
    bib_out_path: Path | None = None
    if tex_text is not None:
        tex_out_path = out_dir / "intro_and_related_work.tex"
        tex_out_path.write_text(tex_text, encoding="utf-8")
        written_paths.append(tex_out_path)
        if reg.order:
            bib_out_path = out_dir / "references.bib"
            bib_out_path.write_text(
                "\n\n".join(format_bibtex_entry(lit_by_id[lid]) for lid in reg.order) + "\n",
                encoding="utf-8",
            )
            written_paths.append(bib_out_path)

    bp_out_path = out_dir / "argument_blueprint.json"
    bp_out_path.write_text(json.dumps(blueprint, ensure_ascii=False, indent=2), encoding="utf-8")
    written_paths.append(bp_out_path)

    out_cat_path = out_dir / "material_catalog.json"
    if out_cat_path.resolve() != cat_path:
        shutil.copy2(cat_path, out_cat_path)
    written_paths.append(out_cat_path)

    trace_md_path = out_dir / "evidence_traceability_map.md"
    trace_md_path.write_text(render_traceability_map(blueprint, catalog, reg), encoding="utf-8")
    written_paths.append(trace_md_path)

    # Run deterministic four-pillar verifier on compiled draft
    audit_report = run_verification(draft_text=md_text, catalog=catalog, blueprint=blueprint)
    for perr in pack_errors:
        audit_report["issues"].insert(
            0,
            {
                "pillar": "对得上",
                "code": "pack_semantic_validation_error",
                "severity": "error",
                "locator": "intro_pack.json",
                "message": perr,
                "suggestion": "Fix invalid LIT-xxx / pending OWN-xxx reference in intro_pack.json.",
            },
        )
    if pack_errors:
        audit_report["error_count"] = sum(1 for i in audit_report["issues"] if i["severity"] == "error")
        audit_report["pillar_status"]["对得上"] = False
        audit_report["status"] = "needs_revision"

    audit_json_path = out_dir / "intro_audit.json"
    audit_md_path = out_dir / "intro_audit.md"
    audit_json_path.write_text(json.dumps(audit_report, ensure_ascii=False, indent=2), encoding="utf-8")
    audit_md_path.write_text(render_audit_markdown(audit_report, draft_md_path.as_posix()), encoding="utf-8")
    written_paths.extend([audit_json_path, audit_md_path])

    primary_draft_path = tex_out_path if ((pack.get("output_format") or "md").lower() == "tex" and tex_out_path) else draft_md_path
    result_path = out_dir / "result.json"
    res_meta = assemble_result_json(
        case_json_path=args.case_json,
        catalog_path=out_cat_path.as_posix(),
        blueprint_path=bp_out_path.as_posix(),
        audit_path=audit_json_path.as_posix(),
        draft_path_str=primary_draft_path.as_posix(),
        audit_md_path=audit_md_path.as_posix(),
        traceability_md_path=trace_md_path.as_posix(),
        tex_path_str=tex_out_path.as_posix() if tex_out_path else None,
        bib_path_str=bib_out_path.as_posix() if bib_out_path else None,
        overrides_json_path=args.overrides_json,
        out_path=result_path.as_posix(),
        case_data_obj=case_data_obj,
        overrides_obj=overrides_obj,
    )
    written_paths.append(result_path)

    blocking_errors = [
        f"[{i['pillar']}:{i['code']}] @ {i['locator']} - {i['message']}"
        for i in audit_report["issues"]
        if i["severity"] == "error"
    ]
    strict_pass = audit_report["error_count"] == 0 and bool(res_meta.get("contract_valid", True))

    output_files: list[str] = []
    for p in written_paths:
        try:
            rel = p.resolve().relative_to(out_dir).as_posix()
        except ValueError:
            rel = p.resolve().as_posix()
        if rel not in output_files:
            output_files.append(rel)
    print(
        json.dumps(
            {
                "status": audit_report["status"],
                "strict_pass": strict_pass,
                "contract_valid": res_meta.get("contract_valid", True),
                "honest_status": res_meta["honest_status"],
                "error_count": audit_report["error_count"],
                "warning_count": audit_report["warning_count"],
                "pillar_status": audit_report["pillar_status"],
                "cited_literature": res_meta["cited_literature"],
                "unmapped_output_contract_fields": res_meta.get("unmapped_output_contract_fields", []),
                "invalid_output_contract_fields": res_meta.get("invalid_output_contract_fields", []),
                "blocking_errors": blocking_errors[:20],
                "output_files": sorted(output_files),
                "out_result": result_path.as_posix(),
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    if args.strict and not strict_pass:
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
