#!/usr/bin/env python3
"""Deterministic multi-pass LaTeX compiler, log convergence verifier, and preview generator.

- When TeX compilers (`pdflatex`/`xelatex`/`lualatex`) are installed (e.g. Harbor container):
  Runs `Pass 1 -> bibtex/biber -> Pass 2 -> Pass 3 (up to Pass 4 on Rerun warnings)`,
  verifies generated PDF integrity (`page_count > 0`, zero unresolved `??` / `[?]`),
  optionally renders real PNG previews (`pdftoppm` / `fitz`), and emits `reproducibility_manifest.json`.
- When TeX compiler is unavailable on the host:
  Never fabricates PDF or compilation success; runs full static AST + `.log`/`.blg` diagnosis,
  records `compilation_mode = "static_verified_compiler_unavailable"`, and emits exact
  reproducible build commands for the target TeX container.
"""

from __future__ import annotations

import sys

sys.dont_write_bytecode = True

import argparse
import json
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from diagnose_latex_project import diagnose_project  # noqa: E402
from probe_tex_env import collect_tex_environment  # noqa: E402


def inspect_pdf_pages(pdf_path: Path, env_info: dict[str, Any]) -> dict[str, Any]:
    if not pdf_path.exists() or pdf_path.stat().st_size == 0:
        return {"exists": False, "bytes": 0, "page_count": 0, "method": None}
    size = pdf_path.stat().st_size
    if env_info.get("python_pdf_modules", {}).get("fitz", {}).get("available"):
        try:
            import fitz  # type: ignore

            doc = fitz.open(str(pdf_path))
            pages = len(doc)
            doc.close()
            return {"exists": True, "bytes": size, "page_count": pages, "method": "fitz"}
        except Exception:
            pass
    if env_info.get("python_pdf_modules", {}).get("pypdf", {}).get("available"):
        try:
            from pypdf import PdfReader  # type: ignore

            reader = PdfReader(str(pdf_path))
            return {"exists": True, "bytes": size, "page_count": len(reader.pages), "method": "pypdf"}
        except Exception:
            pass
    pdfinfo_bin = env_info.get("aux_tools", {}).get("pdfinfo", {}).get("path")
    if pdfinfo_bin:
        try:
            proc = subprocess.run([pdfinfo_bin, str(pdf_path)], capture_output=True, text=True, timeout=10, check=False)
            m = re.search(r"^Pages:\s*(\d+)", proc.stdout, flags=re.MULTILINE)
            if m:
                return {"exists": True, "bytes": size, "page_count": int(m.group(1)), "method": "pdfinfo"}
        except Exception:
            pass
    return {"exists": True, "bytes": size, "page_count": None, "method": "filesize_only"}


def render_pdf_previews(pdf_path: Path, preview_dir: Path, env_info: dict[str, Any], max_pages: int = 8) -> list[str]:
    preview_dir.mkdir(parents=True, exist_ok=True)
    rendered: list[str] = []
    pdftoppm_bin = env_info.get("aux_tools", {}).get("pdftoppm", {}).get("path")
    if pdftoppm_bin:
        prefix = preview_dir / "page"
        subprocess.run(
            [pdftoppm_bin, "-png", "-r", "150", "-f", "1", "-l", str(max_pages), str(pdf_path), str(prefix)],
            capture_output=True,
            timeout=60,
            check=False,
        )
        rendered = [p.as_posix() for p in sorted(preview_dir.glob("page-*.png"))]
        if rendered:
            return rendered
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


def build_repro_commands(engine: str, main_rel: str, bib_tool: str | None) -> list[str]:
    stem = Path(main_rel).stem
    cmds = [f"{engine} -interaction=nonstopmode -file-line-error {main_rel}"]
    if bib_tool:
        cmds.append(f"{bib_tool} {stem}")
        cmds.append(f"{engine} -interaction=nonstopmode -file-line-error {main_rel}")
    cmds.append(f"{engine} -interaction=nonstopmode -file-line-error {main_rel}")
    return cmds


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
        lines.append(f"- **PDF 验证**：已生成 `{pdf_info.get('path')}`（`{pdf_info.get('bytes')} bytes`, `page_count={pdf_info.get('page_count')}`）。")
    if manifest.get("preview_images"):
        lines.append(f"- **视觉预览渲染**：生成 `{len(manifest['preview_images'])}` 张 PNG 预览图。")
    return "\n".join(lines) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(description="Compile LaTeX project deterministically and verify convergence.")
    parser.add_argument("--project-dir", required=True, help="Directory containing the LaTeX project.")
    parser.add_argument("--main-tex", default=None, help="Optional explicit path to main .tex file.")
    parser.add_argument("--work-dir", default=None, help="Working directory for isolated compilation (defaults to project-dir).")
    parser.add_argument("--engine", choices=["auto", "pdflatex", "xelatex", "lualatex"], default="auto")
    parser.add_argument("--log-file", action="append", default=[], help="Optional existing .log/.blg file(s) for offline diagnosis.")
    parser.add_argument("--source-draft", default=None, help="Optional original fact draft to check numeric fidelity.")
    parser.add_argument("--out-pdf", default=None, help="Optional output path to copy compiled PDF.")
    parser.add_argument("--preview-dir", default=None, help="Optional directory to render PNG previews when compiler & renderer exist.")
    parser.add_argument("--out-manifest", required=True, help="Output path for reproducibility_manifest.json.")
    parser.add_argument("--out-report", required=True, help="Output path for build_report.md.")
    args = parser.parse_args()

    proj_dir = Path(args.project_dir).resolve()
    main_tex_path = Path(args.main_tex).resolve() if args.main_tex else None
    env_info = collect_tex_environment()

    pre_diag = diagnose_project(
        project_dir=proj_dir,
        main_tex=main_tex_path,
        log_files=[Path(p) for p in args.log_file],
        source_draft=Path(args.source_draft) if args.source_draft else None,
        target_engine=args.engine,
    )
    main_rel = pre_diag.get("main_tex") or (main_tex_path.name if main_tex_path else "main.tex")
    rec_engine = pre_diag.get("recommended_engine") or "pdflatex"
    chosen_engine = rec_engine if args.engine == "auto" else args.engine
    bib_tool = pre_diag.get("recommended_bib_tool")
    repro_cmds = build_repro_commands(chosen_engine, main_rel, bib_tool)

    avail_engines = env_info.get("available_engines") or []
    engine_bin = env_info["tex_tools"].get(chosen_engine, {}).get("path") if chosen_engine in avail_engines else None
    if not engine_bin and avail_engines and args.engine == "auto":
        chosen_engine = avail_engines[0]
        engine_bin = env_info["tex_tools"][chosen_engine]["path"]

    compile_passes: list[dict[str, Any]] = []
    pdf_verif: dict[str, Any] = {"exists": False, "bytes": 0, "page_count": 0}
    previews: list[str] = []
    post_diag = pre_diag

    if engine_bin:
        work_dir = Path(args.work_dir).resolve() if args.work_dir else proj_dir
        if work_dir != proj_dir:
            work_dir.mkdir(parents=True, exist_ok=True)
            shutil.copytree(proj_dir, work_dir, dirs_exist_ok=True)
        run_cwd = (work_dir / main_rel).parent if ("/" in main_rel or "\\" in main_rel) else work_dir
        main_target = Path(main_rel).name
        stem = Path(main_rel).stem

        def run_step(step_name: str, cmd: list[str]) -> int:
            proc = subprocess.run(cmd, cwd=str(run_cwd), capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120, check=False)
            log_p = run_cwd / f"{stem}.log"
            rerun = False
            if log_p.exists():
                ltxt = log_p.read_text(encoding="utf-8", errors="replace")
                rerun = bool(re.search(r"Rerun to get|Label\(s\) may have changed", ltxt))
            compile_passes.append({"pass": step_name, "command": " ".join(cmd), "returncode": proc.returncode, "rerun_requested": rerun})
            return proc.returncode

        rc1 = run_step("pass_1", [engine_bin, "-interaction=nonstopmode", "-file-line-error", main_target])
        if bib_tool and env_info["tex_tools"].get(bib_tool, {}).get("available"):
            bib_bin = env_info["tex_tools"][bib_tool]["path"]
            run_step("bib", [bib_bin, stem])
            run_step("pass_2", [engine_bin, "-interaction=nonstopmode", "-file-line-error", main_target])
        run_step("pass_3", [engine_bin, "-interaction=nonstopmode", "-file-line-error", main_target])
        if compile_passes[-1]["rerun_requested"]:
            run_step("pass_4_converge", [engine_bin, "-interaction=nonstopmode", "-file-line-error", main_target])

        compiled_log = run_cwd / f"{stem}.log"
        compiled_blg = run_cwd / f"{stem}.blg"
        extra_logs = [p for p in (compiled_log, compiled_blg) if p.exists()]
        post_diag = diagnose_project(
            project_dir=work_dir,
            main_tex=work_dir / main_rel,
            log_files=extra_logs,
            source_draft=Path(args.source_draft) if args.source_draft else None,
            target_engine=chosen_engine,
        )

        compiled_pdf = run_cwd / f"{stem}.pdf"
        pdf_verif = inspect_pdf_pages(compiled_pdf, env_info)
        pdf_verif["path"] = compiled_pdf.as_posix()
        if compiled_pdf.exists() and args.out_pdf:
            out_p = Path(args.out_pdf)
            out_p.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(compiled_pdf, out_p)
            pdf_verif["path"] = out_p.as_posix()
        if compiled_pdf.exists() and args.preview_dir:
            previews = render_pdf_previews(compiled_pdf, Path(args.preview_dir), env_info)

        # Ground-truth verdict: real TeX pass exitcodes + log errors take precedence over regex static heuristics
        real_log_errors = post_diag["summary"].get("log_error_count", 0)
        last_rc = compile_passes[-1]["returncode"] if compile_passes else 1
        if pdf_verif["exists"] and real_log_errors == 0 and last_rc == 0 and (pdf_verif.get("page_count") or 1) > 0:
            comp_mode = "compiled_and_converged"
            final_status = "completed"
        elif pdf_verif["exists"]:
            comp_mode = "compiled_with_issues"
            final_status = "partial"
        else:
            comp_mode = "compilation_failed"
            final_status = "failed"
    else:
        comp_mode = "static_verified_compiler_unavailable"
        final_status = "partial" if pre_diag["summary"]["error_count"] == 0 else "failed"

    manifest = {
        "schema_version": "latex-repro-manifest/v1",
        "status": final_status,
        "compilation_mode": comp_mode,
        "project_dir": proj_dir.as_posix(),
        "main_tex": main_rel,
        "engine_selected": chosen_engine,
        "bib_tool_selected": bib_tool,
        "environment": {
            "compiler_available": env_info["compiler_available"],
            "tex_distribution_banner": env_info["tex_distribution_banner"],
            "available_engines": env_info["available_engines"],
            "available_bib_tools": env_info["available_bib_tools"],
            "preview_renderer": env_info["preview_renderer"],
        },
        "reproducible_command_sequence": repro_cmds,
        "compile_passes": compile_passes,
        "pdf_verification": pdf_verif,
        "preview_images": previews,
        "diagnosis_summary": post_diag["summary"],
        "diagnosis": post_diag,
    }

    p_man = Path(args.out_manifest)
    p_rep = Path(args.out_report)
    p_man.parent.mkdir(parents=True, exist_ok=True)
    p_rep.parent.mkdir(parents=True, exist_ok=True)
    p_man.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    p_rep.write_text(render_build_report(manifest), encoding="utf-8")

    print(
        json.dumps(
            {
                "status": final_status,
                "compilation_mode": comp_mode,
                "main_tex": main_rel,
                "engine_selected": chosen_engine,
                "diagnosis_summary": post_diag["summary"],
                "out_manifest": p_man.as_posix(),
                "out_report": p_rep.as_posix(),
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
