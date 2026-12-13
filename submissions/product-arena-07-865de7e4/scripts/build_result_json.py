#!/usr/bin/env python3
"""Assemble `/app/output/result.json` compliant with Harbor runtime contract for Writing 13 (LaTeX)."""

from __future__ import annotations

import sys

sys.dont_write_bytecode = True

import argparse
import json
import re
from pathlib import Path
from typing import Any


CONTRACT_ALIAS_MAP: dict[str, str] = {
    "caseid": "case_id",
    "inputid": "case_id",
    "id": "case_id",
    "输入标识": "case_id",
    "案例标识": "case_id",
    "任务标识": "case_id",
    "status": "status",
    "runstatus": "status",
    "executionstatus": "status",
    "运行状态": "status",
    "状态": "status",
    "summary": "summary",
    "overview": "summary",
    "摘要": "summary",
    "总结": "summary",
    "sources": "sources",
    "sourcefiles": "sources",
    "inputs": "sources",
    "来源": "sources",
    "输入文件": "sources",
    "targetartifact": "target_artifact",
    "targetoutput": "target_artifact",
    "deliverable": "target_artifact",
    "deliverables": "target_artifact",
    "mainresult": "target_artifact",
    "primaryresult": "target_artifact",
    "output": "target_artifact",
    "outputs": "target_artifact",
    "目标产物": "target_artifact",
    "主结果": "target_artifact",
    "交付物": "target_artifact",
    "factsourcemapping": "fact_source_mapping",
    "provenance": "fact_source_mapping",
    "evidence": "fact_source_mapping",
    "sourcemap": "fact_source_mapping",
    "sourcemapping": "fact_source_mapping",
    "事实与来源映射": "fact_source_mapping",
    "证据来源定位": "fact_source_mapping",
    "来源映射": "fact_source_mapping",
    "versionandboundaries": "version_and_boundaries",
    "boundaries": "version_and_boundaries",
    "limits": "version_and_boundaries",
    "limitations": "version_and_boundaries",
    "reproducibility": "version_and_boundaries",
    "reproducibilitymanifest": "version_and_boundaries",
    "版本与边界": "version_and_boundaries",
    "边界与限制": "version_and_boundaries",
    "版本边界": "version_and_boundaries",
    "uncertainty": "uncertainty",
    "uncertainties": "uncertainty",
    "openquestions": "uncertainty",
    "manualconfirmations": "uncertainty",
    "不确定性": "uncertainty",
    "待确认项": "uncertainty",
    "changerecords": "change_records",
    "changes": "change_records",
    "changelog": "change_records",
    "diff": "change_records",
    "修改记录": "change_records",
    "变更记录": "change_records",
    "artifacts": "artifacts",
    "artifactpaths": "artifacts",
    "files": "artifacts",
    "产物": "artifacts",
    "产物路径": "artifacts",
    "maintex": "main_tex",
    "主文件": "main_tex",
    "compiledpdf": "compiled_pdf",
    "pdf": "compiled_pdf",
}

STATUS_ENUM_SYNONYMS: dict[str, tuple[str, ...]] = {
    "completed": ("completed", "complete", "success", "succeeded", "ok", "done", "passed", "pass"),
    "partial": ("partial", "incomplete", "warning", "degraded"),
    "failed": ("failed", "failure", "error", "fail"),
}


def _norm_key(key: str) -> str:
    return re.sub(r"[\s_\-/\\.:：]+", "", key.strip().lower())


def _is_populated_value(val: Any) -> bool:
    if val is None:
        return False
    if isinstance(val, str):
        return bool(val.strip())
    if isinstance(val, (list, dict)):
        return len(val) > 0
    return True


def _coerce_for_spec(val: Any, spec: Any) -> Any:
    if isinstance(spec, dict):
        enum_vals = spec.get("enum")
        if isinstance(enum_vals, list) and isinstance(val, str) and val not in enum_vals:
            low_map = {str(e).lower(): e for e in enum_vals}
            for cand in STATUS_ENUM_SYNONYMS.get(val.lower(), ()):
                if cand in low_map:
                    return low_map[cand]
        stype = spec.get("type")
        if stype == "string" and not isinstance(val, str):
            return json.dumps(val, ensure_ascii=False)
        if stype == "array" and not isinstance(val, list):
            return [] if val is None else [val]
        if stype == "object" and not isinstance(val, dict):
            return {} if val is None else {"value": val}
    elif isinstance(spec, list) and all(isinstance(x, str) for x in spec) and isinstance(val, str):
        if val not in spec:
            low_map = {x.lower(): x for x in spec}
            for cand in STATUS_ENUM_SYNONYMS.get(val.lower(), ()):
                if cand in low_map:
                    return low_map[cand]
    return val


def load_json_optional(path: str | None) -> tuple[dict[str, Any], str | None]:
    if not path:
        return {}, None
    p = Path(path)
    if not p.exists():
        return {}, f"File not found: {p.as_posix()}"
    try:
        data = json.loads(p.read_text(encoding="utf-8-sig"))
        if not isinstance(data, dict):
            return {}, f"Expected JSON object in {p.as_posix()}, got {type(data).__name__}"
        return data, None
    except (OSError, json.JSONDecodeError) as exc:
        return {}, f"Failed to parse JSON {p.as_posix()}: {exc}"


def existing_posix(path: str | None) -> str | None:
    if not path:
        return None
    p = Path(path)
    return p.as_posix() if p.exists() else None


def populate_output_contract(contract: Any, pool: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
    populated: dict[str, Any] = {}
    mapped_fields: list[str] = []
    unmapped_fields: list[str] = []
    required_set: set[str] | None = None

    entries: list[tuple[str, Any]] = []
    if isinstance(contract, dict):
        if isinstance(contract.get("required"), list):
            required_set = {str(x) for x in contract["required"] if isinstance(x, str)}
        props = contract.get("properties") if isinstance(contract.get("properties"), dict) else contract
        for key, spec in props.items():
            if isinstance(key, str):
                entries.append((key, spec))
    elif isinstance(contract, list):
        for item in contract:
            if isinstance(item, str):
                entries.append((item, None))
            elif isinstance(item, dict):
                fname = item.get("name") or item.get("field") or item.get("key")
                if isinstance(fname, str) and fname.strip():
                    entries.append((fname.strip(), item))

    for key, spec in entries:
        pool_key: str | None = None
        if key in pool:
            pool_key = key
        else:
            nk = _norm_key(key)
            cand = CONTRACT_ALIAS_MAP.get(nk)
            if cand and cand in pool:
                pool_key = cand

        if pool_key is not None:
            populated[key] = _coerce_for_spec(pool[pool_key], spec)
            mapped_fields.append(key)
        else:
            unmapped_fields.append(key)
            if isinstance(spec, dict) and spec.get("type") == "array":
                populated[key] = []
            elif isinstance(spec, dict) and spec.get("type") == "object":
                populated[key] = {}
            elif isinstance(spec, dict) and spec.get("type") == "string":
                populated[key] = ""
            else:
                populated[key] = None

    unmapped_required = (
        [f for f in unmapped_fields if f in required_set]
        if required_set is not None
        else list(unmapped_fields)
    )
    coverage = {
        "total_contract_fields": len(entries),
        "mapped_fields": mapped_fields,
        "unmapped_fields": unmapped_fields,
        "unmapped_required_fields": unmapped_required,
    }
    return populated, coverage


def classify_boundaries(
    manifest: dict[str, Any],
    diag: dict[str, Any],
    case_json_err: str | None,
    case_id_source: str,
    unmapped_fields: list[str],
) -> dict[str, list[dict[str, Any]]]:
    """Explicitly separate missing materials, indeterminate items, and runtime failures."""
    missing_materials: list[dict[str, Any]] = []
    indeterminate_items: list[dict[str, Any]] = []
    runtime_failures: list[dict[str, Any]] = []

    env = manifest.get("environment") or {}
    if not env.get("compiler_available"):
        missing_materials.append(
            {
                "kind": "missing_compiler",
                "detail": "No TeX compiler (pdflatex/xelatex/lualatex) installed in runtime environment.",
            }
        )
    if manifest.get("missing_bib_tool"):
        missing_materials.append(
            {
                "kind": "missing_bib_tool",
                "detail": f"Required bibliography tool `{manifest['missing_bib_tool']}` is not installed.",
            }
        )
    if case_id_source != "case_json":
        missing_materials.append(
            {
                "kind": "missing_case_json",
                "detail": case_json_err or "case.json was not provided or lacked case_id; used fallback identifier.",
            }
        )

    for mf in (manifest.get("loaded_package_versions") or {}).get("missing_fonts") or []:
        missing_materials.append({"kind": "missing_font", "detail": str(mf)})

    for iss in diag.get("issues") or []:
        code = str(iss.get("code") or "")
        msg = str(iss.get("message") or "")
        if code in {"NO_MAIN_TEX_FOUND", "NON_UTF8_ENCODING"}:
            runtime_failures.append({"code": code, "file": iss.get("file"), "detail": msg})
        elif code.startswith(("MISSING_", "LOG_FILE_NOT_FOUND", "LOG_MISSING_FONT", "GRAPHIC_NOT_FOUND")):
            missing_materials.append({"code": code, "file": iss.get("file"), "detail": msg})
        elif code.startswith(("UNDEFINED_", "FACT_UNGROUNDED")):
            indeterminate_items.append({"code": code, "file": iss.get("file"), "detail": msg})

    for rf in manifest.get("runtime_failures") or []:
        runtime_failures.append(rf if isinstance(rf, dict) else {"detail": str(rf)})

    pdf_v = manifest.get("pdf_verification") or {}
    if pdf_v.get("exists") and not pdf_v.get("text_extracted", False):
        indeterminate_items.append(
            {
                "kind": "unverified_pdf_text",
                "detail": f"PDF exists ({pdf_v.get('bytes')} bytes) but text/page verification failed (method={pdf_v.get('method')}).",
            }
        )
    if (pdf_v.get("unresolved_markers_count") or 0) > 0:
        indeterminate_items.append(
            {
                "kind": "pdf_unresolved_markers",
                "detail": f"Detected {pdf_v['unresolved_markers_count']} literal '??'/'[?]' marker(s) in compiled PDF.",
            }
        )

    for cf in manifest.get("manual_confirmations") or []:
        indeterminate_items.append(cf if isinstance(cf, dict) else {"kind": "manual_confirmation", "detail": str(cf)})

    if unmapped_fields:
        indeterminate_items.append(
            {
                "kind": "unmapped_output_contract_fields",
                "detail": f"Unmapped output_contract fields left empty/null rather than fabricated: {unmapped_fields}",
            }
        )

    return {
        "missing_materials": missing_materials,
        "indeterminate_items": indeterminate_items,
        "runtime_failures": runtime_failures,
    }


def assemble_result_json(
    case_json_path: str | None,
    manifest_path: str,
    main_tex_path: str | None,
    report_md_path: str | None = None,
    diff_path: str | None = None,
    overrides_json_path: str | None = None,
    out_path: str = "result.json",
    explicit_status: str | None = None,
) -> dict[str, Any]:
    case_data, case_json_err = load_json_optional(case_json_path)
    manifest, _ = load_json_optional(manifest_path)
    overrides_exists = bool(overrides_json_path and Path(overrides_json_path).exists())
    overrides, raw_overrides_err = load_json_optional(overrides_json_path)
    overrides_err = raw_overrides_err if overrides_exists else None

    raw_case_id = case_data.get("case_id") or case_data.get("id")
    if raw_case_id:
        case_id = str(raw_case_id)
        case_id_source = "case_json"
    else:
        case_id = "local-latex-case"
        case_id_source = "fallback_missing_case_json"

    tex_path = Path(main_tex_path) if main_tex_path else None
    tex_exists = bool(tex_path and tex_path.exists() and tex_path.is_file())
    tex_text = tex_path.read_text(encoding="utf-8-sig", errors="replace") if tex_exists and tex_path else ""

    honest_status = explicit_status or manifest.get("status") or ("failed" if not tex_text.strip() else "partial")
    diag = manifest.get("diagnosis") or {}
    diag_sum = manifest.get("diagnosis_summary") or {}
    topo = diag.get("topology") or {}
    fid = manifest.get("fidelity_verification") or {}
    resolved_diff = existing_posix(diff_path or manifest.get("unified_diff_path"))

    artifacts = {
        "main_tex": tex_path.as_posix() if tex_exists and tex_path else None,
        "reproducibility_manifest_json": existing_posix(manifest_path),
        "build_report_md": existing_posix(report_md_path),
        "unified_diff": resolved_diff,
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
        "main_tex_path": tex_path.as_posix() if tex_exists and tex_path else None,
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
        "fidelity_verification": fid,
    }
    version_and_boundaries: dict[str, Any] = {
        "case_id_source": case_id_source,
        "compilation_mode": manifest.get("compilation_mode"),
        "environment": manifest.get("environment", {}),
        "loaded_package_versions": manifest.get("loaded_package_versions", {}),
        "reproducible_command_sequence": manifest.get("reproducible_command_sequence", []),
        "compile_passes": manifest.get("compile_passes", []),
        "pdf_verification": manifest.get("pdf_verification", {}),
        "manual_confirmations": manifest.get("manual_confirmations", []),
        "issues": diag.get("issues", []),
    }
    change_records = [
        {
            "stage": "deterministic_autofix",
            "autofixes_applied": len(manifest.get("autofix_changelog") or []),
            "entries": (manifest.get("autofix_changelog") or [])[:40],
        },
        {
            "stage": "manual_semantic_edits",
            "edits_count": len(manifest.get("manual_semantic_changes") or []),
            "entries": manifest.get("manual_semantic_changes") or [],
        },
        {
            "stage": "static_and_log_diagnosis",
            "error_count": diag_sum.get("error_count", 0),
            "warning_count": diag_sum.get("warning_count", 0),
        },
        {
            "stage": "reproducible_build_verification",
            "compilation_mode": manifest.get("compilation_mode"),
            "passes_executed": len(manifest.get("compile_passes") or []),
            "unified_diff": resolved_diff,
            "modified_files": fid.get("modified_files", []),
            "added_files": fid.get("added_files", []),
            "removed_files": fid.get("removed_files", []),
        },
    ]

    pool: dict[str, Any] = {
        "case_id": case_id,
        "status": honest_status,
        "summary": summary_text,
        "sources": topo.get("tex_files", []) + topo.get("bib_files", []),
        "main_tex": artifacts["main_tex"],
        "compiled_pdf": artifacts["compiled_pdf"],
        "reproducibility_manifest": version_and_boundaries,
        "target_artifact": target_artifact,
        "fact_source_mapping": fact_source_mapping,
        "version_and_boundaries": version_and_boundaries,
        "uncertainty": {},
        "change_records": change_records,
        "artifacts": artifacts,
        "audit_summary": diag_sum,
    }

    # Merge validated non-empty overrides into pool BEFORE contract population so all
    # fields go through the same schema coercion and coverage accounting path.
    protected_keys = {"status", "contract_coverage", "uncertainty", "version_and_boundaries"}
    if case_id_source == "case_json":
        protected_keys.add("case_id")
    safe_overrides: dict[str, Any] = {}
    if overrides:
        for k, v in overrides.items():
            if k in protected_keys:
                continue
            safe_overrides[k] = v
            if _is_populated_value(v):
                pool[k] = v

    result, contract_coverage = populate_output_contract(case_data.get("output_contract"), pool)

    # Unmapped required contract fields or malformed overrides must NEVER report status="completed"
    if (contract_coverage["unmapped_required_fields"] or overrides_err) and honest_status == "completed":
        honest_status = "partial"
        pool["status"] = honest_status

    boundaries = classify_boundaries(
        manifest=manifest,
        diag=diag,
        case_json_err=case_json_err,
        case_id_source=case_id_source,
        unmapped_fields=contract_coverage["unmapped_fields"],
    )
    if overrides_err:
        boundaries["runtime_failures"].append(
            {
                "code": "INVALID_OVERRIDES_JSON",
                "file": overrides_json_path,
                "detail": overrides_err,
            }
        )
    version_and_boundaries["boundary_classification"] = boundaries
    uncertainty_block = {
        "compiler_available": (manifest.get("environment") or {}).get("compiler_available", False),
        "unresolved_pdf_markers": (manifest.get("pdf_verification") or {}).get("unresolved_markers_count", 0),
        "manual_confirmations": manifest.get("manual_confirmations", []),
        "missing_materials": boundaries["missing_materials"],
        "indeterminate_items": boundaries["indeterminate_items"],
        "runtime_failures": boundaries["runtime_failures"],
        "issues": diag.get("issues", []),
    }
    pool["uncertainty"] = uncertainty_block

    # Single authoritative contract population pass with final honest_status & boundary data
    if case_data.get("output_contract") is not None:
        result, contract_coverage = populate_output_contract(case_data.get("output_contract"), pool)

    contract_keys = set(result.keys())
    core_payload = {
        "case_id": case_id,
        "status": honest_status,
        "summary": summary_text,
        "sources": pool["sources"],
        "target_artifact": target_artifact,
        "fact_source_mapping": fact_source_mapping,
        "version_and_boundaries": version_and_boundaries,
        "uncertainty": uncertainty_block,
        "change_records": change_records,
        "artifacts": artifacts,
        "audit_summary": diag_sum,
        "contract_coverage": contract_coverage,
    }
    result.update(core_payload)
    # Include any extra non-contract override keys without overwriting coerced contract fields or protected keys
    for k, v in safe_overrides.items():
        if k not in contract_keys and k not in core_payload:
            result[k] = v

    out_p = Path(out_path)
    out_p.parent.mkdir(parents=True, exist_ok=True)
    out_p.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")

    return {
        "status": "written",
        "out": out_p.as_posix(),
        "case_id": case_id,
        "case_id_source": case_id_source,
        "honest_status": honest_status,
        "compilation_mode": manifest.get("compilation_mode"),
        "errors": diag_sum.get("error_count", 0),
        "contract_coverage": contract_coverage,
        "overrides_error": overrides_err,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Build Harbor-compliant result.json for LaTeX writing & compilation.")
    parser.add_argument("--case-json", default=None, help="Optional path to /input/case.json.")
    parser.add_argument("--manifest", required=True, help="Path to reproducibility_manifest.json.")
    parser.add_argument("--main-tex", required=True, help="Path to deliverable main .tex file.")
    parser.add_argument("--report-md", default=None, help="Optional path to build_report.md.")
    parser.add_argument("--diff", default=None, help="Optional path to unified changes.diff.")
    parser.add_argument("--overrides-json", default=None, help="Optional JSON overrides.")
    parser.add_argument("--out", default="result.json", help="Output path for result.json.")
    parser.add_argument("--status", choices=["completed", "partial", "failed"], default=None)
    args = parser.parse_args()

    res = assemble_result_json(
        case_json_path=args.case_json,
        manifest_path=args.manifest,
        main_tex_path=args.main_tex,
        report_md_path=args.report_md,
        diff_path=args.diff,
        overrides_json_path=args.overrides_json,
        out_path=args.out,
        explicit_status=args.status,
    )
    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
