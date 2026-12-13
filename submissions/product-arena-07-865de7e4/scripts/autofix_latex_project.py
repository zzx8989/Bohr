#!/usr/bin/env python3
"""Deterministic, provably safe LaTeX auto-fixer with per-line changelog and unified diff.

Applies ONLY mechanical, semantics-preserving repairs:
  - Package load order repair (`hyperref` / `cleveref` / conflicting ordering)
  - Missing standard package injection (`booktabs`, `tabularx`, `amsmath`, `graphicx`, etc.)
  - CJK package injection (`\\usepackage[UTF8]{ctex}`) when CJK text lacks CJK support
  - Float `\\label` before `\\caption` reordering (prevents wrong section-number `\\ref`)
  - Text-mode escaping of bare `_`, `&`, `#` outside math/verbatim/identifiers/macros
  - BibTeX missing trailing comma repair (`BIB_SYNTAX_MISSING_COMMA`)

Never invents missing citations, labels, figures, or table data; instead produces a
crisp `remaining_issues.md` checklist for human/LLM semantic editing plus `changes.diff`.
"""

from __future__ import annotations

import sys

sys.dont_write_bytecode = True

import argparse
import difflib
import json
import re
import shutil
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from diagnose_latex_project import (  # noqa: E402
    AMPERSAND_LEGAL_ENVS,
    MATH_ENVS,
    PACKAGES_ALLOWED_AFTER_HYPERREF,
    PACKAGES_MUST_PRECEDE_HYPERREF,
    SPECIAL_SYNTAX_ENVS,
    diagnose_project,
    find_main_tex,
    mask_non_prose_identifiers,
    parse_bib_file,
    render_markdown_report,
    strip_latex_comment,
)

HARBOR_META_FILES = {
    "task.md",
    "case.json",
    "result.json",
    "skill.md",
    "submission.md",
    "readme.md",
    "instructions.md",
    "prompt.md",
    "rubric.md",
    "guidelines.md",
}

STALE_AUX_SUFFIXES = {
    ".aux",
    ".bbl",
    ".blg",
    ".bcf",
    ".run.xml",
    ".toc",
    ".lof",
    ".lot",
    ".out",
    ".fls",
    ".fdb_latexmk",
    ".nav",
    ".snm",
    ".vrb",
    ".xdv",
    ".dvi",
    ".log",
    ".synctex",
}

ENV_TOKEN_RE = re.compile(r"\\(begin|end)\s*\{([^}]+)\}")
NEWCMD_RE = re.compile(
    r"\\(?:newcommand\*?|renewcommand\*?|providecommand\*?|DeclareRobustCommand\*?|"
    r"newenvironment\*?|renewenvironment\*?|def|edef|gdef|xdef|DeclareMathOperator\*?)\b"
)
SINGLE_USEPKG_RE = re.compile(r"^(\s*)\\usepackage(?:\s*\[([^\]]*)\])?\s*\{([^},]+)\}(\s*(?:%.*)?)$")


LATEX_ASSET_SUFFIXES = {
    ".tex",
    ".bib",
    ".cls",
    ".sty",
    ".bst",
    ".bbx",
    ".cbx",
    ".csl",
    ".def",
    ".cfg",
    ".fd",
    ".clo",
    ".ltx",
    ".ist",
    ".glo",
    ".idx",
    ".csv",
    ".dat",
    ".tsv",
    ".pgf",
    ".tikz",
    ".png",
    ".jpg",
    ".jpeg",
    ".tif",
    ".tiff",
    ".gif",
    ".eps",
    ".svg",
    ".pdf",
}

REFERENCED_TEXT_RE = re.compile(
    r"\\(?:input|include|lstinputlisting|verbatiminput|pgfplotstableread|csvreader)(?:\s*\[[^\]]*\])?\s*\{([^}]+)\}"
)


def _find_referenced_txt_files(src_dir: Path) -> set[str]:
    refs: set[str] = set()
    for tex_f in src_dir.rglob("*.tex"):
        if "__pycache__" in tex_f.parts:
            continue
        try:
            txt = tex_f.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        for m in REFERENCED_TEXT_RE.finditer(txt):
            target = m.group(1).strip().replace("\\", "/")
            if target.lower().endswith(".txt"):
                refs.add(target.lower())
                refs.add(Path(target).name.lower())
    return refs


def copy_clean_project(src_dir: Path, dst_dir: Path, main_stem: str | None) -> list[str]:
    """Copy editable LaTeX project files to `dst_dir`, excluding Harbor meta, fact drafts, and stale aux artifacts."""
    src_dir = src_dir.resolve()
    dst_dir = dst_dir.resolve()
    if src_dir == dst_dir:
        return []
    dst_dir.mkdir(parents=True, exist_ok=True)
    has_bib_sources = any(p.is_file() and p.suffix.lower() == ".bib" for p in src_dir.rglob("*"))
    referenced_txts = _find_referenced_txt_files(src_dir)
    copied: list[str] = []
    for item in sorted(src_dir.rglob("*")):
        if not item.is_file():
            continue
        if "__pycache__" in item.parts or ".git" in item.parts:
            continue
        rel = item.relative_to(src_dir)
        rel_low = rel.as_posix().lower()
        name_low = item.name.lower()
        ext_low = item.suffix.lower()
        if len(rel.parts) == 1 and name_low in HARBOR_META_FILES:
            continue
        if name_low.endswith(".synctex.gz") or name_low.endswith(".log.txt"):
            continue
        # Preserve prebuilt .bbl when no .bib source exists; copy .txt only if referenced by a .tex file
        allow_bbl = ext_low == ".bbl" and not has_bib_sources
        allow_txt = ext_low == ".txt" and (rel_low in referenced_txts or name_low in referenced_txts)
        if ext_low not in LATEX_ASSET_SUFFIXES and not allow_bbl and not allow_txt:
            continue
        if ext_low in STALE_AUX_SUFFIXES and not allow_bbl:
            continue
        # Skip stale root compiled PDF matching main_stem, while keeping vector figure PDFs
        if main_stem and len(rel.parts) == 1 and name_low == f"{main_stem.lower()}.pdf":
            continue
        target = dst_dir / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(item, target)
        copied.append(rel.as_posix())
    return copied


def fix_preamble_packages(
    lines: list[str],
    rel_file: str,
    missing_pkgs: list[str],
    needs_cjk: bool,
    changelog: list[dict[str, Any]],
) -> list[str]:
    """Reorder hyperref/cleveref/conflicting packages and inject missing standard packages."""
    begin_doc_idx = next((i for i, ln in enumerate(lines) if "\\begin{document}" in strip_latex_comment(ln)), None)
    if begin_doc_idx is None:
        return lines

    preamble = list(lines[:begin_doc_idx])
    body = lines[begin_doc_idx:]

    # Track single-package lines in preamble
    pkg_lines: list[tuple[int, str, str]] = []
    loaded_names: set[str] = set()
    for idx, ln in enumerate(preamble):
        clean = strip_latex_comment(ln)
        m_multi = re.search(r"\\usepackage(?:\s*\[[^\]]*\])?\s*\{([^}]+)\}", clean)
        if m_multi:
            for pk in m_multi.group(1).split(","):
                if pk.strip():
                    loaded_names.add(pk.strip())
        m = SINGLE_USEPKG_RE.match(ln)
        if m:
            pkg_lines.append((idx, m.group(3).strip(), ln))

    # 1. Inject missing standard packages / CJK before hyperref (except cleveref after hyperref)
    to_add_before_hyp: list[str] = []
    to_add_after_hyp: list[str] = []
    if needs_cjk and not ({"ctex", "xeCJK", "CJKutf8", "luatexja"} & loaded_names):
        to_add_before_hyp.append("\\usepackage[UTF8]{ctex}")
        loaded_names.add("ctex")
        changelog.append(
            {
                "file": rel_file,
                "line": 1,
                "rule_code": "FIX_CJK_PACKAGE_DECLARATION",
                "before": "(missing CJK package)",
                "after": "\\usepackage[UTF8]{ctex}",
                "rationale": "Added UTF-8 CJK support package for Chinese text (compile with xelatex).",
            }
        )

    for pkg in missing_pkgs:
        if pkg in loaded_names:
            continue
        stmt = f"\\usepackage{{{pkg}}}"
        if pkg in PACKAGES_ALLOWED_AFTER_HYPERREF:
            to_add_after_hyp.append(stmt)
        else:
            to_add_before_hyp.append(stmt)
        loaded_names.add(pkg)
        changelog.append(
            {
                "file": rel_file,
                "line": 1,
                "rule_code": f"FIX_MISSING_PACKAGE_{pkg.upper()}",
                "before": f"(missing {pkg})",
                "after": stmt,
                "rationale": f"Injected `{stmt}` required by macros/environments used in manuscript body.",
            }
        )

    if to_add_before_hyp or to_add_after_hyp:
        insert_pos = next(
            (i for i, ln in enumerate(preamble) if re.search(r"\\usepackage(?:\s*\[[^\]]*\])?\s*\{hyperref\}", strip_latex_comment(ln))),
            None,
        )
        if insert_pos is None:
            last_pkg = max(
                (i for i, ln in enumerate(preamble) if re.search(r"\\(?:usepackage|documentclass)", strip_latex_comment(ln))),
                default=0,
            )
            preamble = preamble[: last_pkg + 1] + to_add_before_hyp + to_add_after_hyp + preamble[last_pkg + 1 :]
        else:
            preamble = (
                preamble[:insert_pos]
                + to_add_before_hyp
                + [preamble[insert_pos]]
                + to_add_after_hyp
                + preamble[insert_pos + 1 :]
            )

    # 2. Reorder hyperref and cleveref/after-hyperref packages if out of order
    hyp_indices = [
        i for i, ln in enumerate(preamble)
        if (m := SINGLE_USEPKG_RE.match(ln)) and m.group(3).strip() == "hyperref"
    ]
    if hyp_indices:
        hyp_idx = hyp_indices[0]
        # Find packages that MUST precede hyperref but appear after it
        late_before_pkgs = [
            i for i, ln in enumerate(preamble)
            if i > hyp_idx
            and (m := SINGLE_USEPKG_RE.match(ln))
            and m.group(3).strip() in PACKAGES_MUST_PRECEDE_HYPERREF
        ]
        # Find packages allowed AFTER hyperref (like cleveref) that appear BEFORE it
        early_after_pkgs = [
            i for i, ln in enumerate(preamble)
            if i < hyp_idx
            and (m := SINGLE_USEPKG_RE.match(ln))
            and m.group(3).strip() in PACKAGES_ALLOWED_AFTER_HYPERREF
        ]
        if late_before_pkgs or early_after_pkgs:
            hyp_line = preamble[hyp_idx]
            early_lines = [preamble[i] for i in early_after_pkgs]
            late_lines = [preamble[i] for i in late_before_pkgs]
            remove_set = {hyp_idx} | set(early_after_pkgs) | set(late_before_pkgs)
            kept = [ln for i, ln in enumerate(preamble) if i not in remove_set]
            # Insert late_lines, then hyperref, then early_lines right after last remaining \usepackage
            anchor = max(
                (i for i, ln in enumerate(kept) if re.search(r"\\(?:usepackage|documentclass)", strip_latex_comment(ln))),
                default=len(kept) - 1,
            )
            preamble = kept[: anchor + 1] + late_lines + [hyp_line] + early_lines + kept[anchor + 1 :]
            changelog.append(
                {
                    "file": rel_file,
                    "line": hyp_idx + 1,
                    "rule_code": "FIX_PKG_ORDER_HYPERREF_CLEVEREF",
                    "before": "; ".join(x.strip() for x in early_lines + [hyp_line] + late_lines),
                    "after": "; ".join(x.strip() for x in late_lines + [hyp_line] + early_lines),
                    "rationale": "Reordered preamble so standard packages load before `hyperref` and `cleveref`/post-hyperref packages load after `hyperref`.",
                }
            )

    return preamble + body


def fix_label_before_caption(lines: list[str], rel_file: str, changelog: list[dict[str, Any]]) -> list[str]:
    """Move standalone `\\label{...}` appearing before `\\caption{...}` inside a float right after `\\caption`."""
    out = list(lines)
    i = 0
    n = len(out)
    while i < n:
        m_b = re.search(r"\\begin\{(figure\*?|table\*?)\}", strip_latex_comment(out[i]))
        if not m_b:
            i += 1
            continue
        env_name = m_b.group(1)
        j = i + 1
        end_idx = None
        while j < n:
            if re.search(rf"\\end\{{{re.escape(env_name)}\}}", strip_latex_comment(out[j])):
                end_idx = j
                break
            j += 1
        if end_idx is None:
            i += 1
            continue

        cap_start = None
        cap_end = None
        label_idx = None
        for k in range(i + 1, end_idx):
            clean = strip_latex_comment(out[k]).strip()
            if label_idx is None and cap_start is None and re.fullmatch(r"\\label\{[^}]+\}", clean):
                label_idx = k
            if cap_start is None and "\\caption" in clean:
                cap_start = k
                # Find balanced closing brace of \caption{...}
                depth = 0
                seen_open = False
                for c_idx in range(k, end_idx):
                    for ch in strip_latex_comment(out[c_idx]):
                        if ch == "{":
                            depth += 1
                            seen_open = True
                        elif ch == "}":
                            depth -= 1
                    if seen_open and depth <= 0:
                        cap_end = c_idx
                        break
                if cap_end is None:
                    cap_end = k
                break

        if label_idx is not None and cap_end is not None and label_idx < cap_start:
            lbl_line = out.pop(label_idx)
            # cap_end shifted left by 1 after pop
            out.insert(cap_end, lbl_line)
            changelog.append(
                {
                    "file": rel_file,
                    "line": label_idx + 1,
                    "rule_code": "FIX_LABEL_BEFORE_CAPTION",
                    "before": lbl_line.strip(),
                    "after": f"Moved `{lbl_line.strip()}` after `\\caption` (line {cap_end + 1})",
                    "rationale": "In LaTeX floats, `\\label` must follow `\\caption` so `\\ref` binds to the figure/table counter rather than the enclosing section.",
                }
            )
            i = end_idx + 1
        else:
            i = end_idx + 1
    return out


def fix_text_special_chars(
    lines: list[str],
    rel_file: str,
    uses_underscore_pkg: bool,
    changelog: list[dict[str, Any]],
) -> list[str]:
    """Safely escape bare `_`, `&`, `#` in text mode outside math, verbatim, identifiers, and macros."""
    out_lines: list[str] = []
    env_stack: list[tuple[str, int]] = []
    brace_depth = 0
    in_verbatim: str | None = None
    inline_math = False
    display_bracket = False
    paren_math = False
    macro_def_start_depth: int | None = None

    for lno, raw_ln in enumerate(lines, start=1):
        if in_verbatim is not None:
            if re.search(rf"\\end\s*\{{\s*{re.escape(in_verbatim)}\s*\}}", raw_ln):
                in_verbatim = None
            out_lines.append(raw_ln)
            continue

        clean_ln = strip_latex_comment(raw_ln)
        comment_tail = raw_ln[len(clean_ln) :]
        m_vstart = re.search(r"\\begin\s*\{\s*(verbatim\*?|lstlisting|minted|comment|filecontents\*?)\s*\}", clean_ln)
        if m_vstart:
            venv = m_vstart.group(1)
            if not re.search(rf"\\end\s*\{{\s*{re.escape(venv)}\s*\}}", clean_ln[m_vstart.end() :]):
                in_verbatim = venv
            out_lines.append(raw_ln)
            continue

        if not clean_ln.strip():
            inline_math = False
            out_lines.append(raw_ln)
            continue

        scan_ln = mask_non_prose_identifiers(clean_ln)
        is_macro_line = bool(NEWCMD_RE.search(clean_ln))
        if is_macro_line and macro_def_start_depth is None:
            macro_def_start_depth = brace_depth
        in_macro = is_macro_line or (macro_def_start_depth is not None)

        env_map = {m.start(): (m.end(), m.group(1), m.group(2).strip()) for m in ENV_TOKEN_RE.finditer(clean_ln)}
        escape_positions: list[tuple[int, str]] = []

        idx = 0
        ln_len = len(scan_ln)
        while idx < ln_len:
            if idx in env_map:
                end_pos, kind, ename = env_map[idx]
                if kind == "begin":
                    env_stack.append((ename, lno))
                elif env_stack and env_stack[-1][0] == ename:
                    env_stack.pop()
                idx = end_pos
                continue

            in_math_env = any(e in MATH_ENVS for e, _ in env_stack)
            in_special = any(e in SPECIAL_SYNTAX_ENVS for e, _ in env_stack)
            in_amp_env = any(e in AMPERSAND_LEGAL_ENVS for e, _ in env_stack)
            in_math = in_math_env or inline_math or display_bracket or paren_math

            ch = scan_ln[idx]
            if ch == "\\":
                if idx + 1 < ln_len:
                    nxt = scan_ln[idx + 1]
                    if nxt == "[":
                        display_bracket = True
                        idx += 2
                        continue
                    if nxt == "]":
                        display_bracket = False
                        idx += 2
                        continue
                    if nxt == "(":
                        paren_math = True
                        idx += 2
                        continue
                    if nxt == ")":
                        paren_math = False
                        idx += 2
                        continue
                    if not nxt.isalpha():
                        idx += 2
                        continue
                    m_cw = re.match(r"\\[a-zA-Z@]+", scan_ln[idx:])
                    if m_cw:
                        idx += len(m_cw.group(0))
                        continue
                idx += 1
                continue

            if ch == "$":
                if idx + 1 < ln_len and scan_ln[idx + 1] == "$":
                    inline_math = not inline_math
                    idx += 2
                else:
                    inline_math = not inline_math
                    idx += 1
                continue

            if ch == "{":
                brace_depth += 1
            elif ch == "}":
                brace_depth = max(0, brace_depth - 1)
            elif ch == "_" and not in_math and not in_special and not uses_underscore_pkg:
                escape_positions.append((idx, "FIX_BARE_UNDERSCORE_IN_TEXT"))
            elif ch == "&" and not in_amp_env and not in_macro:
                escape_positions.append((idx, "FIX_UNESCAPED_AMPERSAND_IN_TEXT"))
            elif ch == "#" and not in_macro and not in_special:
                escape_positions.append((idx, "FIX_UNESCAPED_HASH_IN_TEXT"))

            idx += 1

        if macro_def_start_depth is not None and brace_depth <= macro_def_start_depth:
            macro_def_start_depth = None

        if escape_positions:
            new_clean = clean_ln
            for pos_i, _ in reversed(escape_positions):
                new_clean = new_clean[:pos_i] + "\\" + new_clean[pos_i:]
            new_raw = new_clean + comment_tail
            codes = sorted({c for _, c in escape_positions})
            changelog.append(
                {
                    "file": rel_file,
                    "line": lno,
                    "rule_code": ",".join(codes),
                    "before": raw_ln.strip(),
                    "after": new_raw.strip(),
                    "rationale": f"Escaped {len(escape_positions)} bare LaTeX special character(s) outside math/identifier contexts.",
                }
            )
            out_lines.append(new_raw)
        else:
            out_lines.append(raw_ln)

    return out_lines


def fix_bib_missing_commas(
    bib_path: Path, rel_file: str, changelog: list[dict[str, Any]], skipped_non_utf8: list[str]
) -> None:
    raw_bytes = bib_path.read_bytes()
    try:
        raw_text = raw_bytes.decode("utf-8-sig")
    except UnicodeDecodeError:
        skipped_non_utf8.append(rel_file)
        return
    had_crlf = "\r\n" in raw_text
    _, bib_issues = parse_bib_file(bib_path, rel_file)
    comma_lines = sorted({iss.line for iss in bib_issues if iss.code == "BIB_SYNTAX_MISSING_COMMA"})
    if not comma_lines:
        return
    lines = raw_text.splitlines()
    changed = False
    for ln_no in comma_lines:
        idx = ln_no - 1
        if 0 <= idx < len(lines):
            orig = lines[idx]
            stripped = orig.rstrip()
            if stripped and not stripped.endswith(","):
                lines[idx] = stripped + ","
                changed = True
                changelog.append(
                    {
                        "file": rel_file,
                        "line": ln_no,
                        "orig_line": ln_no,
                        "rule_code": "FIX_BIB_MISSING_COMMA",
                        "before": orig.strip(),
                        "after": lines[idx].strip(),
                        "rationale": "Appended missing trailing comma in BibTeX entry/field.",
                    }
                )
    if changed:
        nl = "\r\n" if had_crlf else "\n"
        with bib_path.open("w", encoding="utf-8", newline="") as fh:
            fh.write(nl.join(lines) + nl)


def compute_unified_diff(orig_dir: Path, fixed_dir: Path) -> str:
    diffs: list[str] = []
    for f_path in sorted(fixed_dir.rglob("*")):
        if not f_path.is_file() or f_path.suffix.lower() not in {".tex", ".bib", ".cls", ".sty"}:
            continue
        rel = f_path.relative_to(fixed_dir)
        o_path = orig_dir / rel
        new_lines = f_path.read_text(encoding="utf-8", errors="replace").splitlines(keepends=True)
        old_lines = (
            o_path.read_text(encoding="utf-8", errors="replace").splitlines(keepends=True)
            if o_path.exists()
            else []
        )
        if old_lines != new_lines:
            diffs.extend(
                difflib.unified_diff(
                    old_lines,
                    new_lines,
                    fromfile=f"a/{rel.as_posix()}",
                    tofile=f"b/{rel.as_posix()}",
                    n=2,
                )
            )
    return "".join(diffs)


def main() -> int:
    parser = argparse.ArgumentParser(description="Apply provably safe deterministic LaTeX fixes and emit diff + remaining issues.")
    parser.add_argument("--project-dir", required=True, help="Source LaTeX project directory (e.g. /input).")
    parser.add_argument("--out-dir", required=True, help="Destination editable LaTeX project directory (e.g. /app/output/latex_project).")
    parser.add_argument("--main-tex", default=None, help="Optional explicit main .tex path.")
    parser.add_argument("--log-file", action="append", default=[], help="Optional existing .log/.blg file(s).")
    parser.add_argument("--out-changelog", default=None, help="Path to write autofix_changelog.json.")
    parser.add_argument("--out-diff", default=None, help="Path to write unified changes.diff.")
    parser.add_argument("--out-remaining-md", default=None, help="Path to write remaining_issues.md.")
    args = parser.parse_args()

    src_dir = Path(args.project_dir).resolve()
    dst_dir = Path(args.out_dir).resolve()
    explicit_main = Path(args.main_tex).resolve() if args.main_tex else None
    pre_main = find_main_tex(src_dir, explicit_main)

    copied = copy_clean_project(src_dir, dst_dir, pre_main.stem if pre_main else None)
    dst_main = (dst_dir / pre_main.relative_to(src_dir)) if (pre_main and src_dir != dst_dir) else pre_main

    pre_diag = diagnose_project(
        project_dir=dst_dir,
        main_tex=dst_main,
        log_files=[Path(p) for p in args.log_file],
    )
    changelog: list[dict[str, Any]] = []

    if pre_diag.get("project_mode") == "repair_existing_tex":
        topo = pre_diag.get("topology") or {}
        tex_files = topo.get("tex_files") or []
        bib_files = topo.get("bib_files") or []
        loaded_names = {p["name"] for p in topo.get("packages") or []}
        uses_underscore = "underscore" in loaded_names

        missing_pkgs = [
            iss["code"].replace("MISSING_PACKAGE_", "").lower()
            for iss in pre_diag.get("issues") or []
            if iss.get("code", "").startswith("MISSING_PACKAGE_")
        ]
        needs_cjk = any(iss.get("code") == "CJK_MISSING_PACKAGE_OR_ENGINE" for iss in pre_diag.get("issues") or [])

        main_rel = pre_diag.get("main_tex")
        skipped_non_utf8: list[str] = []
        for rel_f in tex_files:
            f_path = dst_dir / rel_f
            if not f_path.exists():
                continue
            raw_bytes = f_path.read_bytes()
            try:
                raw_text = raw_bytes.decode("utf-8-sig")
            except UnicodeDecodeError:
                skipped_non_utf8.append(rel_f)
                continue
            had_crlf = "\r\n" in raw_text
            raw_lines = raw_text.splitlines()
            lines = raw_lines
            preamble_delta = 0
            if rel_f == main_rel:
                lines = fix_preamble_packages(lines, rel_f, missing_pkgs, needs_cjk, changelog)
                preamble_delta = len(lines) - len(raw_lines)
            before_body_idx = len(changelog)
            lines = fix_label_before_caption(lines, rel_f, changelog)
            lines = fix_text_special_chars(lines, rel_f, uses_underscore, changelog)
            for entry in changelog[before_body_idx:]:
                if isinstance(entry.get("line"), int):
                    entry["orig_line"] = max(1, entry["line"] - preamble_delta)
            if lines != raw_lines:
                nl = "\r\n" if had_crlf else "\n"
                with f_path.open("w", encoding="utf-8", newline="") as fh:
                    fh.write(nl.join(lines) + nl)

        for rel_b in bib_files:
            bp = dst_dir / rel_b
            if bp.exists():
                fix_bib_missing_commas(bp, rel_b, changelog, skipped_non_utf8)
    else:
        skipped_non_utf8 = []

    post_diag = diagnose_project(project_dir=dst_dir, main_tex=dst_main)
    diff_text = compute_unified_diff(src_dir, dst_dir)

    summary_payload = {
        "status": "autofixed",
        "project_mode": post_diag.get("project_mode"),
        "source_dir": src_dir.as_posix(),
        "out_dir": dst_dir.as_posix(),
        "copied_files_count": len(copied),
        "autofixes_applied_count": len(changelog),
        "skipped_non_utf8_files": skipped_non_utf8,
        "before_static_errors": pre_diag["summary"].get("static_error_count", 0),
        "after_static_errors": post_diag["summary"].get("static_error_count", 0),
        "after_warnings": post_diag["summary"].get("warning_count", 0),
        "remaining_issues": post_diag.get("issues", []),
        "changelog": changelog,
    }

    if args.out_changelog:
        p = Path(args.out_changelog)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(summary_payload, ensure_ascii=False, indent=2), encoding="utf-8")
    if args.out_diff:
        p = Path(args.out_diff)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(diff_text, encoding="utf-8")
    if args.out_remaining_md:
        p = Path(args.out_remaining_md)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(render_markdown_report(post_diag), encoding="utf-8")

    print(
        json.dumps(
            {
                "status": "autofixed",
                "out_dir": dst_dir.as_posix(),
                "main_tex": post_diag.get("main_tex"),
                "autofixes_applied": len(changelog),
                "before_static_errors": pre_diag["summary"].get("static_error_count", 0),
                "after_static_errors": post_diag["summary"].get("static_error_count", 0),
                "after_warnings": post_diag["summary"].get("warning_count", 0),
                "remaining_error_codes": [
                    f"{i['code']}@{i['file']}:{i['line']}"
                    for i in post_diag.get("issues", [])
                    if i.get("severity") == "error"
                ],
                "out_changelog": Path(args.out_changelog).as_posix() if args.out_changelog else None,
                "out_diff": Path(args.out_diff).as_posix() if args.out_diff else None,
                "out_remaining_md": Path(args.out_remaining_md).as_posix() if args.out_remaining_md else None,
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
