#!/usr/bin/env python3
"""Assemble `/app/output/result.json` compliant with Harbor runtime contract for Writing 13 (LaTeX)."""

from __future__ import annotations

import sys

sys.dont_write_bytecode = True

import argparse
import json
from pathlib import Path
from typing import Any


def load_json_optional(path: str | None) -> dict[str, Any]:
    if not path:
        return {}
    p = Path(path)
    if not p.exists():
        return {}
    return json.loads(p.read_text(encoding="utf-8-sig"))


def existing_posix(path: str | None) -> str | None:
    if not path:
        return None
    p = Path(path)
    return p.as_posix() if p.exists() else None


def populate_output_contract(contract: Any, pool: dict[str, Any], summary_text: str) -> dict[str, Any]:
    populated: dict[str, Any] = {}
    if isinstance(contract, dict):
        props = contract.get("properties") if isinstance(contract.get("properties"), dict) else contract
        for key, spec in props.items():
            if key in pool:
                populated[key] = pool[key]
            elif isinstance(spec, dict) and spec.get("type") == "array":
                populated[key] = []
            elif isinstance(spec, dict) and spec.get("type") == "object":
                populated[key] = {}
            elif isinstance(spec, dict) and spec.get("type") == "string":
                populated[key] = summary_text
            elif isinstance(spec, dict):
                populated[key] = dict(spec) if "type" not in spec else {}
            elif isinstance(spec, list):
                populated[key] = list(spec)
            else:
                populated[key] = summary_text
    elif isinstance(contract, list):
        for key in contract:
            if isinstance(key, str):
                populated[key] = pool.get(key, summary_text)
    return populated


def main() -> int:
    parser = argparse.ArgumentParser(description="Build Harbor-compliant result.json for LaTeX writing & compilation.")
    parser.add_argument("--case-json", default=None, help="Optional path to /input/case.json.")
    parser.add_argument("--manifest", required=True, help="Path to reproducibility_manifest.json.")
    parser.add_argument("--main-tex", required=True, help="Path to deliverable main .tex file.")
    parser.add_argument("--report-md", default=None, help="Optional path to build_report.md.")
    parser.add_argument("--overrides-json", default=None, help="Optional JSON overrides.")
    parser.add_argument("--out", default="result.json", help="Output path for result.json.")
    parser.add_argument("--status", choices=["completed", "partial", "failed"], default=None)
    args = parser.parse_args()

    case_data = load_json_optional(args.case_json)
    manifest = load_json_optional(args.manifest)
    overrides = load_json_optional(args.overrides_json)

    case_id = case_data.get("case_id") or case_data.get("id") or "local-latex-case"
    tex_path = Path(args.main_tex)
    tex_text = tex_path.read_text(encoding="utf-8-sig") if tex_path.exists() else ""

    honest_status = args.status or manifest.get("status") or ("failed" if not tex_text.strip() else "partial")
    diag = manifest.get("diagnosis") or {}
    diag_sum = manifest.get("diagnosis_summary") or {}
    topo = diag.get("topology") or {}

    artifacts = {
        "main_tex": tex_path.as_posix() if tex_path.exists() else None,
        "reproducibility_manifest_json": existing_posix(args.manifest),
        "build_report_md": existing_posix(args.report_md),
        "compiled_pdf": (manifest.get("pdf_verification") or {}).get("path") if (manifest.get("pdf_verification") or {}).get("exists") else None,
        "preview_images": manifest.get("preview_images") or [],
    }

    summary_text = (
        f"LaTeX project '{manifest.get('main_tex')}' processed in mode '{manifest.get('compilation_mode')}' "
        f"(engine={manifest.get('engine_selected')}, bib={manifest.get('bib_tool_selected')}). "
        f"Errors={diag_sum.get('error_count', 0)}, Warnings={diag_sum.get('warning_count', 0)}, "
        f"undefined_ref={diag_sum.get('undefined_ref_count', 0)}, undefined_cite={diag_sum.get('undefined_cite_count', 0)}."
    )

    target_artifact = {
        "main_tex_path": tex_path.as_posix(),
        "tex_files": topo.get("tex_files", []),
        "bib_files": topo.get("bib_files", []),
        "compiled_pdf": artifacts["compiled_pdf"],
        "preview_images": artifacts["preview_images"],
        "char_count": len(tex_text),
    }
    fact_source_mapping = {
        "defined_labels": topo.get("defined_labels", []),
        "referenced_labels": topo.get("referenced_labels", []),
        "defined_bib_keys": topo.get("defined_bib_keys", []),
        "cited_keys": topo.get("cited_keys", []),
        "fact_alignment": diag.get("fact_alignment", {}),
    }
    version_and_boundaries = {
        "compilation_mode": manifest.get("compilation_mode"),
        "environment": manifest.get("environment", {}),
        "reproducible_command_sequence": manifest.get("reproducible_command_sequence", []),
        "compile_passes": manifest.get("compile_passes", []),
        "issues": diag.get("issues", []),
    }
    change_records = [
        {
            "stage": "static_and_log_diagnosis",
            "error_count": diag_sum.get("error_count", 0),
            "warning_count": diag_sum.get("warning_count", 0),
        },
        {
            "stage": "reproducible_build_verification",
            "compilation_mode": manifest.get("compilation_mode"),
            "passes_executed": len(manifest.get("compile_passes") or []),
        },
    ]

    pool = {
        "case_id": case_id,
        "status": honest_status,
        "summary": summary_text,
        "sources": topo.get("tex_files", []) + topo.get("bib_files", []),
        "target_artifact": target_artifact,
        "fact_source_mapping": fact_source_mapping,
        "version_and_boundaries": version_and_boundaries,
        "uncertainty": {
            "compiler_available": (manifest.get("environment") or {}).get("compiler_available", False),
            "issues": diag.get("issues", []),
        },
        "change_records": change_records,
        "artifacts": artifacts,
        "audit_summary": diag_sum,
    }

    result = populate_output_contract(case_data.get("output_contract"), pool, summary_text)
    result.update(
        {
            "case_id": case_id,
            "status": honest_status,
            "summary": summary_text,
            "sources": pool["sources"],
            "target_artifact": target_artifact,
            "fact_source_mapping": fact_source_mapping,
            "version_and_boundaries": version_and_boundaries,
            "uncertainty": pool["uncertainty"],
            "change_records": change_records,
            "artifacts": artifacts,
            "audit_summary": diag_sum,
        }
    )
    if overrides:
        result.update(overrides)

    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")

    print(
        json.dumps(
            {
                "status": "written",
                "out": out_path.as_posix(),
                "case_id": case_id,
                "honest_status": honest_status,
                "compilation_mode": manifest.get("compilation_mode"),
                "errors": diag_sum.get("error_count", 0),
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
