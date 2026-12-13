#!/usr/bin/env python3
"""Probe TeX distribution, engines, bibliography processors, font discovery, and PDF preview tools.

Outputs a deterministic `tex_env.json` manifest used by `compile_and_verify.py`
and `build_result_json.py` to guarantee reproducible builds and honest capability boundaries.
Uses Python 3.9+ standard library only (with optional runtime detection of `fitz` and `pypdf`).
"""

from __future__ import annotations

import sys

sys.dont_write_bytecode = True

import argparse
import importlib.metadata
import importlib.util
import json
import platform
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


TEX_BINARIES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("latexmk", ("--version",)),
    ("pdflatex", ("--version",)),
    ("xelatex", ("--version",)),
    ("lualatex", ("--version",)),
    ("bibtex", ("--version",)),
    ("biber", ("--version",)),
    ("kpsewhich", ("--version",)),
)

AUX_BINARIES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("fc-list", ("--version",)),
    ("pdftoppm", ("-v",)),
    ("pdfinfo", ("-v",)),
    ("gs", ("--version",)),
)

FONT_PROBES: tuple[str, ...] = (
    "Latin Modern",
    "Times",
    "Noto Serif",
    "Noto Sans CJK",
    "Noto Serif CJK",
    "Fandol",
    "SimSun",
    "DejaVu",
)


def _run_probe(cmd: list[str], timeout: float = 8.0) -> tuple[int, str]:
    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            check=False,
        )
        combined = "\n".join(
            part.strip() for part in (proc.stdout, proc.stderr) if part and part.strip()
        )
        return proc.returncode, combined
    except (OSError, subprocess.SubprocessError) as exc:
        return -1, f"probe_error: {exc}"


def _first_meaningful_line(output: str) -> str | None:
    for line in output.splitlines():
        cleaned = line.strip()
        if cleaned:
            return cleaned
    return None


def probe_binary(name: str, version_args: tuple[str, ...]) -> dict[str, Any]:
    resolved = shutil.which(name)
    if not resolved:
        return {
            "available": False,
            "path": None,
            "version": None,
        }
    rc, output = _run_probe([resolved, *version_args])
    first_line = _first_meaningful_line(output)
    return {
        "available": True,
        "path": Path(resolved).as_posix(),
        "returncode": rc,
        "version": first_line or "unknown",
    }


def probe_python_module(module_name: str, dist_name: str) -> dict[str, Any]:
    spec = importlib.util.find_spec(module_name)
    if spec is None:
        return {"available": False, "version": None}
    try:
        version = importlib.metadata.version(dist_name)
    except importlib.metadata.PackageNotFoundError:
        version = "installed"
    return {"available": True, "version": version}


def probe_fonts(fc_list_path: str | None) -> dict[str, Any]:
    if not fc_list_path:
        return {
            "font_discovery_available": False,
            "total_font_entries": 0,
            "matched_families": {},
        }
    rc, output = _run_probe([fc_list_path, ":", "family"], timeout=12.0)
    if rc != 0 or not output:
        return {
            "font_discovery_available": False,
            "total_font_entries": 0,
            "matched_families": {},
        }
    lines = [ln.strip() for ln in output.splitlines() if ln.strip()]
    lower_blob = "\n".join(lines).lower()
    matched = {family: (family.lower() in lower_blob) for family in FONT_PROBES}
    return {
        "font_discovery_available": True,
        "total_font_entries": len(lines),
        "matched_families": matched,
    }


def collect_tex_environment() -> dict[str, Any]:
    tex_tools = {name: probe_binary(name, args) for name, args in TEX_BINARIES}
    aux_tools = {name: probe_binary(name, args) for name, args in AUX_BINARIES}
    py_modules = {
        "fitz": probe_python_module("fitz", "PyMuPDF"),
        "pypdf": probe_python_module("pypdf", "pypdf"),
    }

    available_engines = [
        eng for eng in ("pdflatex", "xelatex", "lualatex") if tex_tools[eng]["available"]
    ]
    available_bib = [
        bib for bib in ("bibtex", "biber") if tex_tools[bib]["available"]
    ]

    preview_renderer: str | None = None
    if aux_tools["pdftoppm"]["available"]:
        preview_renderer = "pdftoppm"
    elif py_modules["fitz"]["available"]:
        preview_renderer = "fitz"
    elif aux_tools["gs"]["available"]:
        preview_renderer = "gs"

    tex_distro = None
    for eng in available_engines:
        ver = tex_tools[eng].get("version") or ""
        if ver:
            tex_distro = ver
            break

    fonts_info = probe_fonts(aux_tools["fc-list"]["path"])

    return {
        "probed_at_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "platform": {
            "system": platform.system(),
            "release": platform.release(),
            "machine": platform.machine(),
            "python_version": platform.python_version(),
        },
        "compiler_available": bool(available_engines),
        "tex_distribution_banner": tex_distro,
        "available_engines": available_engines,
        "available_bib_tools": available_bib,
        "default_engine": available_engines[0] if available_engines else None,
        "cjk_capable_engine": (
            "xelatex"
            if tex_tools["xelatex"]["available"]
            else ("lualatex" if tex_tools["lualatex"]["available"] else None)
        ),
        "preview_renderer": preview_renderer,
        "tex_tools": tex_tools,
        "aux_tools": aux_tools,
        "python_pdf_modules": py_modules,
        "fonts": fonts_info,
    }


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Probe TeX engines, font discovery, and PDF preview capabilities."
    )
    parser.add_argument(
        "--out",
        default=None,
        help="Optional output path for tex_env.json.",
    )
    args = parser.parse_args()

    env_report = collect_tex_environment()
    if args.out:
        out_path = Path(args.out)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(
            json.dumps(env_report, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

    print(json.dumps(env_report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
