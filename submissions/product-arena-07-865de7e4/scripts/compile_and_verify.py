#!/usr/bin/env python3
"""Deterministic multi-pass LaTeX compiler, convergence & fidelity verifier, and Harbor finalizer.

- When TeX compilers (`pdflatex`/`xelatex`/`lualatex`) are installed (e.g., Harbor container):
  Cleans stale auxiliary artifacts in isolated `--work-dir`, configures `TEXINPUTS`/`BIBINPUTS`,
  runs `Pass 1 -> bibtex/biber -> Pass 2 -> Pass 3 (+Pass 4 on Rerun)` with automatic
  `pdflatex -> xelatex` fallback on UTF-8/fontspec errors, extracts loaded class/package versions
  from `.log`, inspects PDF page count & literal `??`/`[?]` markers, and renders PNG previews.
- When TeX compiler is unavailable on the host:
  Never fabricates PDF or compilation success; runs full static AST + `.log`/`.blg` diagnosis,
  records `compilation_mode = "static_verified_compiler_unavailable"`, and emits exact
  reproducible build commands.
- Optionally computes unified `changes.diff` & numeric/structural fidelity against `--orig-dir`
  and/or `--source-draft`, and atomically builds Harbor `result.json` via `--finalize-result`.
"""

from __future__ import annotations

import sys

sys.dont_write_bytecode = True

import argparse
import difflib
import json
import os
import re
import shutil
import subprocess
import time
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from diagnose_latex_project import diagnose_project, strip_latex_comment  # noqa: E402
from probe_tex_env import collect_tex_environment  # noqa: E402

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

NUM_UNIT_RE = re.compile(
    r"(?<![a-zA-Z0-9_.-])(\d+(?:\.\d+)?)\s*(?:\$\s*)?(?:\\,|~|\\text\{\s*|\\mathrm\{\s*|&\s*)?(?:\\)?(%|kV|V|mA|uA|N|mN|kPa|MPa|Pa|mm|cm|um|μm|nm|Hz|kHz|ms|s|degC|°C|K|dB|GB|MB)(?![a-zA-Z0-9_])"
)
STANDALONE_DEC_RE = re.compile(r"(?<![a-zA-Z0-9_.-])(\d+\.\d+)(?![a-zA-Z0-9_.-])")
SI_QTY_RE = re.compile(r"\\(?:SI|qty)(?:\s*\[[^\]]*\])?\s*\{\s*(\d+(?:\.\d+)?)\s*\}\s*\{([^}]+)\}")
META_EXCLUDE_NAMES = {
    "task.md",
    "case.json",
    "skill.md",
    "submission.md",
    "readme.md",
    "instructions.md",
    "prompt.md",
    "rubric.md",
    "guidelines.md",
}


def clean_stale_aux_files(work_dir: Path) -> int:
    removed = 0
    for p in list(work_dir.rglob("*")):
        if not p.is_file():
            continue
        if p.suffix.lower() in STALE_AUX_SUFFIXES or p.name.lower().endswith(".synctex.gz"):
            try:
                p.unlink()
                removed += 1
            except OSError:
                pass
    return removed


def inspect_pdf_pages_and_markers(pdf_path: Path, env_info: dict[str, Any]) -> dict[str, Any]:
    if not pdf_path.exists() or pdf_path.stat().st_size == 0:
        return {
            "exists": False,
            "bytes": 0,
            "page_count": 0,
            "method": None,
            "text_extracted": False,
            "parse_errors": [],
            "unresolved_markers_count": 0,
            "unresolved_markers_samples": [],
        }
    size = pdf_path.stat().st_size
    page_count: int | None = None
    method = "filesize_only"
    text_extracted = False
    parse_errors: list[str] = []
    extracted_pages: list[str] = []

    if env_info.get("python_pdf_modules", {}).get("fitz", {}).get("available"):
        try:
            import fitz  # type: ignore

            doc = fitz.open(str(pdf_path))
            page_count = len(doc)
            method = "fitz"
            for pg in doc:
                extracted_pages.append(pg.get_text("text") or "")
            doc.close()
            text_extracted = True
        except Exception as exc:
            parse_errors.append(f"fitz: {exc}")
    if page_count is None and env_info.get("python_pdf_modules", {}).get("pypdf", {}).get("available"):
        try:
            from pypdf import PdfReader  # type: ignore

            reader = PdfReader(str(pdf_path))
            page_count = len(reader.pages)
            method = "pypdf"
            for pg in reader.pages:
                extracted_pages.append(pg.extract_text() or "")
            text_extracted = True
        except Exception as exc:
            parse_errors.append(f"pypdf: {exc}")
    if page_count is None:
        pdfinfo_bin = env_info.get("aux_tools", {}).get("pdfinfo", {}).get("path")
        if pdfinfo_bin:
            try:
                proc = subprocess.run([pdfinfo_bin, str(pdf_path)], capture_output=True, text=True, timeout=10, check=False)
                m = re.search(r"^Pages:\s*(\d+)", proc.stdout, flags=re.MULTILINE)
                if m:
                    page_count = int(m.group(1))
                    method = "pdfinfo"
                else:
                    parse_errors.append(f"pdfinfo: no Pages field (rc={proc.returncode})")
            except Exception as exc:
                parse_errors.append(f"pdfinfo: {exc}")

    unresolved_samples: list[dict[str, Any]] = []
    marker_re = re.compile(r"(\[\?\]|(?<!\?)\?\?(?!\?))")
    for pno, ptxt in enumerate(extracted_pages, start=1):
        for m in marker_re.finditer(ptxt):
            start = max(0, m.start() - 30)
            end = min(len(ptxt), m.end() + 30)
            snippet = " ".join(ptxt[start:end].split())
            unresolved_samples.append({"page": pno, "marker": m.group(1), "context": snippet})
            if len(unresolved_samples) >= 20:
                break

    return {
        "exists": True,
        "bytes": size,
        "page_count": page_count,
        "method": method,
        "text_extracted": text_extracted,
        "parse_errors": parse_errors,
        "unresolved_markers_count": len(unresolved_samples),
        "unresolved_markers_samples": unresolved_samples,
    }


def render_pdf_previews(pdf_path: Path, preview_dir: Path, env_info: dict[str, Any], max_pages: int = 8) -> list[str]:
    preview_dir.mkdir(parents=True, exist_ok=True)
    rendered: list[str] = []
    pdftoppm_bin = env_info.get("aux_tools", {}).get("pdftoppm", {}).get("path")
    if pdftoppm_bin:
        prefix = preview_dir / "page"
        try:
            subprocess.run(
                [pdftoppm_bin, "-png", "-r", "150", "-f", "1", "-l", str(max_pages), str(pdf_path), str(prefix)],
                capture_output=True,
                timeout=60,
                check=False,
            )
            rendered = [p.as_posix() for p in sorted(preview_dir.glob("page-*.png"))]
            if rendered:
                return rendered
        except (OSError, subprocess.SubprocessError):
            pass
    if env_info.get("python_pdf_modules", {}).get("fitz", {}).get("available"):
        try:
            import fitz  # type: ignore

            doc = fitz.open(str(pdf_path))
            for idx in range(min(len(doc), max_pages)):
                pix = doc[idx].get_pixmap(dpi=150)
                out_png = preview_dir / f"page-{idx + 1}.png"
                pix.save(str(out_png))
                rendered.append(out_png.as_posix())
            doc.close()
        except Exception:
            pass
    return rendered


def build_repro_commands(engine: str, main_rel: str | None, bib_tool: str | None) -> list[str]:
    if not main_rel:
        return []
    stem = Path(main_rel).stem
    cmds = [f"{engine} -interaction=nonstopmode -file-line-error {main_rel}"]
    if bib_tool:
        cmds.append(f"{bib_tool} {stem}")
        cmds.append(f"{engine} -interaction=nonstopmode -file-line-error {main_rel}")
    cmds.append(f"{engine} -interaction=nonstopmode -file-line-error {main_rel}")
    return cmds


def compute_diff_and_fidelity(
    orig_dir: Path | None,
    proj_dir: Path,
    source_draft: Path | None,
) -> tuple[str, dict[str, Any]]:
    """Compute unified diff of .tex/.bib files and numeric/unit conservation fidelity."""
    diff_chunks: list[str] = []
    modified_files: list[str] = []
    added_files: list[str] = []
    removed_files: list[str] = []

    def _extract_numeric_tokens(root: Path, suffixes: set[str]) -> tuple[set[tuple[str, str]], set[str]]:
        pairs: set[tuple[str, str]] = set()
        decimals: set[str] = set()
        if not root.exists():
            return pairs, decimals
        files = [root] if root.is_file() else sorted(root.rglob("*"))
        for f in files:
            if not f.is_file() or f.suffix.lower() not in suffixes or "__pycache__" in f.parts:
                continue
            if f.name.lower() in META_EXCLUDE_NAMES:
                continue
            txt = f.read_text(encoding="utf-8", errors="replace")
            if f.suffix.lower() == ".tex":
                txt = "\n".join(strip_latex_comment(ln) for ln in txt.splitlines())
            for m in NUM_UNIT_RE.finditer(txt):
                unit = "um" if m.group(2) == "μm" else m.group(2)
                pairs.add((m.group(1), unit))
            for m in SI_QTY_RE.finditer(txt):
                u_raw = m.group(2).strip().replace("\\percent", "%").replace("\\kilo\\volt", "kV").replace("\\kilo\\pascal", "kPa").replace("\\micro\\meter", "um")
                u_clean = re.sub(r"[^A-Za-z0-9%°]", "", u_raw)
                if u_clean:
                    pairs.add((m.group(1), u_clean))
            for m in STANDALONE_DEC_RE.finditer(txt):
                decimals.add(m.group(1))
        return pairs, decimals

    if orig_dir and orig_dir.exists() and orig_dir.resolve() != proj_dir.resolve():
        seen_rel: set[str] = set()
        for f_path in sorted(proj_dir.rglob("*")):
            if not f_path.is_file() or f_path.suffix.lower() not in {".tex", ".bib", ".cls", ".sty"}:
                continue
            rel = f_path.relative_to(proj_dir)
            seen_rel.add(rel.as_posix())
            o_path = orig_dir / rel
            new_lines = f_path.read_text(encoding="utf-8", errors="replace").splitlines(keepends=True)
            if o_path.exists():
                old_lines = o_path.read_text(encoding="utf-8", errors="replace").splitlines(keepends=True)
                if old_lines != new_lines:
                    modified_files.append(rel.as_posix())
                    diff_chunks.extend(
                        difflib.unified_diff(
                            old_lines,
                            new_lines,
                            fromfile=f"a/{rel.as_posix()}",
                            tofile=f"b/{rel.as_posix()}",
                            n=2,
                        )
                    )
            else:
                added_files.append(rel.as_posix())
                diff_chunks.extend(
                    difflib.unified_diff(
                        [],
                        new_lines,
                        fromfile="/dev/null",
                        tofile=f"b/{rel.as_posix()}",
                        n=2,
                    )
                )
        for o_path in sorted(orig_dir.rglob("*")):
            if not o_path.is_file() or o_path.suffix.lower() not in {".tex", ".bib", ".cls", ".sty"}:
                continue
            rel_str = o_path.relative_to(orig_dir).as_posix()
            if rel_str not in seen_rel:
                removed_files.append(rel_str)
                old_lines = o_path.read_text(encoding="utf-8", errors="replace").splitlines(keepends=True)
                diff_chunks.extend(
                    difflib.unified_diff(
                        old_lines,
                        [],
                        fromfile=f"a/{rel_str}",
                        tofile="/dev/null",
                        n=2,
                    )
                )

    delivered_pairs, delivered_decimals = _extract_numeric_tokens(proj_dir, {".tex"})
    baseline_pairs: set[tuple[str, str]] = set()
    baseline_decimals: set[str] = set()
    baseline_source = None
    if source_draft and source_draft.exists():
        baseline_pairs, baseline_decimals = _extract_numeric_tokens(source_draft, {source_draft.suffix.lower()})
        baseline_source = source_draft.as_posix()
    elif orig_dir and orig_dir.exists():
        tex_orig_pairs, tex_orig_dec = _extract_numeric_tokens(orig_dir, {".tex"})
        if tex_orig_pairs or tex_orig_dec:
            baseline_pairs, baseline_decimals = tex_orig_pairs, tex_orig_dec
            baseline_source = f"{orig_dir.as_posix()} (*.tex)"
        else:
            draft_pairs, draft_dec = _extract_numeric_tokens(orig_dir, {".md", ".txt", ".json", ".csv"})
            if draft_pairs or draft_dec:
                baseline_pairs, baseline_decimals = draft_pairs, draft_dec
                baseline_source = f"{orig_dir.as_posix()} (source drafts)"

    preserved = sorted(baseline_pairs & delivered_pairs)
    dropped = sorted(baseline_pairs - delivered_pairs)
    newly_introduced = sorted(delivered_pairs - baseline_pairs) if baseline_pairs else []
    preserved_dec = sorted(baseline_decimals & delivered_decimals)
    dropped_dec = sorted(baseline_decimals - delivered_decimals)

    has_baseline = bool(baseline_pairs or baseline_decimals)
    if baseline_pairs:
        rate: float | None = round(len(preserved) / len(baseline_pairs), 4)
    elif baseline_decimals:
        rate = round(len(preserved_dec) / len(baseline_decimals), 4)
    else:
        rate = None

    fidelity = {
        "checked": has_baseline,
        "baseline_source": baseline_source if has_baseline else None,
        "modified_files": modified_files,
        "added_files": added_files,
        "removed_files": removed_files,
        "baseline_numeric_unit_count": len(baseline_pairs),
        "preserved_numeric_unit_count": len(preserved),
        "numeric_preservation_rate": rate,
        "dropped_numeric_units": [f"{v} {u}" for v, u in dropped],
        "newly_introduced_numeric_units": [f"{v} {u}" for v, u in newly_introduced],
        "baseline_decimal_count": len(baseline_decimals),
        "preserved_decimal_count": len(preserved_dec),
        "dropped_decimals": dropped_dec,
    }
    return "".join(diff_chunks), fidelity


def render_build_report(manifest: dict[str, Any]) -> str:
    s = manifest.get("diagnosis_summary") or {}
    lines = [
        "# LaTeX 可重复编译与核验报告（Build & Reproducibility Report）",
        "",
        f"- **主文件**：`{manifest.get('main_tex')}`",
        f"- **编译模式**：`{manifest.get('compilation_mode')}`",
        f"- **目标引擎 / 文献工具**：`{manifest.get('engine_selected')}` / `{manifest.get('bib_tool_selected') or 'none'}`",
        f"- **执行状态**：`{manifest.get('status')}`",
        f"- **静态与日志错误 / 警告**：`{s.get('error_count', 0)}` errors / `{s.get('warning_count', 0)}` warnings（`undefined_ref={s.get('undefined_ref_count', 0)}`, `undefined_cite={s.get('undefined_cite_count', 0)}`）",
        "",
        "## 1. 可重复构建命令序列",
        "",
        "```bash",
        *(manifest.get("reproducible_command_sequence") or []),
        "```",
        "",
        "## 2. 编译轮次与产物核验",
        "",
    ]
    passes = manifest.get("compile_passes") or []
    if passes:
        lines.extend(["| 轮次 | 命令 | 退出码 | Rerun 提示 |", "|---|---|---|---|"])
        for p in passes:
            lines.append(f"| `{p['pass']}` | `{p['command']}` | `{p['returncode']}` | `{p.get('rerun_requested', False)}` |")
    else:
        lines.append("- 当前环境未检测到可用 TeX 编译器，已跳过实际编译（绝不伪造 PDF），仅完成全量静态 AST 与日志分析。")

    pdf_info = manifest.get("pdf_verification") or {}
    if pdf_info.get("exists"):
        lines.append(
            f"- **PDF 验证**：已生成 `{pdf_info.get('path')}`"
            f"（`{pdf_info.get('bytes')} bytes`, `page_count={pdf_info.get('page_count')}`, "
            f"`unresolved_markers={pdf_info.get('unresolved_markers_count', 0)}`）。"
        )
    if manifest.get("preview_images"):
        lines.append(f"- **视觉预览渲染**：生成 `{len(manifest['preview_images'])}` 张 PNG 预览图。")

    pkg_vers = manifest.get("loaded_package_versions") or {}
    if pkg_vers.get("classes") or pkg_vers.get("packages"):
        lines.extend(["", "## 3. 编译环境与宏包版本快照（可复现指纹）", ""])
        for c in pkg_vers.get("classes") or []:
            lines.append(f"- **Document Class**：`{c['name']}` (`{c['version']}`)")
        for pk in (pkg_vers.get("packages") or [])[:25]:
            lines.append(f"- **Package**：`{pk['name']}` (`{pk['version']}`)")

    fid = manifest.get("fidelity_verification") or {}
    if fid.get("checked"):
        rate_val = fid.get("numeric_preservation_rate")
        rate_str = f"{rate_val:.1%}" if isinstance(rate_val, (int, float)) else "N/A"
        lines.extend(
            [
                "",
                "## 4. 源码差异与数值保真核验",
                "",
                f"- **基线来源**：`{fid.get('baseline_source')}`",
                f"- **修改 / 新增 / 删除文件**：`{fid.get('modified_files')}` / `{fid.get('added_files')}` / `{fid.get('removed_files', [])}`",
                f"- **数值+单位守恒率**：`{fid.get('preserved_numeric_unit_count', 0)}/{fid.get('baseline_numeric_unit_count', 0)}` (`{rate_str}`)，独立小数守恒：`{fid.get('preserved_decimal_count', 0)}/{fid.get('baseline_decimal_count', 0)}`",
            ]
        )
        if fid.get("dropped_numeric_units"):
            lines.append(f"- **待核查缺失数值**：`{fid['dropped_numeric_units']}`")
        if fid.get("dropped_decimals"):
            lines.append(f"- **待核查缺失小数**：`{fid['dropped_decimals']}`")
        if fid.get("newly_introduced_numeric_units"):
            lines.append(f"- **新增数值**：`{fid['newly_introduced_numeric_units']}`")

    man_changes = manifest.get("manual_semantic_changes") or []
    man_confirms = manifest.get("manual_confirmations") or []
    if man_changes or man_confirms:
        lines.extend(["", "## 5. 手工语义修订与人工确认项", ""])
        for mc in man_changes:
            if isinstance(mc, dict):
                lines.append(
                    f"- **[{mc.get('category', 'semantic')}]** `{mc.get('file', '')}`: {mc.get('change', '')} — *{mc.get('rationale', '')}*"
                )
            else:
                lines.append(f"- {mc}")
        for cf in man_confirms:
            if isinstance(cf, dict):
                lines.append(
                    f"- **[人工确认]** `{cf.get('item', '')}`: {cf.get('reason', '')}（建议：{cf.get('recommended_action', '')}）"
                )
            else:
                lines.append(f"- **[人工确认]** {cf}")

    return "\n".join(lines) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(description="Compile LaTeX project deterministically, verify convergence & fidelity, and optionally finalize Harbor result.json.")
    parser.add_argument("--project-dir", required=True, help="Directory containing the editable LaTeX project.")
    parser.add_argument("--main-tex", default=None, help="Optional explicit path to main .tex file.")
    parser.add_argument("--orig-dir", default=None, help="Optional original /input directory for unified diff and numeric fidelity check.")
    parser.add_argument("--work-dir", default=None, help="Isolated working directory for compilation.")
    parser.add_argument("--engine", choices=["auto", "pdflatex", "xelatex", "lualatex"], default="auto")
    parser.add_argument("--log-file", action="append", default=[], help="Optional existing .log/.blg file(s) for offline diagnosis.")
    parser.add_argument("--source-draft", default=None, help="Optional original fact draft to check numeric fidelity.")
    parser.add_argument("--autofix-changelog", default=None, help="Optional autofix_changelog.json to attach to manifest/result.")
    parser.add_argument("--decisions-json", default=None, help="Optional semantic_decisions.json recording manual edits and author confirmations.")
    parser.add_argument("--out-pdf", default=None, help="Optional output path to copy compiled PDF.")
    parser.add_argument("--preview-dir", default=None, help="Optional directory to render PNG previews when compiler & renderer exist.")
    parser.add_argument("--out-diff", default=None, help="Optional output path for unified changes.diff.")
    parser.add_argument("--out-manifest", required=True, help="Output path for reproducibility_manifest.json.")
    parser.add_argument("--out-report", required=True, help="Output path for build_report.md.")
    parser.add_argument("--finalize-result", default=None, help="Optional path to also write Harbor result.json in the same atomic step.")
    parser.add_argument("--case-json", default=None, help="Optional /input/case.json when --finalize-result is used.")
    parser.add_argument("--overrides-json", default=None, help="Optional JSON supplying extra case-specific output_contract fields.")
    parser.add_argument("--compile-budget", type=float, default=240.0, help="Total wall-clock budget in seconds across all TeX passes (default: 240s).")
    parser.add_argument("--strict", action="store_true", help="Exit with code 2 if blocking errors remain (for automated pass/fail loop).")
    args = parser.parse_args()

    proj_dir = Path(args.project_dir).resolve()
    main_tex_path = Path(args.main_tex).resolve() if args.main_tex else None
    orig_dir = Path(args.orig_dir).resolve() if args.orig_dir else None
    source_draft = Path(args.source_draft).resolve() if args.source_draft else None
    target_engine = args.engine

    # Optional task-first hints from case.json when not explicitly overridden on CLI
    if args.case_json and Path(args.case_json).exists():
        try:
            c_data = json.loads(Path(args.case_json).read_text(encoding="utf-8-sig"))
            if isinstance(c_data, dict):
                if target_engine == "auto" and c_data.get("engine") in {"pdflatex", "xelatex", "lualatex"}:
                    target_engine = c_data["engine"]
                if main_tex_path is None and isinstance(c_data.get("main_tex"), str):
                    cand_main = proj_dir / c_data["main_tex"]
                    if cand_main.exists():
                        main_tex_path = cand_main.resolve()
        except Exception:
            pass

    env_info = collect_tex_environment()
    runtime_failures: list[dict[str, Any]] = []

    pre_diag = diagnose_project(
        project_dir=proj_dir,
        main_tex=main_tex_path,
        log_files=[Path(p) for p in args.log_file],
        source_draft=source_draft,
        target_engine=target_engine,
        allow_authoring_mode=False,
    )
    main_rel: str | None = pre_diag.get("main_tex") or (main_tex_path.name if main_tex_path else None)
    rec_engine = pre_diag.get("recommended_engine") or "pdflatex"
    chosen_engine = rec_engine if target_engine == "auto" else target_engine
    bib_tool = pre_diag.get("recommended_bib_tool")
    bib_tool_missing = False

    avail_engines = env_info.get("available_engines") or []
    engine_bin = env_info["tex_tools"].get(chosen_engine, {}).get("path") if chosen_engine in avail_engines else None
    if not engine_bin and avail_engines and target_engine == "auto":
        chosen_engine = avail_engines[0]
        engine_bin = env_info["tex_tools"][chosen_engine]["path"]

    compile_passes: list[dict[str, Any]] = []
    pdf_verif: dict[str, Any] = {
        "exists": False,
        "bytes": 0,
        "page_count": 0,
        "method": None,
        "text_extracted": False,
        "parse_errors": [],
        "unresolved_markers_count": 0,
        "unresolved_markers_samples": [],
    }
    previews: list[str] = []
    post_diag = pre_diag
    cleaned_aux_count = 0
    any_timeout = False

    if engine_bin and main_rel:
        work_dir = Path(args.work_dir).resolve() if args.work_dir else proj_dir
        if work_dir != proj_dir:
            if work_dir.exists():
                shutil.rmtree(work_dir)
            shutil.copytree(proj_dir, work_dir)
        cleaned_aux_count = clean_stale_aux_files(work_dir)

        run_cwd = (work_dir / main_rel).parent if ("/" in main_rel or "\\" in main_rel) else work_dir
        main_target = Path(main_rel).name
        stem = Path(main_rel).stem

        build_env = os.environ.copy()
        tex_paths = f"{run_cwd.as_posix()}{os.pathsep}{work_dir.as_posix()}{os.pathsep}"
        build_env["TEXINPUTS"] = tex_paths + build_env.get("TEXINPUTS", "")
        build_env["BIBINPUTS"] = tex_paths + build_env.get("BIBINPUTS", "")
        build_env["BSTINPUTS"] = tex_paths + build_env.get("BSTINPUTS", "")

        compile_deadline = time.monotonic() + max(30.0, float(args.compile_budget))
        bib_tool_missing = bool(bib_tool and not env_info["tex_tools"].get(bib_tool, {}).get("available"))

        def run_sequence(eng_name: str, eng_path: str) -> tuple[list[dict[str, Any]], str, bool]:
            passes: list[dict[str, Any]] = []
            timed_out_flag = False

            def run_step(step_name: str, cmd: list[str], check_log: bool = True) -> int:
                nonlocal timed_out_flag
                remaining = compile_deadline - time.monotonic()
                if remaining <= 2.0:
                    timed_out_flag = True
                    passes.append(
                        {
                            "pass": step_name,
                            "engine": eng_name,
                            "command": " ".join(cmd),
                            "returncode": -1,
                            "rerun_requested": False,
                            "timed_out": True,
                            "error": f"Skipped because total compile budget ({args.compile_budget:.0f}s) was exhausted.",
                        }
                    )
                    runtime_failures.append(
                        {
                            "code": "COMPILE_BUDGET_EXHAUSTED",
                            "step": step_name,
                            "detail": f"Total compile budget ({args.compile_budget:.0f}s) exhausted before {step_name}.",
                        }
                    )
                    return -1

                step_timeout = max(10.0, min(90.0, remaining))
                try:
                    proc = subprocess.run(
                        cmd,
                        cwd=str(run_cwd),
                        env=build_env,
                        capture_output=True,
                        text=True,
                        encoding="utf-8",
                        errors="replace",
                        timeout=step_timeout,
                        check=False,
                    )
                except subprocess.TimeoutExpired:
                    timed_out_flag = True
                    passes.append(
                        {
                            "pass": step_name,
                            "engine": eng_name,
                            "command": " ".join(cmd),
                            "returncode": -1,
                            "rerun_requested": False,
                            "timed_out": True,
                            "error": f"Command timed out after {step_timeout:.1f}s",
                        }
                    )
                    runtime_failures.append(
                        {
                            "code": "COMPILE_STEP_TIMEOUT",
                            "step": step_name,
                            "detail": f"{eng_name} ({step_name}) timed out after {step_timeout:.1f}s.",
                        }
                    )
                    return -1
                except OSError as exc:
                    passes.append(
                        {
                            "pass": step_name,
                            "engine": eng_name,
                            "command": " ".join(cmd),
                            "returncode": -1,
                            "rerun_requested": False,
                            "timed_out": False,
                            "error": str(exc),
                        }
                    )
                    runtime_failures.append({"code": "COMPILE_EXEC_ERROR", "step": step_name, "detail": str(exc)})
                    return -1

                rerun = False
                if check_log:
                    log_p = run_cwd / f"{stem}.log"
                    if log_p.exists():
                        ltxt = log_p.read_text(encoding="utf-8", errors="replace")
                        rerun = bool(re.search(r"Rerun to get|Label\(s\) may have changed|Please \(re\)run Biber", ltxt))
                passes.append(
                    {
                        "pass": step_name,
                        "engine": eng_name,
                        "command": " ".join(cmd),
                        "returncode": proc.returncode,
                        "rerun_requested": rerun,
                        "timed_out": False,
                    }
                )
                return proc.returncode

            run_step("pass_1", [eng_path, "-interaction=nonstopmode", "-file-line-error", main_target])
            if not timed_out_flag and bib_tool and not bib_tool_missing:
                bib_bin = env_info["tex_tools"][bib_tool]["path"]
                run_step("bib", [bib_bin, stem], check_log=False)
                if not timed_out_flag:
                    run_step("pass_2", [eng_path, "-interaction=nonstopmode", "-file-line-error", main_target])
            if not timed_out_flag:
                run_step("pass_3", [eng_path, "-interaction=nonstopmode", "-file-line-error", main_target])
            if not timed_out_flag and passes and passes[-1]["rerun_requested"]:
                run_step("pass_4_converge", [eng_path, "-interaction=nonstopmode", "-file-line-error", main_target])
            log_p = run_cwd / f"{stem}.log"
            log_blob = log_p.read_text(encoding="utf-8", errors="replace") if log_p.exists() else ""
            return passes, log_blob, timed_out_flag

        compile_passes, log_blob, any_timeout = run_sequence(chosen_engine, engine_bin)

        # Auto-fallback pdflatex -> xelatex on Unicode/fontspec/xeCJK errors if available and within budget
        if (
            not any_timeout
            and target_engine == "auto"
            and chosen_engine == "pdflatex"
            and "xelatex" in avail_engines
            and compile_passes
            and compile_passes[-1]["returncode"] != 0
            and re.search(r"fontspec|xeCJK|Unicode character|cannot be used with pdfTeX|Requires XeTeX", log_blob, re.IGNORECASE)
        ):
            clean_stale_aux_files(work_dir)
            chosen_engine = "xelatex"
            xe_bin = env_info["tex_tools"]["xelatex"]["path"]
            xe_passes, _, xe_timeout = run_sequence("xelatex", xe_bin)
            compile_passes.extend(xe_passes)
            any_timeout = any_timeout or xe_timeout

        compiled_log = run_cwd / f"{stem}.log"
        compiled_blg = run_cwd / f"{stem}.blg"
        extra_logs = [p for p in (compiled_log, compiled_blg) if p.exists()]
        post_diag = diagnose_project(
            project_dir=work_dir,
            main_tex=work_dir / main_rel,
            log_files=extra_logs,
            source_draft=source_draft,
            target_engine=chosen_engine,
            allow_authoring_mode=False,
        )

        compiled_pdf = run_cwd / f"{stem}.pdf"
        pdf_verif = inspect_pdf_pages_and_markers(compiled_pdf, env_info)
        pdf_verif["path"] = compiled_pdf.as_posix()
        if compiled_pdf.exists() and args.out_pdf:
            out_p = Path(args.out_pdf)
            out_p.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(compiled_pdf, out_p)
            pdf_verif["path"] = out_p.as_posix()
        if compiled_pdf.exists() and args.preview_dir and not any_timeout:
            previews = render_pdf_previews(compiled_pdf, Path(args.preview_dir), env_info)

        if pdf_verif.get("parse_errors"):
            for pe in pdf_verif["parse_errors"]:
                runtime_failures.append({"code": "PDF_PARSE_ERROR", "detail": pe})

        real_log_errors = post_diag["summary"].get("log_error_count", 0)
        total_diag_errors = post_diag["summary"].get("error_count", 0)
        undef_refs = post_diag["summary"].get("undefined_ref_count", 0)
        undef_cites = post_diag["summary"].get("undefined_cite_count", 0)
        pdf_markers = pdf_verif.get("unresolved_markers_count", 0)
        last_rc = compile_passes[-1]["returncode"] if compile_passes else 1
        last_rerun = bool(compile_passes[-1].get("rerun_requested")) if compile_passes else False
        pdf_fully_verified = bool(
            pdf_verif["exists"]
            and isinstance(pdf_verif.get("page_count"), int)
            and pdf_verif["page_count"] > 0
            and pdf_verif.get("text_extracted", False)
        )

        if any_timeout:
            comp_mode = "compilation_timeout"
            final_status = "failed"
        elif (
            pdf_fully_verified
            and not bib_tool_missing
            and real_log_errors == 0
            and total_diag_errors == 0
            and last_rc == 0
            and undef_refs == 0
            and undef_cites == 0
            and pdf_markers == 0
            and not last_rerun
        ):
            comp_mode = "compiled_and_converged"
            final_status = "completed"
        elif pdf_verif["exists"] and not pdf_fully_verified:
            comp_mode = "compiled_unverified_pdf"
            final_status = "partial"
        elif pdf_verif["exists"] and bib_tool_missing:
            comp_mode = "compiled_missing_bib_tool"
            final_status = "partial"
        elif pdf_verif["exists"] and real_log_errors == 0 and last_rc == 0:
            comp_mode = "compiled_with_unresolved_refs"
            final_status = "partial"
        elif pdf_verif["exists"]:
            comp_mode = "compiled_with_issues"
            final_status = "partial"
        else:
            comp_mode = "compilation_failed"
            final_status = "failed"
    else:
        comp_mode = "static_verified_compiler_unavailable" if not engine_bin else "missing_main_tex"
        final_status = "partial" if (main_rel and pre_diag["summary"]["error_count"] == 0) else "failed"

    repro_cmds = build_repro_commands(chosen_engine, main_rel, bib_tool)

    # Extract loaded class & package versions from parsed TeX log(s)
    loaded_classes: list[dict[str, str]] = []
    loaded_packages: list[dict[str, str]] = []
    missing_fonts: list[str] = []
    for la in post_diag.get("log_analysis") or []:
        loaded_classes.extend(la.get("loaded_classes") or [])
        loaded_packages.extend(la.get("loaded_packages") or [])
        missing_fonts.extend(la.get("missing_fonts") or [])

    diff_text, fidelity_info = compute_diff_and_fidelity(orig_dir, proj_dir, source_draft)
    diff_out_path = None
    if args.out_diff:
        dp = Path(args.out_diff)
        dp.parent.mkdir(parents=True, exist_ok=True)
        dp.write_text(diff_text, encoding="utf-8")
        diff_out_path = dp.as_posix()

    autofix_records: list[dict[str, Any]] = []
    if args.autofix_changelog and Path(args.autofix_changelog).exists():
        try:
            af_data = json.loads(Path(args.autofix_changelog).read_text(encoding="utf-8-sig"))
            if not isinstance(af_data, dict):
                raise ValueError(f"Expected JSON object, got {type(af_data).__name__}")
            autofix_records = af_data.get("changelog") or []
        except Exception as exc:
            runtime_failures.append(
                {
                    "code": "INVALID_AUTOFIX_CHANGELOG",
                    "file": args.autofix_changelog,
                    "detail": f"Failed to parse autofix changelog JSON: {exc}",
                }
            )

    manual_changes: list[Any] = []
    manual_confirmations: list[Any] = []
    if args.decisions_json and Path(args.decisions_json).exists():
        try:
            dec_data = json.loads(Path(args.decisions_json).read_text(encoding="utf-8-sig"))
            if not isinstance(dec_data, dict):
                raise ValueError(f"Expected JSON object, got {type(dec_data).__name__}")
            manual_changes = dec_data.get("manual_changes") or dec_data.get("manual_semantic_changes") or []
            manual_confirmations = dec_data.get("manual_confirmations") or dec_data.get("author_confirmations") or []
        except Exception as exc:
            runtime_failures.append(
                {
                    "code": "INVALID_DECISIONS_JSON",
                    "file": args.decisions_json,
                    "detail": f"Failed to parse --decisions-json: {exc}",
                }
            )

    if runtime_failures and final_status == "completed":
        final_status = "partial"

    manifest = {
        "schema_version": "latex-repro-manifest/v2",
        "status": final_status,
        "compilation_mode": comp_mode,
        "project_dir": proj_dir.as_posix(),
        "main_tex": main_rel,
        "engine_selected": chosen_engine,
        "bib_tool_selected": bib_tool,
        "missing_bib_tool": bib_tool if bib_tool_missing else None,
        "cleaned_stale_aux_count": cleaned_aux_count,
        "environment": {
            "compiler_available": env_info["compiler_available"],
            "tex_distribution_banner": env_info["tex_distribution_banner"],
            "available_engines": env_info["available_engines"],
            "available_bib_tools": env_info["available_bib_tools"],
            "preview_renderer": env_info["preview_renderer"],
        },
        "loaded_package_versions": {
            "classes": loaded_classes,
            "packages": loaded_packages[:60],
            "missing_fonts": missing_fonts,
        },
        "reproducible_command_sequence": repro_cmds,
        "compile_passes": compile_passes,
        "pdf_verification": pdf_verif,
        "preview_images": previews,
        "unified_diff_path": diff_out_path,
        "autofix_changelog": autofix_records,
        "manual_semantic_changes": manual_changes,
        "manual_confirmations": manual_confirmations,
        "runtime_failures": runtime_failures,
        "fidelity_verification": fidelity_info,
        "diagnosis_summary": post_diag["summary"],
        "diagnosis": post_diag,
    }

    p_man = Path(args.out_manifest)
    p_rep = Path(args.out_report)
    p_man.parent.mkdir(parents=True, exist_ok=True)
    p_rep.parent.mkdir(parents=True, exist_ok=True)
    p_man.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    p_rep.write_text(render_build_report(manifest), encoding="utf-8")

    result_out_path = None
    unmapped_required_contract_fields: list[str] = []
    if args.finalize_result:
        from build_result_json import assemble_result_json  # noqa: E402

        resolved_main_tex: Path | None = None
        if main_rel:
            resolved_main_tex = (proj_dir / main_rel) if (proj_dir / main_rel).exists() else main_tex_path
        res_info = assemble_result_json(
            case_json_path=args.case_json,
            manifest_path=p_man.as_posix(),
            main_tex_path=resolved_main_tex.as_posix() if resolved_main_tex else None,
            report_md_path=p_rep.as_posix(),
            diff_path=diff_out_path,
            overrides_json_path=args.overrides_json,
            out_path=args.finalize_result,
        )
        result_out_path = res_info["out"]
        unmapped_required_contract_fields = list((res_info.get("contract_coverage") or {}).get("unmapped_required_fields") or [])
        if res_info.get("overrides_error"):
            runtime_failures.append(
                {
                    "code": "INVALID_OVERRIDES_JSON",
                    "file": args.overrides_json,
                    "detail": res_info["overrides_error"],
                }
            )
        synced_status = res_info.get("honest_status") or final_status
        if synced_status != final_status:
            final_status = synced_status
        # Keep manifest.json and build_report.md strictly synchronized with final result.json status & coverage
        manifest["status"] = final_status
        manifest["contract_coverage"] = res_info.get("contract_coverage")
        manifest["runtime_failures"] = runtime_failures
        p_man.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
        p_rep.write_text(render_build_report(manifest), encoding="utf-8")

    blocking_errors = [
        f"{iss['code']}@{iss['file']}:{iss['line']} - {iss['message']}"
        for iss in post_diag.get("issues", [])
        if iss.get("severity") == "error"
    ]
    if unmapped_required_contract_fields:
        blocking_errors.append(
            f"UNMAPPED_OUTPUT_CONTRACT_FIELDS: required output_contract field(s) not populated: {unmapped_required_contract_fields}"
        )
    for rf in runtime_failures:
        blocking_errors.append(f"{rf.get('code', 'RUNTIME_FAILURE')}: {rf.get('detail', '')}")
    if env_info["compiler_available"] and final_status != "completed":
        if bib_tool_missing:
            blocking_errors.append(f"MISSING_BIB_TOOL: required bibliography tool `{bib_tool}` is unavailable")
        if pdf_verif["exists"] and not pdf_verif.get("text_extracted", False):
            blocking_errors.append(f"UNVERIFIED_PDF: PDF could not be parsed for page count/text (method={pdf_verif.get('method')})")
        if pdf_verif.get("unresolved_markers_count", 0) > 0:
            blocking_errors.append(f"PDF_UNRESOLVED_MARKERS: {pdf_verif['unresolved_markers_count']} literal '??'/'[?]' found in PDF text")
        if post_diag["summary"].get("undefined_ref_count", 0) > 0:
            blocking_errors.append(f"UNDEFINED_REFS_REMAIN: {post_diag['summary']['undefined_ref_count']}")
        if post_diag["summary"].get("undefined_cite_count", 0) > 0:
            blocking_errors.append(f"UNDEFINED_CITES_REMAIN: {post_diag['summary']['undefined_cite_count']}")

    strict_pass = (
        not runtime_failures
        and not blocking_errors
        and (
            (final_status == "completed")
            if env_info["compiler_available"]
            else (bool(main_rel) and post_diag["summary"].get("static_error_count", 0) == 0 and post_diag["summary"].get("error_count", 0) == 0)
        )
    )

    print(
        json.dumps(
            {
                "status": final_status,
                "strict_pass": strict_pass,
                "compilation_mode": comp_mode,
                "main_tex": main_rel,
                "engine_selected": chosen_engine,
                "bib_tool_selected": bib_tool,
                "diagnosis_summary": post_diag["summary"],
                "fidelity_summary": {
                    "checked": fidelity_info["checked"],
                    "numeric_preservation_rate": fidelity_info["numeric_preservation_rate"],
                    "dropped_numeric_units": fidelity_info["dropped_numeric_units"],
                    "dropped_decimals": fidelity_info["dropped_decimals"],
                },
                "blocking_errors": blocking_errors[:20],
                "out_manifest": p_man.as_posix(),
                "out_report": p_rep.as_posix(),
                "out_diff": diff_out_path,
                "out_result": result_out_path,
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
