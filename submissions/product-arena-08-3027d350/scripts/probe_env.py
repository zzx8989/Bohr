#!/usr/bin/env python3
"""Probe local/Harbor environment for available PDF, rendering, and OCR backends."""

from __future__ import annotations

import argparse
import importlib
import json
import shutil
import sys
from pathlib import Path
from typing import Any


def probe_python_module(mod_name: str) -> dict[str, Any]:
    """Check whether a Python module is importable and report its version."""
    try:
        mod = importlib.import_module(mod_name)
        version = getattr(mod, "__version__", getattr(mod, "VERSION", "installed"))
        return {"available": True, "version": str(version)}
    except Exception as exc:
        return {"available": False, "reason": f"{type(exc).__name__}: {exc}"}


def probe_cli_tool(cmd_name: str) -> dict[str, Any]:
    """Check whether a CLI binary is discoverable on PATH."""
    found = shutil.which(cmd_name)
    return {"available": bool(found), "path": found}


def collect_capabilities() -> dict[str, Any]:
    """Collect all PDF parsing, decryption, rendering, and OCR capabilities."""
    python_mods = {
        name: probe_python_module(name)
        for name in (
            "fitz",
            "pdfplumber",
            "pypdf",
            "pdfminer",
            "pypdfium2",
            "cryptography",
            "pytesseract",
            "PIL",
        )
    }
    cli_tools = {
        name: probe_cli_tool(name)
        for name in ("pdftotext", "pdftoppm", "pdfimages", "qpdf", "tesseract", "mutool")
    }

    preferred_text_backend = "none"
    if python_mods["fitz"]["available"]:
        preferred_text_backend = "fitz"
    elif python_mods["pypdf"]["available"]:
        preferred_text_backend = "pypdf_layout"
    elif cli_tools["pdftotext"]["available"]:
        preferred_text_backend = "pdftotext"

    can_ocr = (
        (cli_tools["tesseract"]["available"] or python_mods["pytesseract"]["available"])
        and (
            python_mods["fitz"]["available"]
            or python_mods["pypdfium2"]["available"]
            or cli_tools["pdftoppm"]["available"]
        )
    )

    return {
        "python_version": sys.version.split()[0],
        "python_modules": python_mods,
        "cli_tools": cli_tools,
        "preferred_text_backend": preferred_text_backend,
        "can_decrypt_aes": python_mods["cryptography"]["available"]
        or python_mods["fitz"]["available"]
        or cli_tools["qpdf"]["available"],
        "can_render_pages": (
            python_mods["fitz"]["available"]
            or python_mods["pypdfium2"]["available"]
            or cli_tools["pdftoppm"]["available"]
        ),
        "can_ocr": can_ocr,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Probe PDF parsing and OCR capabilities.")
    parser.add_argument("--out", default=None, help="Optional JSON output path.")
    args = parser.parse_args()

    caps = collect_capabilities()
    rendered = json.dumps(caps, ensure_ascii=False, indent=2)
    if args.out:
        out_path = Path(args.out)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(rendered, encoding="utf-8")
    print(rendered)
    return 0


if __name__ == "__main__":
    sys.exit(main())
