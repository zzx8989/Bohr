#!/usr/bin/env python3
"""Multi-file LaTeX project AST/topology static analyzer and TeX .log/.blg root-cause parser.

Works completely offline with Python 3.9+ standard library (even when no TeX distribution
is installed) while seamlessly ingesting real `pdflatex`/`xelatex`/`bibtex`/`biber` logs
when available. Pinpoints `file:line`, root cause, cascade relationships, and concrete fixes.
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import sys
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any


STANDARD_CLASSES: frozenset[str] = frozenset(
    {
        "article",
        "report",
        "book",
        "letter",
        "slides",
        "minimal",
        "proc",
        "beamer",
        "standalone",
        "subfiles",
        "extarticle",
        "extreport",
        "ctexart",
        "ctexrep",
        "ctexbook",
        "ctexbeamer",
        "IEEEtran",
        "acmart",
        "llncs",
        "elsarticle",
        "revtex4-2",
        "revtex4-1",
        "svjour3",
        "achemso",
        "memoir",
        "scrartcl",
        "scrreprt",
        "scrbook",
    }
)

VERBATIM_ENVS: frozenset[str] = frozenset(
    {
        "verbatim",
        "verbatim*",
        "lstlisting",
        "minted",
        "comment",
        "filecontents",
        "filecontents*",
    }
)

MATH_ENVS: frozenset[str] = frozenset(
    {
        "equation",
        "equation*",
        "align",
        "align*",
        "aligned",
        "gather",
        "gather*",
        "gathered",
        "multline",
        "multline*",
        "flalign",
        "flalign*",
        "alignat",
        "alignat*",
        "eqnarray",
        "eqnarray*",
        "math",
        "displaymath",
        "cases",
        "dcases",
        "matrix",
        "pmatrix",
        "bmatrix",
        "Bmatrix",
        "vmatrix",
        "Vmatrix",
        "smallmatrix",
        "array",
        "split",
    }
)

TABULAR_ENVS: frozenset[str] = frozenset(
    {"tabular", "tabular*", "tabularx", "longtable"}
)

AMPERSAND_LEGAL_ENVS: frozenset[str] = TABULAR_ENVS | MATH_ENVS | frozenset(
    {"tabu", "longtabu", "tblr", "longtblr", "tikzcd"}
)

PACKAGES_MUST_PRECEDE_HYPERREF: frozenset[str] = frozenset(
    {
        "amsmath",
        "amssymb",
        "amsthm",
        "mathtools",
        "algorithm",
        "algpseudocode",
        "algorithmic",
        "float",
        "cite",
        "natbib",
        "caption",
        "subcaption",
        "subfig",
        "setspace",
        "geometry",
        "footnote",
        "listings",
        "booktabs",
        "tabularx",
        "longtable",
        "multirow",
        "graphicx",
        "xcolor",
    }
)

PACKAGES_ALLOWED_AFTER_HYPERREF: frozenset[str] = frozenset(
    {
        "cleveref",
        "glossaries",
        "glossaries-extra",
        "hypcap",
        "bookmark",
        "autonum",
        "thmtools",
        "uri",
    }
)

MATH_ONLY_MACROS_RE = re.compile(
    r"\\(?:alpha|beta|gamma|delta|epsilon|varepsilon|zeta|eta|theta|vartheta|"
    r"iota|kappa|lambda|mu|nu|xi|pi|rho|sigma|tau|upsilon|phi|varphi|chi|psi|omega|"
    r"Gamma|Delta|Theta|Lambda|Xi|Pi|Sigma|Upsilon|Phi|Psi|Omega|"
    r"frac|dfrac|tfrac|sqrt|sum|prod|int|oint|partial|nabla|infty|"
    r"leq|geq|neq|approx|equiv|sim|simeq|propto|pm|mp|times|cdot|div|"
    r"rightarrow|leftarrow|Rightarrow|Leftarrow|leftrightarrow|Leftrightarrow|"
    r"mathcal|mathbb|mathfrak|mathbf|mathrm|boldsymbol|hat|tilde|vec|bar|dot)\b"
)

IDENTIFIER_CMD_RE = re.compile(
    r"\\(?:label|ref|eqref|pageref|autoref|cref|Cref|nameref|"
    r"cite[a-zA-Z*]*|parencite|textcite|autocite|nocite|"
    r"url|nolinkurl|path|input|include|subfile|"
    r"bibliography|addbibresource|bibliographystyle|"
    r"usepackage|RequirePackage|documentclass|definecolor|color)"
    r"(?:\s*\[[^\]]*\])*\s*\{[^}]*\}"
)

INCLUDEGRAPHICS_MASK_RE = re.compile(
    r"\\includegraphics(?:\s*\[[^\]]*\])*\s*\{[^}]*\}"
)

HREF_FIRST_ARG_RE = re.compile(r"(\\href\s*)\{[^}]*\}")
VERB_INLINE_RE = re.compile(r"\\verb\*?([^a-zA-Z0-9\s]).*?\1")
CJK_CHAR_RE = re.compile(r"[\u4e00-\u9fff]")


@dataclass
class DiagnosticIssue:
    severity: str  # "error" | "warning" | "info"
    source: str  # "static_ast" | "bib_parser" | "tex_log" | "bibtex_log" | "fact_check"
    category: str  # "structure" | "math" | "table" | "package" | "reference" | "bibliography" | "template" | "compile_log" | "fact_alignment"
    code: str
    file: str
    line: int
    message: str
    root_cause: str
    fix_suggestion: str
    snippet: str = ""
    is_cascaded_derivative: bool = False
    cascaded_from_line: int | None = None


def strip_latex_comment(line: str) -> str:
    """Remove unescaped LaTeX `%` comments while keeping escaped `\\%`."""
    idx = 0
    n = len(line)
    while idx < n:
        if line[idx] == "%":
            backslashes = 0
            k = idx - 1
            while k >= 0 and line[k] == "\\":
                backslashes += 1
                k -= 1
            if backslashes % 2 == 0:
                return line[:idx]
        idx += 1
    return line


def mask_same_length(text: str, pattern: re.Pattern[str]) -> str:
    def _repl(match: re.Match[str]) -> str:
        if match.lastindex and match.lastindex >= 1:
            prefix = match.group(1)
            rest_len = len(match.group(0)) - len(prefix)
            return prefix + "{" + (" " * max(0, rest_len - 2)) + "}"
        return " " * len(match.group(0))

    return pattern.sub(_repl, text)


def mask_non_prose_identifiers(line: str) -> str:
    """Mask identifier arguments (\\label, \\ref, \\cite, \\url, \\includegraphics, etc.) with spaces."""
    masked = VERB_INLINE_RE.sub(lambda m: " " * len(m.group(0)), line)
    masked = IDENTIFIER_CMD_RE.sub(lambda m: " " * len(m.group(0)), masked)
    masked = INCLUDEGRAPHICS_MASK_RE.sub(lambda m: " " * len(m.group(0)), masked)
    masked = HREF_FIRST_ARG_RE.sub(
        lambda m: m.group(1) + "{" + (" " * max(0, len(m.group(0)) - len(m.group(1)) - 2)) + "}",
        masked,
    )
    return masked


def extract_balanced_group(
    text: str, start_idx: int, open_ch: str = "{", close_ch: str = "}"
) -> tuple[str | None, int]:
    """Extract content inside balanced delimiters starting at or after `start_idx`."""
    n = len(text)
    idx = start_idx
    while idx < n and text[idx].isspace():
        idx += 1
    if idx >= n or text[idx] != open_ch:
        return None, start_idx
    depth = 0
    cur = idx
    while cur < n:
        ch = text[cur]
        if ch == "\\":
            cur += 2
            continue
        if ch == open_ch:
            depth += 1
        elif ch == close_ch:
            depth -= 1
            if depth == 0:
                return text[idx + 1 : cur], cur + 1
        cur += 1
    return None, start_idx


def skip_optional_bracket(text: str, start_idx: int) -> int:
    n = len(text)
    idx = start_idx
    while idx < n and text[idx].isspace():
        idx += 1
    if idx < n and text[idx] == "[":
        _, next_idx = extract_balanced_group(text, idx, "[", "]")
        if next_idx > idx:
            return next_idx
    return idx


def count_latex_colspec_columns(colspec: str) -> int:
    """Count effective columns declared in a LaTeX tabular/tabularx/longtable column specification."""
    cols = 0
    idx = 0
    n = len(colspec)
    while idx < n:
        ch = colspec[idx]
        if ch.isspace() or ch == "|":
            idx += 1
            continue
        if ch == "*":
            # *{num}{subspec}
            num_str, next_idx = extract_balanced_group(colspec, idx + 1, "{", "}")
            if num_str is not None:
                sub_str, after_sub = extract_balanced_group(colspec, next_idx, "{", "}")
                if sub_str is not None:
                    try:
                        repeat = int(num_str.strip())
                    except ValueError:
                        repeat = 1
                    cols += repeat * count_latex_colspec_columns(sub_str)
                    idx = after_sub
                    continue
            idx += 1
            continue
        if ch in {"@", "!", ">", "<"}:
            _, next_idx = extract_balanced_group(colspec, idx + 1, "{", "}")
            idx = next_idx if next_idx > idx + 1 else idx + 1
            continue
        if ch in {"p", "m", "b"}:
            cols += 1
            _, next_idx = extract_balanced_group(colspec, idx + 1, "{", "}")
            idx = next_idx if next_idx > idx + 1 else idx + 1
            continue
        if ch in {"w", "W"}:
            cols += 1
            _, next1 = extract_balanced_group(colspec, idx + 1, "{", "}")
            _, next2 = extract_balanced_group(colspec, next1, "{", "}")
            idx = next2 if next2 > idx + 1 else idx + 1
            continue
        if ch in {"l", "c", "r", "X", "S", "N"}:
            cols += 1
            idx += 1
            if ch == "S":
                idx = skip_optional_bracket(colspec, idx)
            continue
        if ch == "{":
            _, next_idx = extract_balanced_group(colspec, idx, "{", "}")
            idx = next_idx if next_idx > idx else idx + 1
            continue
        idx += 1
    return cols


def find_main_tex(project_dir: Path, explicit_main: Path | None = None) -> Path | None:
    if explicit_main is not None:
        return explicit_main if explicit_main.exists() else None
    candidates: list[Path] = []
    for tex_file in sorted(project_dir.rglob("*.tex")):
        try:
            content = tex_file.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        stripped = "\n".join(strip_latex_comment(ln) for ln in content.splitlines())
        if re.search(r"\\documentclass(?:\s*\[[^\]]*\])?\s*\{[^}]+\}", stripped):
            candidates.append(tex_file)
    if not candidates:
        all_tex = sorted(project_dir.glob("*.tex"))
        return all_tex[0] if all_tex else None
    for preferred in ("main.tex", "paper.tex", "manuscript.tex", "article.tex"):
        for cand in candidates:
            if cand.name.lower() == preferred:
                return cand
    return candidates[0]


def check_kpsewhich(filename: str) -> bool | None:
    kpse = shutil.which("kpsewhich")
    if not kpse:
        return None
    try:
        proc = subprocess.run(
            [kpse, filename],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=5.0,
            check=False,
        )
        return proc.returncode == 0 and bool(proc.stdout.strip())
    except (OSError, subprocess.SubprocessError):
        return None


def parse_bib_file(bib_path: Path, rel_name: str) -> tuple[set[str], list[DiagnosticIssue]]:
    """Parse `.bib` keys and detect missing commas, duplicate keys, unbalanced braces, or missing fields."""
    issues: list[DiagnosticIssue] = []
    keys: set[str] = set()
    try:
        raw_text = bib_path.read_text(encoding="utf-8", errors="replace")
    except OSError as exc:
        issues.append(
            DiagnosticIssue(
                severity="error",
                source="bib_parser",
                category="bibliography",
                code="BIB_READ_ERROR",
                file=rel_name,
                line=1,
                message=f"Failed to read bibliography file: {exc}",
                root_cause="Bibliography file is unreadable or inaccessible.",
                fix_suggestion="Ensure the .bib file exists and is UTF-8 encoded.",
            )
        )
        return keys, issues

    lines = raw_text.splitlines()
    brace_depth = 0
    in_entry = False
    entry_type = ""
    entry_key = ""
    entry_start_line = 1
    entry_fields: set[str] = set()
    prev_field_complete_no_comma: tuple[int, str] | None = None

    entry_header_re = re.compile(r"^\s*@([a-zA-Z]+)\s*\{\s*([^,\s{}]*)\s*(,?)(.*)$")
    field_start_re = re.compile(r"^\s*([a-zA-Z_][a-zA-Z0-9_-]*)\s*=\s*(.*)$")

    for lineno, raw_line in enumerate(lines, start=1):
        line = raw_line.strip()
        if not line or line.startswith("%"):
            continue

        if brace_depth == 0 and line.startswith("@"):
            m = entry_header_re.match(raw_line)
            if m:
                etype = m.group(1).lower()
                ekey = m.group(2).strip()
                comma = m.group(3)
                if etype not in {"comment", "string", "preamble"}:
                    in_entry = True
                    entry_type = etype
                    entry_key = ekey
                    entry_start_line = lineno
                    entry_fields = set()
                    prev_field_complete_no_comma = None
                    if not ekey:
                        issues.append(
                            DiagnosticIssue(
                                severity="error",
                                source="bib_parser",
                                category="bibliography",
                                code="BIB_MISSING_ENTRY_KEY",
                                file=rel_name,
                                line=lineno,
                                message=f"BibTeX @{etype} entry is missing a citation key.",
                                root_cause="No citation identifier follows `@type{`.",
                                fix_suggestion=f"Provide a unique key and comma, e.g. `@{etype}{{author2024key,`.",
                                snippet=raw_line.strip(),
                            )
                        )
                    else:
                        if ekey in keys:
                            issues.append(
                                DiagnosticIssue(
                                    severity="warning",
                                    source="bib_parser",
                                    category="bibliography",
                                    code="BIB_DUPLICATE_KEY",
                                    file=rel_name,
                                    line=lineno,
                                    message=f"Duplicate BibTeX entry key `{ekey}`.",
                                    root_cause="Multiple BibTeX entries share the same key; BibTeX ignores duplicates.",
                                    fix_suggestion=f"Rename or deduplicate `{ekey}` in `{rel_name}`.",
                                    snippet=raw_line.strip(),
                                )
                            )
                        keys.add(ekey)
                        if comma != ",":
                            issues.append(
                                DiagnosticIssue(
                                    severity="error",
                                    source="bib_parser",
                                    category="bibliography",
                                    code="BIB_SYNTAX_MISSING_COMMA",
                                    file=rel_name,
                                    line=lineno,
                                    message=f"Missing trailing comma after BibTeX key `{ekey}`.",
                                    root_cause="BibTeX requires a comma separating the entry key from the first field.",
                                    fix_suggestion=f"Add `,` immediately after `{ekey}` on line {lineno}.",
                                    snippet=raw_line.strip(),
                                )
                            )
        elif in_entry and brace_depth == 1:
            fm = field_start_re.match(raw_line)
            if fm:
                fname = fm.group(1).lower()
                entry_fields.add(fname)
                if prev_field_complete_no_comma is not None:
                    prev_ln, prev_txt = prev_field_complete_no_comma
                    issues.append(
                        DiagnosticIssue(
                            severity="error",
                            source="bib_parser",
                            category="bibliography",
                            code="BIB_SYNTAX_MISSING_COMMA",
                            file=rel_name,
                            line=prev_ln,
                            message=f"Missing comma at end of BibTeX field before `{fname}` (entry `{entry_key}`).",
                            root_cause="Two consecutive BibTeX `field = value` assignments lack a separating comma.",
                            fix_suggestion=f"Append `,` to line {prev_ln} in `{rel_name}`.",
                            snippet=prev_txt,
                        )
                    )
                prev_field_complete_no_comma = None

        # Update brace depth across line
        idx = 0
        while idx < len(raw_line):
            ch = raw_line[idx]
            if ch == "\\":
                idx += 2
                continue
            if ch == "{":
                brace_depth += 1
            elif ch == "}":
                brace_depth -= 1
                if brace_depth < 0:
                    issues.append(
                        DiagnosticIssue(
                            severity="error",
                            source="bib_parser",
                            category="bibliography",
                            code="BIB_UNBALANCED_BRACES",
                            file=rel_name,
                            line=lineno,
                            message="Extra closing brace `}` in BibTeX file.",
                            root_cause="More `}` than `{` encountered while parsing `.bib` entries.",
                            fix_suggestion="Remove the stray `}` or close the preceding field properly.",
                            snippet=raw_line.strip(),
                        )
                    )
                    brace_depth = 0
            idx += 1

        if in_entry and brace_depth == 1 and not line.startswith("@"):
            stripped_no_space = line.rstrip()
            if stripped_no_space and not stripped_no_space.endswith(","):
                prev_field_complete_no_comma = (lineno, stripped_no_space)
            else:
                prev_field_complete_no_comma = None

        if in_entry and brace_depth == 0:
            required_checks = []
            if "title" not in entry_fields:
                required_checks.append("title")
            if entry_type in {"article", "inproceedings", "book", "phdthesis", "mastersthesis"}:
                if "author" not in entry_fields and "editor" not in entry_fields:
                    required_checks.append("author")
                if "year" not in entry_fields and "date" not in entry_fields:
                    required_checks.append("year")
            if required_checks and entry_key:
                issues.append(
                    DiagnosticIssue(
                        severity="warning",
                        source="bib_parser",
                        category="bibliography",
                        code="BIB_MISSING_REQUIRED_FIELD",
                        file=rel_name,
                        line=entry_start_line,
                        message=f"BibTeX entry `{entry_key}` (@{entry_type}) is missing recommended field(s): {', '.join(required_checks)}.",
                        root_cause="Incomplete bibliographic metadata causes empty fields in rendered references.",
                        fix_suggestion=f"Populate `{', '.join(required_checks)}` for `{entry_key}` from the original source.",
                    )
                )
            in_entry = False
            prev_field_complete_no_comma = None

    if brace_depth > 0:
        issues.append(
            DiagnosticIssue(
                severity="error",
                source="bib_parser",
                category="bibliography",
                code="BIB_UNBALANCED_BRACES",
                file=rel_name,
                line=entry_start_line,
                message=f"Unclosed `{brace_depth}` brace(s) at end of `{rel_name}` (last opened entry `{entry_key}`).",
                root_cause="A BibTeX entry or field `{...}` was never closed with `}`.",
                fix_suggestion=f"Close `{entry_key}` starting around line {entry_start_line} with balanced `}}`.",
            )
        )

    return keys, issues


def analyze_tabular_blocks(
    rel_file: str, stripped_lines: list[str]
) -> list[DiagnosticIssue]:
    """Check column counts across tabular/tabular*/tabularx/longtable environments."""
    issues: list[DiagnosticIssue] = []
    full_text = "\n".join(stripped_lines)

    # Map character offset -> 1-based line number
    line_starts: list[int] = []
    pos = 0
    for ln in stripped_lines:
        line_starts.append(pos)
        pos += len(ln) + 1

    def offset_to_line(offset: int) -> int:
        lo, hi = 0, len(line_starts) - 1
        while lo <= hi:
            mid = (lo + hi) // 2
            if line_starts[mid] <= offset:
                lo = mid + 1
            else:
                hi = mid - 1
        return max(1, lo)

    begin_tab_re = re.compile(r"\\begin\{(tabular\*?|tabularx|longtable)\}")
    search_pos = 0
    n = len(full_text)

    while search_pos < n:
        m = begin_tab_re.search(full_text, search_pos)
        if not m:
            break
        env_name = m.group(1)
        start_line = offset_to_line(m.start())
        cur = m.end()

        if env_name in {"tabularx", "tabular*"}:
            _, cur = extract_balanced_group(full_text, cur, "{", "}")
            cur = skip_optional_bracket(full_text, cur)
            colspec, body_start = extract_balanced_group(full_text, cur, "{", "}")
        else:
            cur = skip_optional_bracket(full_text, cur)
            colspec, body_start = extract_balanced_group(full_text, cur, "{", "}")

        if colspec is None:
            search_pos = m.end()
            continue

        declared_cols = count_latex_colspec_columns(colspec)
        if declared_cols <= 0:
            search_pos = body_start
            continue

        # Find matching \end{env_name} accounting for nested same-name environments
        token_re = re.compile(r"\\(begin|end)\{" + re.escape(env_name) + r"\}")
        depth = 1
        scan = body_start
        body_end = None
        while scan < n:
            tm = token_re.search(full_text, scan)
            if not tm:
                break
            if tm.group(1) == "begin":
                depth += 1
            else:
                depth -= 1
                if depth == 0:
                    body_end = tm.start()
                    break
            scan = tm.end()

        if body_end is None:
            search_pos = body_start
            continue

        # Scan rows inside [body_start, body_end) at top brace/inner-env level
        rows: list[tuple[int, str]] = []
        brace_lvl = 0
        inner_env_lvl = 0
        row_chars: list[str] = []
        row_start_offset: int | None = None
        i = body_start
        inner_env_re = re.compile(r"\\(begin|end)\{([a-zA-Z*]+)\}")

        while i < body_end:
            if full_text[i] == "\\":
                em = inner_env_re.match(full_text, i)
                if em:
                    if em.group(1) == "begin":
                        inner_env_lvl += 1
                    elif inner_env_lvl > 0:
                        inner_env_lvl -= 1
                    if row_start_offset is None:
                        row_start_offset = i
                    row_chars.append(em.group(0))
                    i = em.end()
                    continue
                # Check row break `\\` at top level
                if i + 1 < body_end and full_text[i + 1] == "\\" and brace_lvl == 0 and inner_env_lvl == 0:
                    if row_start_offset is not None:
                        rows.append((offset_to_line(row_start_offset), "".join(row_chars)))
                    row_chars = []
                    row_start_offset = None
                    i += 2
                    if i < body_end and full_text[i] == "*":
                        i += 1
                    i = skip_optional_bracket(full_text, i)
                    continue
                # Regular escaped char or command
                if row_start_offset is None:
                    row_start_offset = i
                if i + 1 < body_end:
                    row_chars.append(full_text[i : i + 2])
                    i += 2
                else:
                    row_chars.append(full_text[i])
                    i += 1
                continue

            ch = full_text[i]
            if ch == "{":
                brace_lvl += 1
            elif ch == "}":
                brace_lvl = max(0, brace_lvl - 1)
            if row_start_offset is None and not ch.isspace():
                row_start_offset = i
            if row_start_offset is not None:
                row_chars.append(ch)
            i += 1

        if row_start_offset is not None and "".join(row_chars).strip():
            rows.append((offset_to_line(row_start_offset), "".join(row_chars)))

        rule_strip_re = re.compile(
            r"\\(?:toprule|midrule|bottomrule|hline|endfirsthead|endhead|endfoot|endlastfoot|morecmidrules)\b(?:\s*\[[^\]]*\])?"
            r"|\\(?:cline| addlinespace)\s*(?:\[[^\]]*\])?\s*(?:\{[^}]*\})?"
            r"|\\cmidrule\s*(?:\[[^\]]*\])?\s*(?:\([^)]*\))?\s*\{[^}]*\}"
            r"|\\specialrule\s*\{[^}]*\}\s*\{[^}]*\}\s*\{[^}]*\}"
            r"|\\label\s*\{[^}]*\}"
        )

        for row_line, raw_row in rows:
            cleaned_row = rule_strip_re.sub("", raw_row).strip()
            if not cleaned_row:
                continue
            if env_name == "longtable" and cleaned_row.startswith("\\caption"):
                continue

            # Split row by top-level unescaped `&`
            cells: list[str] = []
            cur_cell: list[str] = []
            b_lvl = 0
            e_lvl = 0
            k = 0
            m_len = len(cleaned_row)
            while k < m_len:
                if cleaned_row[k] == "\\":
                    em2 = inner_env_re.match(cleaned_row, k)
                    if em2:
                        if em2.group(1) == "begin":
                            e_lvl += 1
                        elif e_lvl > 0:
                            e_lvl -= 1
                        cur_cell.append(em2.group(0))
                        k = em2.end()
                        continue
                    cur_cell.append(cleaned_row[k : min(m_len, k + 2)])
                    k += 2
                    continue
                c_ch = cleaned_row[k]
                if c_ch == "{":
                    b_lvl += 1
                elif c_ch == "}":
                    b_lvl = max(0, b_lvl - 1)
                elif c_ch == "&" and b_lvl == 0 and e_lvl == 0:
                    cells.append("".join(cur_cell).strip())
                    cur_cell = []
                    k += 1
                    continue
                cur_cell.append(c_ch)
                k += 1
            cells.append("".join(cur_cell).strip())

            effective_cols = 0
            for cell in cells:
                mc = re.search(r"\\multicolumn\s*\{\s*(\d+)\s*\}", cell)
                if mc:
                    effective_cols += int(mc.group(1))
                else:
                    effective_cols += 1

            if effective_cols > declared_cols:
                issues.append(
                    DiagnosticIssue(
                        severity="error",
                        source="static_ast",
                        category="table",
                        code="TABLE_EXTRA_ALIGNMENT_TAB",
                        file=rel_file,
                        line=row_line,
                        message=(
                            f"Row in `{env_name}` (opened line {start_line}) has {effective_cols} columns "
                            f"(`{len(cells) - 1}` `&` tabs), exceeding declared `{colspec}` ({declared_cols} columns)."
                        ),
                        root_cause="More `&` alignment tabs appear in this row than columns declared in the table header (`Extra alignment tab has been changed to \\cr`).",
                        fix_suggestion=(
                            f"Either remove {effective_cols - declared_cols} extra `&` separator(s) on line {row_line}, "
                            f"merge cells with `\\multicolumn`, or update `\\begin{{{env_name}}}{{{colspec}}}` on line {start_line} to declare {effective_cols} columns."
                        ),
                        snippet=" ".join(cleaned_row.split())[:140],
                    )
                )
            elif len(cells) > 1 and effective_cols < declared_cols:
                issues.append(
                    DiagnosticIssue(
                        severity="warning",
                        source="static_ast",
                        category="table",
                        code="TABLE_UNDERFILLED_ROW",
                        file=rel_file,
                        line=row_line,
                        message=(
                            f"Row in `{env_name}` has {effective_cols} columns, fewer than declared {declared_cols} columns (`{colspec}`)."
                        ),
                        root_cause="Missing `&` cell separator(s) or missing `\\multicolumn` span in table row.",
                        fix_suggestion=f"Add missing `&` placeholder(s) or `\\multicolumn{{{declared_cols}}}{{...}}{{...}}` on line {row_line}.",
                        snippet=" ".join(cleaned_row.split())[:140],
                    )
                )

        search_pos = body_start

    return issues


def parse_tex_log(log_path: Path, project_dir: Path) -> dict[str, Any]:
    """Deep-parse TeX `.log` file for ALL errors, undefined refs/cites, rerun flags, and overfull boxes."""
    issues: list[DiagnosticIssue] = []
    if not log_path.exists():
        return {"parsed": False, "issues": [], "summary": {}}

    raw_text = log_path.read_text(encoding="utf-8", errors="replace")
    lines = raw_text.splitlines()

    # Track TeX file stack via `(./path.tex` pushes
    current_file = log_path.with_suffix(".tex").name
    file_push_re = re.compile(r"\((\.?/[^\s()\"']+\.(?:tex|cls|sty|bbl))")
    file_line_err_re = re.compile(r"^([^\s:]+\.(?:tex|cls|sty|bbl)):(\d+):\s+(.+)$")
    line_num_re = re.compile(r"^l\.(\d+)\s*(.*)$")

    undef_ref_re = re.compile(
        r"LaTeX Warning:\s+Reference\s+[`']([^']+)'\s+on page\s+\S+\s+undefined on input line\s+(\d+)\."
    )
    undef_cite_re = re.compile(
        r"LaTeX Warning:\s+Citation\s+[`']([^']+)'\s+on page\s+\S+\s+undefined on input line\s+(\d+)\."
    )
    mult_label_re = re.compile(
        r"LaTeX Warning:\s+Label\s+[`']([^']+)'\s+multiply defined\."
    )
    rerun_re = re.compile(
        r"(?:LaTeX Warning:\s+Label\(s\) may have changed\.\s+Rerun|"
        r"Package rerunfilecheck Warning:.*Rerun|"
        r"Package biblatex Warning:\s+Please \(re\)run Biber|"
        r"LaTeX Warning:\s+Citation\(s\) may have changed\.\s+Rerun)"
    )
    overfull_re = re.compile(
        r"Overfull \\hbox \(([0-9.]+)pt too wide\) in (?:paragraph|alignment) at lines (\d+)--(\d+)"
    )
    missing_pkg_re = re.compile(r"LaTeX Error:\s+File [`']([^']+)' not found\.")

    rerun_required = False
    has_undefined_summary = False
    overfull_boxes: list[dict[str, Any]] = []

    def _norm_rel(fpath: str) -> str:
        cleaned = fpath.lstrip("./").replace("\\", "/")
        cand = (project_dir / cleaned)
        if cand.exists():
            try:
                return cand.relative_to(project_dir).as_posix()
            except ValueError:
                pass
        return cleaned

    def _classify_log_error(err_msg: str, ctx_snippet: str) -> tuple[str, str, str, str]:
        if "Extra alignment tab has been changed to \\cr" in err_msg:
            return (
                "table",
                "LOG_EXTRA_ALIGNMENT_TAB",
                "A tabular/align row contains more `&` separators than declared columns.",
                "Align row `&` count with the tabular column specification or use `\\multicolumn`.",
            )
        if "Missing $ inserted" in err_msg:
            return (
                "math",
                "LOG_MISSING_DOLLAR",
                "Math-only token (`_`, `^`, or math macro) used in text mode, or a blank line appeared inside `$ ... $`.",
                "Escape literal underscores as `\\_` in text, or wrap math expressions inside `$...$`.",
            )
        if "Undefined control sequence" in err_msg:
            bad_cmd = ""
            m_cmd = re.search(r"(\\[a-zA-Z@]+)\s*$", ctx_snippet)
            if m_cmd:
                bad_cmd = f" (`{m_cmd.group(1)}`)"
            return (
                "package",
                "LOG_UNDEFINED_CONTROL_SEQUENCE",
                f"Unrecognized macro command{bad_cmd} due to typo or missing `\\usepackage`.",
                f"Check spelling of command{bad_cmd} or load its required package (e.g. `amsmath`, `booktabs`, `graphicx`, `cleveref`).",
            )
        m_pkg = missing_pkg_re.search(err_msg)
        if m_pkg:
            missing_f = m_pkg.group(1)
            return (
                "package",
                "LOG_FILE_NOT_FOUND",
                f"Required style/class/input file `{missing_f}` is missing from project and TeX search paths.",
                f"Supply `{missing_f}` in project directory, fix relative path, or switch to an installed TeX Live package.",
            )
        if "ended by \\end{" in err_msg:
            return (
                "structure",
                "LOG_ENV_MISMATCH",
                "Mismatched or unclosed `\\begin{...}` / `\\end{...}` environment pair.",
                "Ensure every `\\begin{env}` closes with the exact matching `\\end{env}` in LIFO order.",
            )
        if "Command" in err_msg and "already defined" in err_msg:
            return (
                "package",
                "LOG_COMMAND_ALREADY_DEFINED",
                "Conflicting packages define the same macro (e.g., `algorithm2e` vs `algorithm`/`algpseudocode`).",
                "Remove one of the conflicting packages or rename custom `\\newcommand` macros.",
            )
        return (
            "compile_log",
            "LOG_TEX_FATAL_ERROR",
            f"TeX engine error: {err_msg}",
            "Inspect the exact file and line reported and fix syntax/macro arguments before recompiling.",
        )

    idx = 0
    n = len(lines)
    seen_err_locs: set[tuple[str, int, str]] = set()

    while idx < n:
        line = lines[idx]
        for pm in file_push_re.finditer(line):
            current_file = _norm_rel(pm.group(1))

        if rerun_re.search(line):
            rerun_required = True
        if "There were undefined references" in line or "There were undefined citations" in line:
            has_undefined_summary = True

        m_fle = file_line_err_re.match(line)
        if m_fle:
            err_file = _norm_rel(m_fle.group(1))
            err_line = int(m_fle.group(2))
            err_msg = m_fle.group(3).strip()
            ctx = ""
            for look in range(idx + 1, min(n, idx + 7)):
                lm = line_num_re.match(lines[look])
                if lm:
                    ctx = lm.group(2).strip()
                    break
            cat, code, cause, fix = _classify_log_error(err_msg, ctx)
            dedup_key = (err_file, err_line, code)
            if dedup_key not in seen_err_locs:
                seen_err_locs.add(dedup_key)
                issues.append(
                    DiagnosticIssue(
                        severity="error",
                        source="tex_log",
                        category=cat,
                        code=code,
                        file=err_file,
                        line=err_line,
                        message=err_msg,
                        root_cause=cause,
                        fix_suggestion=fix,
                        snippet=ctx,
                    )
                )
            idx += 1
            continue

        if line.startswith("! "):
            err_msg = line[2:].strip()
            err_line = 1
            ctx = ""
            for look in range(idx + 1, min(n, idx + 9)):
                lm = line_num_re.match(lines[look])
                if lm:
                    err_line = int(lm.group(1))
                    ctx = lm.group(2).strip()
                    break
            if "Emergency stop" not in err_msg or not issues:
                cat, code, cause, fix = _classify_log_error(err_msg, ctx)
                dedup_key = (current_file, err_line, code)
                if dedup_key not in seen_err_locs:
                    seen_err_locs.add(dedup_key)
                    issues.append(
                        DiagnosticIssue(
                            severity="error",
                            source="tex_log",
                            category=cat,
                            code=code,
                            file=current_file,
                            line=err_line,
                            message=err_msg,
                            root_cause=cause,
                            fix_suggestion=fix,
                            snippet=ctx,
                        )
                    )
            idx += 1
            continue

        m_uref = undef_ref_re.search(line)
        if m_uref:
            ref_key, ref_ln = m_uref.group(1), int(m_uref.group(2))
            issues.append(
                DiagnosticIssue(
                    severity="warning",
                    source="tex_log",
                    category="reference",
                    code="LOG_UNDEFINED_REFERENCE",
                    file=current_file,
                    line=ref_ln,
                    message=f"Undefined cross-reference `{ref_key}` (renders as `??` in PDF).",
                    root_cause=f"No matching `\\label{{{ref_key}}}` exists or an extra LaTeX pass is required.",
                    fix_suggestion=f"Add `\\label{{{ref_key}}}` to the target float/equation/section or fix typo in `\\ref{{{ref_key}}}`.",
                )
            )
            idx += 1
            continue

        m_ucite = undef_cite_re.search(line)
        if m_ucite:
            cite_key, cite_ln = m_ucite.group(1), int(m_ucite.group(2))
            issues.append(
                DiagnosticIssue(
                    severity="warning",
                    source="tex_log",
                    category="bibliography",
                    code="LOG_UNDEFINED_CITATION",
                    file=current_file,
                    line=cite_ln,
                    message=f"Undefined citation `{cite_key}` (renders as `[?]` in PDF).",
                    root_cause=f"Key `{cite_key}` is missing from `.bib` file or BibTeX/Biber pass was not executed.",
                    fix_suggestion=f"Add `@article{{{cite_key}, ...}}` to the `.bib` file and run `bibtex`/`biber` followed by two TeX passes.",
                )
            )
            idx += 1
            continue

        m_mlab = mult_label_re.search(line)
        if m_mlab:
            lkey = m_mlab.group(1)
            issues.append(
                DiagnosticIssue(
                    severity="warning",
                    source="tex_log",
                    category="reference",
                    code="LOG_MULTIPLY_DEFINED_LABEL",
                    file=current_file,
                    line=1,
                    message=f"Label `{lkey}` is multiply defined.",
                    root_cause=f"Two or more `\\label{{{lkey}}}` commands share the same identifier.",
                    fix_suggestion=f"Give each `\\label` a distinct key.",
                )
            )
            idx += 1
            continue

        m_ov = overfull_re.search(line)
        if m_ov:
            pts = float(m_ov.group(1))
            ln_start = int(m_ov.group(2))
            ln_end = int(m_ov.group(3))
            overfull_boxes.append(
                {"file": current_file, "line_start": ln_start, "line_end": ln_end, "overflow_pt": pts}
            )
            if pts >= 10.0:
                issues.append(
                    DiagnosticIssue(
                        severity="warning",
                        source="tex_log",
                        category="table",
                        code="LOG_OVERFULL_HBOX",
                        file=current_file,
                        line=ln_start,
                        message=f"Overfull `\\hbox` ({pts:.2f}pt too wide) at lines {ln_start}--{ln_end}.",
                        root_cause="Wide table, long unbreakable equation/URL, or rigid `l/c/r` column exceeds text width.",
                        fix_suggestion="Use `tabularx` with `X` wrapping columns, `\\url{...}` with `xurl`, or multi-line `align`/`split`.",
                    )
                )
        idx += 1

    # Cascade deduplication: tag follow-up fatal errors within 5 lines of a primary error
    log_errors = [iss for iss in issues if iss.severity == "error"]
    primary_anchor: DiagnosticIssue | None = None
    for err in log_errors:
        if (
            primary_anchor is not None
            and err.file == primary_anchor.file
            and 0 <= (err.line - primary_anchor.line) <= 5
            and err is not primary_anchor
        ):
            err.is_cascaded_derivative = True
            err.cascaded_from_line = primary_anchor.line
        else:
            primary_anchor = err

    root_cause_errors = [e for e in log_errors if not e.is_cascaded_derivative]

    return {
        "parsed": True,
        "log_path": log_path.as_posix(),
        "issues": issues,
        "summary": {
            "raw_fatal_error_count": len(log_errors),
            "root_cause_error_count": len(root_cause_errors),
            "cascaded_derivative_count": len(log_errors) - len(root_cause_errors),
            "undefined_reference_warnings": sum(
                1 for i in issues if i.code == "LOG_UNDEFINED_REFERENCE"
            ),
            "undefined_citation_warnings": sum(
                1 for i in issues if i.code == "LOG_UNDEFINED_CITATION"
            ),
            "has_undefined_summary_banner": has_undefined_summary,
            "rerun_required": rerun_required,
            "overfull_hbox_count": len(overfull_boxes),
            "overfull_boxes": overfull_boxes,
        },
    }


def parse_blg_log(blg_path: Path) -> list[DiagnosticIssue]:
    """Parse BibTeX `.blg` or Biber `.blg` log for missing entries and syntax errors."""
    issues: list[DiagnosticIssue] = []
    if not blg_path.exists():
        return issues
    text = blg_path.read_text(encoding="utf-8", errors="replace")
    rel_name = blg_path.name
    for m in re.finditer(r'Warning--I didn\'t find a database entry for "([^"]+)"', text):
        ckey = m.group(1)
        issues.append(
            DiagnosticIssue(
                severity="warning",
                source="bibtex_log",
                category="bibliography",
                code="BLG_MISSING_DB_ENTRY",
                file=rel_name,
                line=1,
                message=f"BibTeX database entry not found for `{ckey}`.",
                root_cause=f"`\\cite{{{ckey}}}` in manuscript has no matching `@...{{{ckey},` in `.bib`.",
                fix_suggestion=f"Add `{ckey}` to the `.bib` database or fix the citation key.",
            )
        )
    for m in re.finditer(r"---line (\d+) of file ([^\s]+)", text):
        ln, bfile = int(m.group(1)), m.group(2)
        issues.append(
            DiagnosticIssue(
                severity="error",
                source="bibtex_log",
                category="bibliography",
                code="BLG_BIB_SYNTAX_ERROR",
                file=bfile,
                line=ln,
                message=f"BibTeX reported syntax/entry error at `{bfile}:{ln}`.",
                root_cause="Malformed `.bib` entry (commonly missing comma, duplicate entry, or stray brace).",
                fix_suggestion=f"Inspect `{bfile}` around line {ln} and fix BibTeX field punctuation.",
            )
        )
    return issues


def check_fact_alignment(
    source_draft_path: Path, tex_texts: dict[str, str]
) -> tuple[dict[str, Any], list[DiagnosticIssue]]:
    """Compare numeric+unit tokens in original fact draft against target `.tex` manuscript."""
    issues: list[DiagnosticIssue] = []
    if not source_draft_path.exists():
        return {"checked": False}, issues

    src_text = source_draft_path.read_text(encoding="utf-8", errors="replace")
    combined_tex = "\n".join(tex_texts.values())

    # Extract numbers accompanied by scientific units or `%`
    num_unit_re = re.compile(
        r"(?<![a-zA-Z0-9_.-])(\d+\.\d+|\d+)\s*(?:\\)?(%|kV|V|mA|uA|N|mN|kPa|MPa|Pa|mm|cm|um|nm|Hz|kHz|ms|s|degC|K|dB|GB|MB)\b"
    )
    src_pairs = {(m.group(1), m.group(2)) for m in num_unit_re.finditer(src_text)}
    tex_pairs: list[tuple[str, str, str, int]] = []
    for rel_f, content in tex_texts.items():
        for lno, raw_ln in enumerate(content.splitlines(), start=1):
            clean_ln = strip_latex_comment(raw_ln)
            for m in num_unit_re.finditer(clean_ln):
                tex_pairs.append((m.group(1), m.group(2), rel_f, lno))

    src_numbers = set(re.findall(r"(?<![a-zA-Z0-9_])(\d+\.\d+)(?![a-zA-Z0-9_])", src_text))
    preserved = [p for p in src_pairs if any(tp[0] == p[0] and tp[1] == p[1] for tp in tex_pairs)]
    ungrounded: list[dict[str, Any]] = []

    if src_pairs:
        for val, unit, rel_f, lno in tex_pairs:
            if (val, unit) not in src_pairs and val not in src_numbers:
                ungrounded.append({"value": val, "unit": unit, "file": rel_f, "line": lno})
                issues.append(
                    DiagnosticIssue(
                        severity="warning",
                        source="fact_check",
                        category="fact_alignment",
                        code="FACT_UNGROUNDED_NUMERIC_UNIT",
                        file=rel_f,
                        line=lno,
                        message=f"Numeric claim `{val} {unit}` in LaTeX was not found in source draft `{source_draft_path.name}`.",
                        root_cause="Potential hallucinated or drifted numeric value introduced during LaTeX drafting.",
                        fix_suggestion=f"Verify `{val} {unit}` against original source material `{source_draft_path.name}` or mark as explicit confirmation placeholder.",
                    )
                )

    return {
        "checked": True,
        "source_draft": source_draft_path.as_posix(),
        "source_unit_pairs_count": len(src_pairs),
        "preserved_unit_pairs_count": len(preserved),
        "ungrounded_tex_unit_claims": ungrounded,
    }, issues


def diagnose_project(
    project_dir: Path,
    main_tex: Path | None = None,
    log_files: list[Path] | None = None,
    source_draft: Path | None = None,
    target_engine: str = "auto",
) -> dict[str, Any]:
    project_dir = project_dir.resolve()
    resolved_main = find_main_tex(project_dir, main_tex.resolve() if main_tex else None)
    issues: list[DiagnosticIssue] = []

    if resolved_main is None or not resolved_main.exists():
        issues.append(
            DiagnosticIssue(
                severity="error",
                source="static_ast",
                category="structure",
                code="NO_MAIN_TEX_FOUND",
                file=project_dir.as_posix(),
                line=1,
                message="No `.tex` file found in project directory.",
                root_cause="Target project directory contains no readable `.tex` source files.",
                fix_suggestion="Provide `--main-tex` pointing to an editable `.tex` manuscript.",
            )
        )
        return {
            "status": "failed",
            "project_dir": project_dir.as_posix(),
            "main_tex": None,
            "topology": {},
            "issues": [asdict(i) for i in issues],
            "summary": {"error_count": 1, "warning_count": 0},
        }

    def rel_path(p: Path) -> str:
        try:
            return p.resolve().relative_to(project_dir).as_posix()
        except ValueError:
            return p.name

    # 1. Recursive project topology traversal
    visited_tex: list[Path] = []
    tex_contents: dict[str, str] = {}
    included_edges: list[dict[str, Any]] = []
    graphics_paths: list[Path] = [resolved_main.parent]
    graphics_refs: list[dict[str, Any]] = []
    bib_files: list[Path] = []
    packages_loaded: list[dict[str, Any]] = []
    doc_class: dict[str, Any] = {"name": None, "options": None, "file": None, "line": None}

    queue: list[Path] = [resolved_main]
    seen_paths: set[Path] = set()

    input_re = re.compile(r"\\(input|include|subfile)\s*\{([^}]+)\}")
    usepackage_re = re.compile(r"\\(usepackage|RequirePackage)(?:\s*\[([^\]]*)\])?\s*\{([^}]+)\}")
    docclass_re = re.compile(r"\\documentclass(?:\s*\[([^\]]*)\])?\s*\{([^}]+)\}")
    gpath_re = re.compile(r"\\graphicspath\s*\{((?:\s*\{[^}]+\}\s*)+)\}")
    incgraph_re = re.compile(r"\\includegraphics(?:\s*\[[^\]]*\])?\s*\{([^}]+)\}")
    bib_re = re.compile(r"\\(bibliography|addbibresource)\s*\{([^}]+)\}")

    while queue:
        cur_tex = queue.pop(0).resolve()
        if cur_tex in seen_paths:
            continue
        seen_paths.add(cur_tex)
        visited_tex.append(cur_tex)
        cur_rel = rel_path(cur_tex)
        raw = cur_tex.read_text(encoding="utf-8", errors="replace")
        tex_contents[cur_rel] = raw

        for lno, raw_ln in enumerate(raw.splitlines(), start=1):
            clean = strip_latex_comment(raw_ln)
            if not clean.strip():
                continue

            m_dc = docclass_re.search(clean)
            if m_dc and doc_class["name"] is None:
                cls_opts = (m_dc.group(1) or "").strip()
                cls_name = m_dc.group(2).strip()
                doc_class = {
                    "name": cls_name,
                    "options": cls_opts,
                    "file": cur_rel,
                    "line": lno,
                }
                local_cls = (cur_tex.parent / f"{cls_name}.cls").exists() or (
                    project_dir / f"{cls_name}.cls"
                ).exists()
                if cls_name not in STANDARD_CLASSES and not local_cls:
                    kpse_found = check_kpsewhich(f"{cls_name}.cls")
                    if kpse_found is False or kpse_found is None:
                        issues.append(
                            DiagnosticIssue(
                                severity="error" if kpse_found is False else "warning",
                                source="static_ast",
                                category="template",
                                code="MISSING_CLASS_FILE",
                                file=cur_rel,
                                line=lno,
                                message=f"Custom document class `{cls_name}.cls` not found in project directory.",
                                root_cause=f"`\\documentclass{{{cls_name}}}` requires `{cls_name}.cls`, which is neither bundled in project nor standard.",
                                fix_suggestion=f"Bundle `{cls_name}.cls` alongside `{cur_rel}` or adapt to a standard/available template class.",
                                snippet=clean.strip(),
                            )
                        )

            for m_pkg in usepackage_re.finditer(clean):
                pkg_opts = (m_pkg.group(2) or "").strip()
                for pkg in m_pkg.group(3).split(","):
                    pname = pkg.strip()
                    if pname:
                        packages_loaded.append(
                            {
                                "name": pname,
                                "options": pkg_opts,
                                "file": cur_rel,
                                "line": lno,
                                "order_index": len(packages_loaded),
                            }
                        )

            for m_gp in gpath_re.finditer(clean):
                for sub_dir in re.findall(r"\{([^}]+)\}", m_gp.group(1)):
                    gp_cand = (resolved_main.parent / sub_dir).resolve()
                    if gp_cand not in graphics_paths:
                        graphics_paths.append(gp_cand)

            for m_inc in input_re.finditer(clean):
                inc_cmd, inc_target = m_inc.group(1), m_inc.group(2).strip()
                cand_path = resolved_main.parent / inc_target
                if not cand_path.suffix:
                    cand_path = cand_path.with_suffix(".tex")
                included_edges.append(
                    {
                        "from": cur_rel,
                        "line": lno,
                        "command": inc_cmd,
                        "target": inc_target,
                        "exists": cand_path.exists(),
                    }
                )
                if cand_path.exists():
                    queue.append(cand_path)
                else:
                    issues.append(
                        DiagnosticIssue(
                            severity="error",
                            source="static_ast",
                            category="structure",
                            code="MISSING_INCLUDED_TEX",
                            file=cur_rel,
                            line=lno,
                            message=f"Included file `{inc_target}` (`\\{inc_cmd}`) does not exist.",
                            root_cause=f"Target sub-file `{cand_path.name}` is missing or path is relative to the wrong directory.",
                            fix_suggestion=f"Create `{inc_target}` relative to `{resolved_main.name}` or fix the `\\{inc_cmd}` path.",
                            snippet=clean.strip(),
                        )
                    )

            for m_ig in incgraph_re.finditer(clean):
                img_ref = m_ig.group(1).strip()
                if img_ref.startswith("example-image"):
                    graphics_refs.append({"file": cur_rel, "line": lno, "target": img_ref, "exists": True})
                    continue
                found_img = False
                exts = ("", ".pdf", ".png", ".jpg", ".jpeg", ".eps") if not Path(img_ref).suffix else ("",)
                for base_gp in [project_dir, *graphics_paths]:
                    for ext in exts:
                        if (base_gp / f"{img_ref}{ext}").exists():
                            found_img = True
                            break
                    if found_img:
                        break
                graphics_refs.append(
                    {"file": cur_rel, "line": lno, "target": img_ref, "exists": found_img}
                )
                if not found_img:
                    issues.append(
                        DiagnosticIssue(
                            severity="error",
                            source="static_ast",
                            category="structure",
                            code="MISSING_GRAPHICS_ASSET",
                            file=cur_rel,
                            line=lno,
                            message=f"Graphics file `{img_ref}` referenced by `\\includegraphics` was not found.",
                            root_cause="Missing figure asset causes `! LaTeX Error: File '...' not found` during compilation.",
                            fix_suggestion=f"Place `{img_ref}` (`.pdf`/`.png`/`.jpg`) in the project/figures folder or pass `[draft]` mode explicitly if figure is pending.",
                            snippet=clean.strip(),
                        )
                    )

            for m_bib in bib_re.finditer(clean):
                bib_cmd, bib_arg = m_bib.group(1), m_bib.group(2)
                for bpart in bib_arg.split(","):
                    bname = bpart.strip()
                    if not bname:
                        continue
                    bpath = resolved_main.parent / bname
                    if not bpath.suffix:
                        bpath = bpath.with_suffix(".bib")
                    if not bpath.exists() and (project_dir / bpath.name).exists():
                        bpath = project_dir / bpath.name
                    if bpath.exists():
                        if bpath.resolve() not in [bp.resolve() for bp in bib_files]:
                            bib_files.append(bpath.resolve())
                    else:
                        issues.append(
                            DiagnosticIssue(
                                severity="error",
                                source="static_ast",
                                category="bibliography",
                                code="MISSING_BIB_FILE",
                                file=cur_rel,
                                line=lno,
                                message=f"Bibliography file `{bname}` (`\\{bib_cmd}`) not found.",
                                root_cause="Referenced `.bib` database file is absent from the project.",
                                fix_suggestion=f"Add `{bpath.name}` to the project directory or update `\\{bib_cmd}`.",
                                snippet=clean.strip(),
                            )
                        )

    # 2. Package conflict, ordering, and CJK engine checks
    pkg_first_seen: dict[str, dict[str, Any]] = {}
    for p in packages_loaded:
        if p["name"] not in pkg_first_seen:
            pkg_first_seen[p["name"]] = p

    if "hyperref" in pkg_first_seen:
        hyp = pkg_first_seen["hyperref"]
        if "cleveref" in pkg_first_seen:
            cref = pkg_first_seen["cleveref"]
            if cref["order_index"] < hyp["order_index"]:
                issues.append(
                    DiagnosticIssue(
                        severity="error",
                        source="static_ast",
                        category="package",
                        code="PKG_ORDER_CLEVEREF_BEFORE_HYPERREF",
                        file=cref["file"],
                        line=cref["line"],
                        message=(
                            f"`cleveref` (line {cref['line']}) is loaded BEFORE `hyperref` (line {hyp['line']})."
                        ),
                        root_cause="`cleveref` hooks into `hyperref`'s reference macros and MUST be loaded AFTER `hyperref`.",
                        fix_suggestion=f"Move `\\usepackage{{cleveref}}` after `\\usepackage{{hyperref}}` (after line {hyp['line']}).",
                    )
                )
        for p in packages_loaded:
            pname = p["name"]
            if (
                p["order_index"] > hyp["order_index"]
                and pname in PACKAGES_MUST_PRECEDE_HYPERREF
                and pname not in PACKAGES_ALLOWED_AFTER_HYPERREF
            ):
                issues.append(
                    DiagnosticIssue(
                        severity="warning",
                        source="static_ast",
                        category="package",
                        code="PKG_ORDER_AFTER_HYPERREF",
                        file=p["file"],
                        line=p["line"],
                        message=f"Package `{pname}` (line {p['line']}) is loaded AFTER `hyperref` (line {hyp['line']}).",
                        root_cause="`hyperref` redefines internal cross-reference/float macros and should be loaded after almost all packages (except `cleveref`).",
                        fix_suggestion=f"Load `\\usepackage{{{pname}}}` before `\\usepackage{{hyperref}}`.",
                    )
                )

    if "algorithm2e" in pkg_first_seen and (
        {"algorithm", "algpseudocode", "algorithmic"} & set(pkg_first_seen.keys())
    ):
        a2e = pkg_first_seen["algorithm2e"]
        clash = next(k for k in ("algorithm", "algpseudocode", "algorithmic") if k in pkg_first_seen)
        issues.append(
            DiagnosticIssue(
                severity="error",
                source="static_ast",
                category="package",
                code="PKG_CONFLICT_ALGORITHM",
                file=a2e["file"],
                line=a2e["line"],
                message=f"Conflicting algorithm packages loaded together: `algorithm2e` and `{clash}`.",
                root_cause="Both define `\\algorithm` / `\\endalgorithm`, causing `! LaTeX Error: Command \\algorithm already defined`.",
                fix_suggestion=f"Keep either `algorithm` + `algpseudocode` OR `algorithm2e` (pass `[algo2e]` option only if intentional).",
            )
        )

    if "subcaption" in pkg_first_seen and ({"subfigure", "subfig"} & set(pkg_first_seen.keys())):
        sc = pkg_first_seen["subcaption"]
        clash = next(k for k in ("subfigure", "subfig") if k in pkg_first_seen)
        issues.append(
            DiagnosticIssue(
                severity="error",
                source="static_ast",
                category="package",
                code="PKG_CONFLICT_SUBFIGURE",
                file=sc["file"],
                line=sc["line"],
                message=f"Incompatible subfigure packages loaded together: `subcaption` and obsolete `{clash}`.",
                root_cause="`subcaption` conflicts with `subfigure`/`subfig` counter definitions.",
                fix_suggestion=f"Remove `\\usepackage{{{clash}}}` and use `subcaption`'s `\\begin{{subfigure}}` environment.",
            )
        )

    if "biblatex" in pkg_first_seen and ({"natbib", "cite"} & set(pkg_first_seen.keys())):
        bl = pkg_first_seen["biblatex"]
        clash = next(k for k in ("natbib", "cite") if k in pkg_first_seen)
        issues.append(
            DiagnosticIssue(
                severity="error",
                source="static_ast",
                category="package",
                code="PKG_CONFLICT_BIBLATEX_NATBIB",
                file=bl["file"],
                line=bl["line"],
                message=f"Incompatible bibliography packages loaded together: `biblatex` and `{clash}`.",
                root_cause="`biblatex` implements its own citation architecture incompatible with `natbib`/`cite`.",
                fix_suggestion=f"Remove `{clash}` (use `\\usepackage[natbib=true]{{biblatex}}` if `\\citep`/`\\citet` aliases are needed).",
            )
        )

    has_cjk_chars = False
    first_cjk_loc: tuple[str, int] | None = None
    for rel_f, raw_c in tex_contents.items():
        for lno, rln in enumerate(raw_c.splitlines(), start=1):
            cln = strip_latex_comment(rln)
            if CJK_CHAR_RE.search(cln):
                has_cjk_chars = True
                if first_cjk_loc is None:
                    first_cjk_loc = (rel_f, lno)
                break

    has_cjk_support = (
        (doc_class["name"] or "").startswith("ctex")
        or bool({"ctex", "xeCJK", "CJKutf8", "CJK", "luatexja"} & set(pkg_first_seen.keys()))
    )
    if has_cjk_chars and not has_cjk_support and first_cjk_loc is not None:
        issues.append(
            DiagnosticIssue(
                severity="error",
                source="static_ast",
                category="package",
                code="CJK_MISSING_PACKAGE_OR_ENGINE",
                file=first_cjk_loc[0],
                line=first_cjk_loc[1],
                message="Chinese/CJK characters detected in source without `ctex`, `xeCJK`, or `CJKutf8` configuration.",
                root_cause="Standard 8-bit `pdflatex` drops or fails on raw UTF-8 CJK characters without CJK support.",
                fix_suggestion="Load `\\usepackage[UTF8]{ctex}` (or `\\documentclass{ctexart}`) and compile with `xelatex` (or `CJKutf8` under `pdflatex`).",
            )
        )
    elif (
        has_cjk_chars
        and target_engine == "pdflatex"
        and ({"xeCJK"} & set(pkg_first_seen.keys()))
        and first_cjk_loc is not None
    ):
        issues.append(
            DiagnosticIssue(
                severity="error",
                source="static_ast",
                category="package",
                code="CJK_ENGINE_MISMATCH",
                file=first_cjk_loc[0],
                line=first_cjk_loc[1],
                message="`xeCJK` requires `xelatex`, incompatible with `--engine pdflatex`.",
                root_cause="`xeCJK` relies on XeTeX Unicode/fontspec primitives unavailable in `pdflatex`.",
                fix_suggestion="Compile with `--engine xelatex`.",
            )
        )

    # 3. Per-file AST checks: environments, braces, math delimiters, bare `_`/`^`, resizebox, tabular columns, labels/refs/cites
    defined_labels: dict[str, tuple[str, int]] = {}
    referenced_labels: list[tuple[str, str, int, str]] = []
    cited_keys: list[tuple[str, str, int, str]] = []
    inline_bibitems: set[str] = set()

    label_re = re.compile(r"\\label\s*\{([^}]+)\}")
    ref_re = re.compile(r"\\(ref|eqref|pageref|autoref|cref|Cref|nameref)\s*\{([^}]+)\}")
    cite_re = re.compile(
        r"\\(cite[a-zA-Z*]*|parencite|textcite|autocite|nocite)(?:\s*\[[^\]]*\])*\s*\{([^}]+)\}"
    )
    bibitem_re = re.compile(r"\\bibitem(?:\s*\[[^\]]*\])?\s*\{([^}]+)\}")
    env_token_re = re.compile(r"\\(begin|end)\s*\{([^}]+)\}")
    resizebox_re = re.compile(r"\\resizebox\s*\{\s*\\(?:textwidth|columnwidth|linewidth)\s*\}\s*\{\s*!\s*\}")
    newcommand_re = re.compile(r"\\(?:newcommand|renewcommand|providecommand|def|DeclareMathOperator)\b")

    has_begin_doc = False
    has_end_doc = False
    has_title = False
    has_author = False
    has_maketitle = False
    has_abstract = False

    for rel_f, raw_c in tex_contents.items():
        raw_lines = raw_c.splitlines()
        stripped_lines: list[str] = []

        env_stack: list[tuple[str, int]] = []
        brace_stack: list[int] = []
        in_verbatim_env: str | None = None
        inline_math_open_line: int | None = None
        display_bracket_open_line: int | None = None
        paren_math_open_line: int | None = None
        float_caption_seen_stack: list[tuple[str, int, bool]] = []

        for lno, raw_ln in enumerate(raw_lines, start=1):
            # Verbatim guard before comment stripping
            if in_verbatim_env is not None:
                end_verb_pat = rf"\\end\s*\{{\s*{re.escape(in_verbatim_env)}\s*\}}"
                if re.search(end_verb_pat, raw_ln):
                    in_verbatim_env = None
                stripped_lines.append("")
                continue

            clean_ln = strip_latex_comment(raw_ln)
            m_vstart = re.search(
                r"\\begin\s*\{\s*(verbatim\*?|lstlisting|minted|comment|filecontents\*?)\s*\}",
                clean_ln,
            )
            if m_vstart:
                venv = m_vstart.group(1)
                if not re.search(rf"\\end\s*\{{\s*{re.escape(venv)}\s*\}}", clean_ln[m_vstart.end() :]):
                    in_verbatim_env = venv
                stripped_lines.append("")
                continue

            stripped_lines.append(clean_ln)

            # Metadata flags
            if "\\begin{document}" in clean_ln:
                has_begin_doc = True
            if "\\end{document}" in clean_ln:
                has_end_doc = True
            if re.search(r"\\title(?:\s*\[[^\]]*\])?\s*\{", clean_ln):
                has_title = True
            if re.search(r"\\author(?:\s*\[[^\]]*\])?\s*\{", clean_ln):
                has_author = True
            if "\\maketitle" in clean_ln:
                has_maketitle = True
            if "\\begin{abstract}" in clean_ln or re.search(r"\\abstract\s*\{", clean_ln):
                has_abstract = True

            # Check \resizebox{\textwidth}{!} abuse
            if resizebox_re.search(clean_ln):
                issues.append(
                    DiagnosticIssue(
                        severity="warning",
                        source="static_ast",
                        category="table",
                        code="TABLE_RESIZEBOX_ABUSE",
                        file=rel_f,
                        line=lno,
                        message="Detected `\\resizebox{\\textwidth}{!}{...}` scaling wrapper.",
                        root_cause="Force-scaling wide tables distorts font size/stroke weight and violates IEEE/ACM/Springer typography guidelines.",
                        fix_suggestion="Replace `\\resizebox` with `\\begin{tabularx}{\\textwidth}{... X ...}` + `booktabs` (`\\toprule`, `\\midrule`, `\\bottomrule`) and controlled font size (`\\small`).",
                        snippet=clean_ln.strip(),
                    )
                )

            # Collect labels, refs, cites, bibitems
            if "\\caption" in clean_ln and float_caption_seen_stack:
                top_env, top_ln, _ = float_caption_seen_stack[-1]
                float_caption_seen_stack[-1] = (top_env, top_ln, True)

            for m_lab in label_re.finditer(clean_ln):
                lkey = m_lab.group(1).strip()
                if lkey in defined_labels:
                    prev_f, prev_l = defined_labels[lkey]
                    issues.append(
                        DiagnosticIssue(
                            severity="error",
                            source="static_ast",
                            category="reference",
                            code="DUPLICATE_LABEL",
                            file=rel_f,
                            line=lno,
                            message=f"Duplicate `\\label{{{lkey}}}` (already defined at `{prev_f}:{prev_l}`).",
                            root_cause="Duplicate labels cause ambiguous `\\ref` numbering and LaTeX rerun warnings.",
                            fix_suggestion=f"Rename one of the `\\label{{{lkey}}}` definitions.",
                            snippet=clean_ln.strip(),
                        )
                    )
                else:
                    defined_labels[lkey] = (rel_f, lno)

                if float_caption_seen_stack and not float_caption_seen_stack[-1][2]:
                    f_env, f_ln, _ = float_caption_seen_stack[-1]
                    issues.append(
                        DiagnosticIssue(
                            severity="warning",
                            source="static_ast",
                            category="reference",
                            code="LABEL_BEFORE_CAPTION_IN_FLOAT",
                            file=rel_f,
                            line=lno,
                            message=f"`\\label{{{lkey}}}` appears BEFORE `\\caption` inside `{f_env}` (opened line {f_ln}).",
                            root_cause="In LaTeX floats, `\\caption` increments the figure/table counter; placing `\\label` before `\\caption` makes `\\ref` point to the section number!",
                            fix_suggestion=f"Move `\\label{{{lkey}}}` immediately AFTER `\\caption{{...}}`.",
                            snippet=clean_ln.strip(),
                        )
                    )

            for m_ref in ref_re.finditer(clean_ln):
                rcmd = m_ref.group(1)
                for rkey in m_ref.group(2).split(","):
                    rk = rkey.strip()
                    if rk:
                        referenced_labels.append((rk, rel_f, lno, rcmd))

            for m_cite in cite_re.finditer(clean_ln):
                ccmd = m_cite.group(1)
                for ckey in m_cite.group(2).split(","):
                    ck = ckey.strip()
                    if ck and ck != "*":
                        cited_keys.append((ck, rel_f, lno, ccmd))

            for m_bi in bibitem_re.finditer(clean_ln):
                inline_bibitems.add(m_bi.group(1).strip())

            # Blank line check for unclosed inline `$ ... $`
            if not clean_ln.strip():
                if inline_math_open_line is not None:
                    issues.append(
                        DiagnosticIssue(
                            severity="error",
                            source="static_ast",
                            category="math",
                            code="UNCLOSED_INLINE_MATH",
                            file=rel_f,
                            line=inline_math_open_line,
                            message=f"Inline math `$` opened on line {inline_math_open_line} was not closed before paragraph break (line {lno}).",
                            root_cause="Inline `$ ... $` cannot span blank lines (`\\par`) in TeX (`Missing $ inserted`).",
                            fix_suggestion=f"Add closing `$` on line {inline_math_open_line} or use `\\begin{{equation}}...\\end{{equation}}`.",
                        )
                    )
                    inline_math_open_line = None
                continue

            # Mask identifier commands before character-level math/brace/text scan
            scan_ln = mask_non_prose_identifiers(clean_ln)
            is_macro_def_line = bool(newcommand_re.search(clean_ln))

            # Tokenize environments & characters along `scan_ln`
            env_spans = list(env_token_re.finditer(clean_ln))
            env_map_at_pos = {m.start(): (m.end(), m.group(1), m.group(2).strip()) for m in env_spans}

            idx = 0
            ln_len = len(scan_ln)
            while idx < ln_len:
                if idx in env_map_at_pos:
                    end_pos, kind, ename = env_map_at_pos[idx]
                    if kind == "begin":
                        env_stack.append((ename, lno))
                        if ename in {"figure", "figure*", "table", "table*"}:
                            float_caption_seen_stack.append((ename, lno, False))
                    else:
                        if float_caption_seen_stack and float_caption_seen_stack[-1][0] == ename:
                            float_caption_seen_stack.pop()
                        if not env_stack:
                            issues.append(
                                DiagnosticIssue(
                                    severity="error",
                                    source="static_ast",
                                    category="structure",
                                    code="ENV_UNMATCHED_END",
                                    file=rel_f,
                                    line=lno,
                                    message=f"Stray `\\end{{{ename}}}` with no matching `\\begin`.",
                                    root_cause="Closing an environment that was never opened.",
                                    fix_suggestion=f"Remove `\\end{{{ename}}}` or add the missing `\\begin{{{ename}}}`.",
                                    snippet=clean_ln.strip(),
                                )
                            )
                        else:
                            top_env, top_line = env_stack[-1]
                            if top_env == ename:
                                env_stack.pop()
                            else:
                                issues.append(
                                    DiagnosticIssue(
                                        severity="error",
                                        source="static_ast",
                                        category="structure",
                                        code="ENV_MISMATCH",
                                        file=rel_f,
                                        line=lno,
                                        message=f"`\\begin{{{top_env}}}` on line {top_line} ended by `\\end{{{ename}}}` on line {lno}.",
                                        root_cause="Improperly nested or unclosed LaTeX environment.",
                                        fix_suggestion=f"Close `\\end{{{top_env}}}` before `\\end{{{ename}}}`.",
                                        snippet=clean_ln.strip(),
                                    )
                                )
                                env_stack.pop()
                    idx = end_pos
                    continue

                in_math_env = any(e in MATH_ENVS for e, _ in env_stack)
                in_amp_env = any(e in AMPERSAND_LEGAL_ENVS for e, _ in env_stack)
                in_math = (
                    in_math_env
                    or (inline_math_open_line is not None)
                    or (display_bracket_open_line is not None)
                    or (paren_math_open_line is not None)
                )

                ch = scan_ln[idx]
                if ch == "\\":
                    if idx + 1 < ln_len:
                        nxt = scan_ln[idx + 1]
                        if nxt == "[":
                            display_bracket_open_line = lno
                            idx += 2
                            continue
                        if nxt == "]":
                            if display_bracket_open_line is None:
                                issues.append(
                                    DiagnosticIssue(
                                        severity="error",
                                        source="static_ast",
                                        category="math",
                                        code="UNMATCHED_DISPLAY_MATH_CLOSE",
                                        file=rel_f,
                                        line=lno,
                                        message="Unmatched display math closing `\\]`.",
                                        root_cause="`\\]` encountered without a preceding `\\[`.",
                                        fix_suggestion="Add matching `\\[` or remove stray `\\]`.",
                                        snippet=clean_ln.strip(),
                                    )
                                )
                            display_bracket_open_line = None
                            idx += 2
                            continue
                        if nxt == "(":
                            paren_math_open_line = lno
                            idx += 2
                            continue
                        if nxt == ")":
                            paren_math_open_line = None
                            idx += 2
                            continue
                        if not nxt.isalpha():
                            # Escaped symbol like \_, \%, \&, \{, \}, \$
                            idx += 2
                            continue
                        # Control word \command
                        m_cw = re.match(r"\\[a-zA-Z@]+", scan_ln[idx:])
                        if m_cw:
                            cmd_tok = m_cw.group(0)
                            if not in_math and not is_macro_def_line and MATH_ONLY_MACROS_RE.fullmatch(cmd_tok):
                                issues.append(
                                    DiagnosticIssue(
                                        severity="error",
                                        source="static_ast",
                                        category="math",
                                        code="MATH_MACRO_IN_TEXT",
                                        file=rel_f,
                                        line=lno,
                                        message=f"Math-only macro `{cmd_tok}` used outside math mode.",
                                        root_cause=f"`{cmd_tok}` triggers `! Missing $ inserted` when used directly in text mode.",
                                        fix_suggestion=f"Wrap the expression in inline math `${cmd_tok}...$`.",
                                        snippet=clean_ln.strip(),
                                    )
                                )
                            idx += len(cmd_tok)
                            continue
                    idx += 1
                    continue

                if ch == "$":
                    if idx + 1 < ln_len and scan_ln[idx + 1] == "$":
                        if inline_math_open_line is None:
                            inline_math_open_line = lno
                        else:
                            inline_math_open_line = None
                        idx += 2
                    else:
                        if inline_math_open_line is None:
                            inline_math_open_line = lno
                        else:
                            inline_math_open_line = None
                        idx += 1
                    continue

                if ch == "{":
                    brace_stack.append(lno)
                elif ch == "}":
                    if not brace_stack:
                        issues.append(
                            DiagnosticIssue(
                                severity="error",
                                source="static_ast",
                                category="structure",
                                code="BRACE_IMBALANCE_EXTRA_CLOSE",
                                file=rel_f,
                                line=lno,
                                message="Unmatched closing brace `}`.",
                                root_cause="More `}` than `{` encountered (`! Too many }'s`).",
                                fix_suggestion=f"Remove extra `}}` or add matching `{{` on/before line {lno}.",
                                snippet=clean_ln.strip(),
                            )
                        )
                    else:
                        brace_stack.pop()
                elif ch in {"_", "^"} and not in_math:
                    issues.append(
                        DiagnosticIssue(
                            severity="error",
                            source="static_ast",
                            category="math",
                            code="BARE_MATH_SUBSUP_IN_TEXT",
                            file=rel_f,
                            line=lno,
                            message=f"Unescaped `{ch}` used outside math mode.",
                            root_cause=f"Bare `{ch}` in prose or table text triggers `! Missing $ inserted`.",
                            fix_suggestion=(
                                f"Escape literal underscore as `\\_` (e.g., `param\\_name`) or wrap mathematical subscript/superscript in `$ ... $`."
                                if ch == "_"
                                else "Use `\\textasciicircum{}` for literal `^` or wrap mathematical exponent in `$ ... $`."
                            ),
                            snippet=clean_ln.strip(),
                        )
                    )
                elif ch == "#" and not is_macro_def_line:
                    issues.append(
                        DiagnosticIssue(
                            severity="error",
                            source="static_ast",
                            category="structure",
                            code="UNESCAPED_HASH",
                            file=rel_f,
                            line=lno,
                            message="Unescaped `#` outside macro definition.",
                            root_cause="Bare `#` is reserved for TeX macro parameter slots (`! You can't use 'macro parameter character #' in horizontal mode`).",
                            fix_suggestion="Escape literal hash symbol as `\\#`.",
                            snippet=clean_ln.strip(),
                        )
                    )
                elif ch == "&" and not in_amp_env:
                    issues.append(
                        DiagnosticIssue(
                            severity="error",
                            source="static_ast",
                            category="structure",
                            code="UNESCAPED_AMPERSAND_IN_TEXT",
                            file=rel_f,
                            line=lno,
                            message="Unescaped `&` used outside table/alignment environment.",
                            root_cause="Bare `&` in regular prose triggers `! Misplaced alignment tab character &`.",
                            fix_suggestion="Escape literal ampersand as `\\&`.",
                            snippet=clean_ln.strip(),
                        )
                    )
                idx += 1

        # End-of-file unclosed checks
        for unclosed_env, open_ln in reversed(env_stack):
            issues.append(
                DiagnosticIssue(
                    severity="error",
                    source="static_ast",
                    category="structure",
                    code="ENV_UNCLOSED",
                    file=rel_f,
                    line=open_ln,
                    message=f"Environment `\\begin{{{unclosed_env}}}` opened on line {open_ln} was never closed.",
                    root_cause=f"Reached end of `{rel_f}` without matching `\\end{{{unclosed_env}}}`.",
                    fix_suggestion=f"Add `\\end{{{unclosed_env}}}` before `\\end{{document}}`.",
                )
            )
        if inline_math_open_line is not None:
            issues.append(
                DiagnosticIssue(
                    severity="error",
                    source="static_ast",
                    category="math",
                    code="UNCLOSED_INLINE_MATH",
                    file=rel_f,
                    line=inline_math_open_line,
                    message=f"Inline math `$` opened on line {inline_math_open_line} was never closed.",
                    root_cause="Odd number of unescaped `$` delimiters before end of file.",
                    fix_suggestion=f"Close `$` opened on line {inline_math_open_line}.",
                )
            )
        if display_bracket_open_line is not None:
            issues.append(
                DiagnosticIssue(
                    severity="error",
                    source="static_ast",
                    category="math",
                    code="UNCLOSED_DISPLAY_MATH",
                    file=rel_f,
                    line=display_bracket_open_line,
                    message=f"Display math `\\[` opened on line {display_bracket_open_line} was never closed with `\\]`.",
                    root_cause="Missing `\\]` closing delimiter.",
                    fix_suggestion=f"Add `\\]` after the display equation opened on line {display_bracket_open_line}.",
                )
            )
        for open_brace_ln in brace_stack[-3:]:
            issues.append(
                DiagnosticIssue(
                    severity="error",
                    source="static_ast",
                    category="structure",
                    code="BRACE_IMBALANCE_UNCLOSED",
                    file=rel_f,
                    line=open_brace_ln,
                    message=f"Unclosed opening brace `{{` starting on line {open_brace_ln}.",
                    root_cause="Reached end of file with unclosed `{` (`Runaway argument?` / `! File ended while scanning use of ...`).",
                    fix_suggestion=f"Add matching `}}` for the group opened on line {open_brace_ln}.",
                )
            )

        # Tabular column alignment checks on this file
        issues.extend(analyze_tabular_blocks(rel_f, stripped_lines))

    # 4. Template required metadata checks (for main manuscript classes)
    main_rel = rel_path(resolved_main)
    cls_name_str = doc_class["name"] or ""
    if cls_name_str and cls_name_str not in {"standalone", "subfiles", "minimal"}:
        if not has_begin_doc or not has_end_doc:
            issues.append(
                DiagnosticIssue(
                    severity="error",
                    source="static_ast",
                    category="template",
                    code="MISSING_DOCUMENT_BODY",
                    file=main_rel,
                    line=1,
                    message="Manuscript is missing `\\begin{document}` or `\\end{document}`.",
                    root_cause="Fragment `.tex` cannot be compiled standalone without a complete `document` environment.",
                    fix_suggestion="Wrap manuscript body inside `\\begin{document} ... \\end{document}`.",
                )
            )
        missing_meta = []
        if not has_title:
            missing_meta.append("\\title{...}")
        if not has_author:
            missing_meta.append("\\author{...}")
        if has_title and not has_maketitle and cls_name_str not in {"beamer", "elsarticle", "revtex4-2"}:
            missing_meta.append("\\maketitle")
        if not has_abstract and cls_name_str not in {"beamer", "letter"}:
            missing_meta.append("abstract")
        if missing_meta:
            issues.append(
                DiagnosticIssue(
                    severity="warning",
                    source="static_ast",
                    category="template",
                    code="MISSING_TEMPLATE_METADATA",
                    file=main_rel,
                    line=doc_class["line"] or 1,
                    message=f"Template metadata item(s) missing or unrendered: {', '.join(missing_meta)}.",
                    root_cause="Academic manuscript templates typically require title, author, `\\maketitle`, and abstract.",
                    fix_suggestion=f"Add {', '.join(missing_meta)} (use explicit `[TBD]` placeholder if author info is redacted/pending).",
                )
            )

    # 5. Cross-reference & Bibliography closure checks
    bib_keys: set[str] = set(inline_bibitems)
    for bp in bib_files:
        b_keys, b_issues = parse_bib_file(bp, rel_path(bp))
        bib_keys |= b_keys
        issues.extend(b_issues)

    for ref_key, rfile, rline, rcmd in referenced_labels:
        if ref_key not in defined_labels:
            issues.append(
                DiagnosticIssue(
                    severity="error",
                    source="static_ast",
                    category="reference",
                    code="UNDEFINED_REF_LABEL",
                    file=rfile,
                    line=rline,
                    message=f"Dangling cross-reference `\\{rcmd}{{{ref_key}}}`: no `\\label{{{ref_key}}}` found in project.",
                    root_cause="Target `\\label` does not exist or has a mismatched prefix/spelling, producing `??` in compiled PDF.",
                    fix_suggestion=(
                        f"Add `\\label{{{ref_key}}}` to the target figure/table/equation/section, or update `\\{rcmd}{{{ref_key}}}` "
                        f"(available labels: {', '.join(sorted(list(defined_labels.keys()))[:8]) or 'none'})."
                    ),
                )
            )

    for cite_key, cfile, cline, ccmd in cited_keys:
        if cite_key not in bib_keys:
            issues.append(
                DiagnosticIssue(
                    severity="error",
                    source="static_ast",
                    category="bibliography",
                    code="UNDEFINED_CITE_KEY",
                    file=cfile,
                    line=cline,
                    message=f"Missing bibliography key `\\{ccmd}{{{cite_key}}}`: not found in any `.bib` file or `\\bibitem`.",
                    root_cause="Citation key is absent from `.bib` database (or `.bib` file was never linked), producing `[?]` in compiled PDF.",
                    fix_suggestion=(
                        f"Add entry `{cite_key}` to `{', '.join(rel_path(b) for b in bib_files) or 'refs.bib'}` "
                        f"or correct the key (available keys: {', '.join(sorted(list(bib_keys))[:8]) or 'none'})."
                    ),
                )
            )

    # 6. Optional fact alignment against original source draft
    fact_check_summary: dict[str, Any] = {"checked": False}
    if source_draft is not None:
        fact_check_summary, fact_issues = check_fact_alignment(source_draft, tex_contents)
        issues.extend(fact_issues)

    # 7. Parse `.log` and `.blg` files (explicit or auto-discovered)
    discovered_logs: list[Path] = []
    if log_files:
        for lf in log_files:
            if lf.exists():
                discovered_logs.append(lf.resolve())
    else:
        auto_log = resolved_main.with_suffix(".log")
        if auto_log.exists():
            discovered_logs.append(auto_log.resolve())

    log_summaries: list[dict[str, Any]] = []
    for lf in discovered_logs:
        if lf.suffix.lower() == ".blg":
            issues.extend(parse_blg_log(lf))
        else:
            parsed_log = parse_tex_log(lf, project_dir)
            if parsed_log["parsed"]:
                issues.extend(parsed_log["issues"])
                log_summaries.append(
                    {"log_file": rel_path(lf), **parsed_log["summary"]}
                )
            blg_companion = lf.with_suffix(".blg")
            if blg_companion.exists() and blg_companion.resolve() not in discovered_logs:
                issues.extend(parse_blg_log(blg_companion))

    # Deduplicate identical (source, code, file, line) entries & sort deterministically
    deduped_issues: list[DiagnosticIssue] = []
    seen_keys: set[tuple[str, str, str, int, str]] = set()
    sev_rank = {"error": 0, "warning": 1, "info": 2}
    for iss in issues:
        k = (iss.source, iss.code, iss.file, iss.line, iss.message)
        if k not in seen_keys:
            seen_keys.add(k)
            deduped_issues.append(iss)

    deduped_issues.sort(
        key=lambda x: (
            sev_rank.get(x.severity, 9),
            1 if x.is_cascaded_derivative else 0,
            x.file,
            x.line,
            x.code,
        )
    )

    static_errors = [i for i in deduped_issues if i.severity == "error" and i.source in {"static_ast", "bib_parser"}]
    log_errors = [i for i in deduped_issues if i.severity == "error" and i.source in {"tex_log", "bibtex_log"}]
    all_errors = [i for i in deduped_issues if i.severity == "error"]
    all_warnings = [i for i in deduped_issues if i.severity == "warning"]
    root_cause_errors = [i for i in all_errors if not i.is_cascaded_derivative]

    by_category: dict[str, int] = {}
    for iss in deduped_issues:
        by_category[iss.category] = by_category.get(iss.category, 0) + 1

    recommended_engine = "pdflatex"
    if (
        has_cjk_chars
        or (doc_class["name"] or "").startswith("ctex")
        or bool({"ctex", "xeCJK", "fontspec"} & set(pkg_first_seen.keys()))
    ):
        recommended_engine = "xelatex"
    elif "luatexja" in pkg_first_seen:
        recommended_engine = "lualatex"

    bib_tool = None
    if "biblatex" in pkg_first_seen:
        b_opts = pkg_first_seen["biblatex"].get("options", "")
        bib_tool = "bibtex" if "backend=bibtex" in b_opts else "biber"
    elif bib_files:
        bib_tool = "bibtex"

    return {
        "status": "clean" if len(all_errors) == 0 else "issues_found",
        "project_dir": project_dir.as_posix(),
        "main_tex": main_rel,
        "recommended_engine": recommended_engine,
        "recommended_bib_tool": bib_tool,
        "topology": {
            "document_class": doc_class,
            "tex_files": [rel_path(p) for p in visited_tex],
            "included_edges": included_edges,
            "bib_files": [rel_path(b) for b in bib_files],
            "graphics_refs": graphics_refs,
            "packages": packages_loaded,
            "defined_labels": sorted(defined_labels.keys()),
            "referenced_labels": sorted({r[0] for r in referenced_labels}),
            "defined_bib_keys": sorted(bib_keys),
            "cited_keys": sorted({c[0] for c in cited_keys}),
            "has_cjk_characters": has_cjk_chars,
        },
        "summary": {
            "total_issue_count": len(deduped_issues),
            "error_count": len(all_errors),
            "root_cause_error_count": len(root_cause_errors),
            "static_error_count": len(static_errors),
            "log_error_count": len(log_errors),
            "warning_count": len(all_warnings),
            "undefined_ref_count": sum(
                1 for i in deduped_issues if i.code in {"UNDEFINED_REF_LABEL", "LOG_UNDEFINED_REFERENCE"}
            ),
            "undefined_cite_count": sum(
                1 for i in deduped_issues if i.code in {"UNDEFINED_CITE_KEY", "LOG_UNDEFINED_CITATION", "BLG_MISSING_DB_ENTRY"}
            ),
            "issues_by_category": by_category,
        },
        "log_analysis": log_summaries,
        "fact_alignment": fact_check_summary,
        "issues": [asdict(i) for i in deduped_issues],
    }


def render_markdown_report(report: dict[str, Any]) -> str:
    s = report["summary"]
    topo = report.get("topology", {})
    lines = [
        "# LaTeX Project Diagnosis Report",
        "",
        f"- **Status**: `{report['status']}`",
        f"- **Main TeX**: `{report.get('main_tex')}`",
        f"- **Document Class**: `{(topo.get('document_class') or {}).get('name') or 'unknown'}`",
        f"- **Recommended Engine**: `{report.get('recommended_engine')}` (Bib tool: `{report.get('recommended_bib_tool') or 'none'}`)",
        f"- **Scanned Files**: `{len(topo.get('tex_files', []))}` `.tex`, `{len(topo.get('bib_files', []))}` `.bib`, `{len(topo.get('graphics_refs', []))}` figure refs",
        f"- **Errors**: `{s['error_count']}` total (`{s.get('root_cause_error_count', s['error_count'])}` primary root causes; `{s.get('static_error_count', 0)}` static AST, `{s.get('log_error_count', 0)}` compile log)",
        f"- **Warnings**: `{s['warning_count']}`",
        "",
        "## Prioritized Issues & Fixes",
        "",
    ]
    issues = report.get("issues", [])
    if not issues:
        lines.append("No static, cross-reference, bibliography, or compile-log issues detected.")
    else:
        for idx, iss in enumerate(issues, start=1):
            cascade_note = (
                f" *(cascaded from line {iss['cascaded_from_line']})*"
                if iss.get("is_cascaded_derivative")
                else ""
            )
            lines.append(
                f"### {idx}. [{iss['severity'].upper()}] `{iss['code']}` at `{iss['file']}:{iss['line']}`{cascade_note}"
            )
            lines.append(f"- **Category / Source**: `{iss['category']}` / `{iss['source']}`")
            lines.append(f"- **Symptom**: {iss['message']}")
            lines.append(f"- **Root Cause**: {iss['root_cause']}")
            lines.append(f"- **Fix Suggestion**: {iss['fix_suggestion']}")
            if iss.get("snippet"):
                lines.append(f"- **Snippet**: `{iss['snippet']}`")
            lines.append("")
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Static multi-file LaTeX AST/package/table/ref/bib analyzer and .log/.blg root-cause parser."
    )
    parser.add_argument("--project-dir", default=None, help="Root directory of the LaTeX project.")
    parser.add_argument("--main-tex", default=None, help="Explicit path to main .tex file.")
    parser.add_argument(
        "--log-file",
        action="append",
        default=[],
        help="Optional .log or .blg file(s) to parse alongside static source.",
    )
    parser.add_argument(
        "--source-draft",
        default=None,
        help="Optional original fact draft (.md/.txt/.json) to check numeric/unit fidelity.",
    )
    parser.add_argument(
        "--engine",
        choices=["auto", "pdflatex", "xelatex", "lualatex"],
        default="auto",
        help="Target TeX engine for compatibility checks.",
    )
    parser.add_argument("--out-json", default=None, help="Path to write structured diagnosis_report.json.")
    parser.add_argument("--out-md", default=None, help="Path to write human-readable diagnosis_report.md.")
    args = parser.parse_args()

    main_tex_path = Path(args.main_tex) if args.main_tex else None
    if args.project_dir:
        proj_dir = Path(args.project_dir)
    elif main_tex_path is not None:
        proj_dir = main_tex_path.parent
    else:
        proj_dir = Path.cwd()

    log_paths = [Path(p) for p in args.log_file]
    src_draft = Path(args.source_draft) if args.source_draft else None

    report = diagnose_project(
        project_dir=proj_dir,
        main_tex=main_tex_path,
        log_files=log_paths,
        source_draft=src_draft,
        target_engine=args.engine,
    )

    if args.out_json:
        out_j = Path(args.out_json)
        out_j.parent.mkdir(parents=True, exist_ok=True)
        out_j.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    if args.out_md:
        out_m = Path(args.out_md)
        out_m.parent.mkdir(parents=True, exist_ok=True)
        out_m.write_text(render_markdown_report(report), encoding="utf-8")

    print(
        json.dumps(
            {
                "status": report["status"],
                "main_tex": report["main_tex"],
                "recommended_engine": report.get("recommended_engine"),
                "summary": report["summary"],
                "out_json": Path(args.out_json).as_posix() if args.out_json else None,
                "out_md": Path(args.out_md).as_posix() if args.out_md else None,
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
