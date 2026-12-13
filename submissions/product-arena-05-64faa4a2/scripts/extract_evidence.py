#!/usr/bin/env python3
"""Extract verifiable facts, parameters, hardware/software setup, datasets, and conflicts
from research materials (code, configs, logs, CSVs, case.json, and rough drafts).

Pure Python 3 standard library only (no third-party packages required).
"""

from __future__ import annotations

import argparse
import ast
import configparser
import csv
import json
import math
import re
import statistics
import sys
from collections import defaultdict
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

try:
    import tomllib  # Python 3.11+
except ImportError:  # pragma: no cover
    tomllib = None  # type: ignore[assignment]

from text_norm import (
    DIM_CHAIN_PATTERN,
    UNIT_PATTERN,
    canonicalize_value_unit,
    clean_latex_math_for_extraction,
    infer_unit_from_key,
)


SKIP_DIRS = {
    ".git",
    "__pycache__",
    "node_modules",
    ".venv",
    "venv",
    ".pytest_cache",
    ".mypy_cache",
}

MAX_TEXT_BYTES = 512_000

CATEGORY_KEYWORDS = {
    "method_steps": [
        "pipeline", "workflow", "step", "procedure", "algorithm", "fabrication",
        "protocol", "preprocess", "assembly", "calibration", "training", "inference",
        "步骤", "流程", "制备", "搭建", "工艺", "封装", "建模", "预处理", "标定", "激励", "加载", "卸载",
    ],
    "experimental_setup": [
        "gpu", "cpu", "cuda", "pytorch", "tensorflow", "python", "os", "ubuntu",
        "windows", "linux", "seed", "repeat", "trial", "replicate", "hardware",
        "sensor", "rig", "apparatus", "instrument", "chamber", "humidity",
        "temperature", "rh", "oscilloscope", "multimeter", "firmware",
        "环境", "湿度", "温度", "种子", "重复", "硬件", "版本", "试验台", "仪器", "传感器", "电源",
    ],
    "parameters_and_sources": [
        "lr", "learning_rate", "batch_size", "epoch", "epochs", "dropout",
        "weight_decay", "voltage", "current", "frequency", "thickness", "spacing",
        "width", "gap", "pressure", "force", "speed", "threshold", "alpha", "beta",
        "lambda", "radius", "area", "concentration", "flow_rate",
        "电压", "频率", "厚度", "间距", "宽度", "增益", "学习率", "批大小",
        "介电常数", "场强", "线宽", "气隙", "压强", "浓度", "速率",
    ],
    "datasets_and_splits": [
        "dataset", "split", "train", "val", "valid", "validation", "test",
        "specimen", "substrate", "sample", "roughness", "corpus", "benchmark_data",
        "数据集", "划分", "试样", "基材", "样本", "粗糙度", "规格", "几何", "尺寸", "批次",
    ],
    "baselines_and_comparisons": [
        "baseline", "ablation", "compare", "comparison", "control", "benchmark",
        "sota", "metric", "accuracy", "f1", "rmse", "mae", "auc", "bleu", "rouge",
        "adhesion", "shear", "normal_force",
        "基线", "对照", "消融", "指标", "对标", "对比", "评价", "统计", "et al",
    ],
    "reproducibility_and_limitations": [
        "reproduce", "reproducibility", "command", "limitation", "failure",
        "edge_case", "constraint", "license", "url", "commit", "repository",
        "degradation", "breakdown", "leakage", "drift", "overfit",
        "复现", "命令", "局限", "失效", "边界", "限制", "漏电", "击穿", "滞后", "退化",
    ],
}

PARAM_ALIASES = {
    "lr": "learning_rate",
    "learningrate": "learning_rate",
    "bs": "batch_size",
    "batchsize": "batch_size",
    "numepochs": "epochs",
    "maxepochs": "epochs",
    "randomseed": "seed",
    "randomstate": "seed",
    "hv": "voltage",
    "appliedvoltage": "voltage",
    "u0": "voltage",
    "rh": "relative_humidity",
    "humidity": "relative_humidity",
    "temp": "temperature",
}

MARKER_PATTERN = re.compile(
    r"(TODO|TBD|FIXME|XXX|待确认|待补充|缺口|不确定|\[待[^\]]+\])",
    re.IGNORECASE,
)


@dataclass
class EvidenceItem:
    id: str
    category: str
    key: str
    value: Any
    unit: str
    source_file: str
    locator: str
    raw_snippet: str
    source_kind: str  # config | code | log | table | case | draft
    confidence: str = "observed"  # observed | inferred_from_draft


@dataclass
class ConflictItem:
    id: str
    canonical_key: str
    occurrences: list[dict[str, Any]]
    question: str


@dataclass
class GapItem:
    id: str
    category: str
    title: str
    severity: str  # high | medium
    reason: str
    question: str


def normalize_key(name: str) -> str:
    cleaned = re.sub(r"[^a-z0-9]+", "", name.lower())
    return PARAM_ALIASES.get(cleaned, cleaned)


def infer_category(text: str, default: str = "parameters_and_sources") -> str:
    lower = text.lower()
    best_cat = default
    best_hits = 0
    for cat, words in CATEGORY_KEYWORDS.items():
        hits = sum(1 for w in words if w in lower)
        if hits > best_hits:
            best_hits = hits
            best_cat = cat
    return best_cat


def split_value_and_unit(raw: Any) -> tuple[Any, str]:
    if isinstance(raw, (int, float, bool)) or raw is None:
        return raw, ""
    text = str(raw).strip()
    m = UNIT_PATTERN.fullmatch(text)
    if m:
        num_str, unit = m.group(1), m.group(2)
        try:
            num: Any = int(num_str) if re.fullmatch(r"[+-]?\d+", num_str) else float(num_str)
            return num, unit
        except ValueError:
            pass
    return raw, ""


def parse_scalar_yaml(token: str) -> Any:
    s = token.strip()
    if not s or s in {"null", "~", "Null", "NULL"}:
        return None
    if s in {"true", "True", "TRUE"}:
        return True
    if s in {"false", "False", "FALSE"}:
        return False
    if (s.startswith('"') and s.endswith('"')) or (s.startswith("'") and s.endswith("'")):
        return s[1:-1]
    if s.startswith("[") and s.endswith("]"):
        inner = s[1:-1].strip()
        if not inner:
            return []
        return [parse_scalar_yaml(part) for part in inner.split(",")]
    if re.fullmatch(r"-?\d+", s):
        return int(s)
    if re.fullmatch(r"-?\d+\.\d+(?:[eE][+-]?\d+)?", s):
        return float(s)
    return s


def strip_yaml_comment(line: str) -> str:
    in_single = False
    in_double = False
    for idx, ch in enumerate(line):
        if ch == "'" and not in_double:
            in_single = not in_single
        elif ch == '"' and not in_single:
            in_double = not in_double
        elif ch == "#" and not in_single and not in_double:
            if idx == 0 or line[idx - 1].isspace():
                return line[:idx]
    return line


def parse_simple_yaml(text: str) -> dict[str, Any]:
    """Lightweight stdlib-only YAML subset parser covering nested maps and simple lists."""
    root: dict[str, Any] = {}
    stack: list[tuple[int, Any]] = [(-1, root)]

    for raw_line in text.splitlines():
        cleaned = strip_yaml_comment(raw_line).rstrip()
        if not cleaned.strip() or cleaned.strip() in {"---", "..."}:
            continue
        indent = len(cleaned) - len(cleaned.lstrip(" "))
        stripped = cleaned.strip()

        while len(stack) > 1 and indent <= stack[-1][0]:
            stack.pop()
        parent = stack[-1][1]

        if stripped.startswith("- "):
            item_val = stripped[2:].strip()
            if isinstance(parent, list):
                if ":" in item_val and not item_val.startswith(('"', "'")):
                    k, v = item_val.split(":", 1)
                    obj: dict[str, Any] = {k.strip(): parse_scalar_yaml(v)}
                    parent.append(obj)
                    stack.append((indent + 2, obj))
                else:
                    parent.append(parse_scalar_yaml(item_val))
            continue

        if ":" not in stripped:
            continue
        key, val_part = stripped.split(":", 1)
        key = key.strip().strip('"').strip("'")
        val_part = val_part.strip()

        if isinstance(parent, dict):
            if val_part == "":
                # Look ahead could distinguish list vs dict; default to dict unless next is '-'
                child: Any = {}
                parent[key] = child
                stack.append((indent, child))
            else:
                parent[key] = parse_scalar_yaml(val_part)

    # Second pass: convert empty dicts that received list items via parent lookup if needed
    return root


def parse_yaml_lines_with_lists(text: str) -> dict[str, Any]:
    """YAML subset parser supporting key-followed-by-list cleanly."""
    lines = []
    for lineno, raw_line in enumerate(text.splitlines(), start=1):
        cleaned = strip_yaml_comment(raw_line).rstrip()
        if not cleaned.strip() or cleaned.strip() in {"---", "..."}:
            continue
        indent = len(cleaned) - len(cleaned.lstrip(" "))
        lines.append((lineno, indent, cleaned.strip()))

    root: dict[str, Any] = {}
    stack: list[tuple[int, Any]] = [(-1, root)]

    for idx, (_lineno, indent, stripped) in enumerate(lines):
        while len(stack) > 1 and indent <= stack[-1][0]:
            stack.pop()
        parent = stack[-1][1]

        if stripped.startswith("- "):
            val = stripped[2:].strip()
            if isinstance(parent, list):
                if ":" in val and not val.startswith(('"', "'")):
                    k, v = val.split(":", 1)
                    obj: dict[str, Any] = {k.strip(): parse_scalar_yaml(v)}
                    parent.append(obj)
                    stack.append((indent + 1, obj))
                else:
                    parent.append(parse_scalar_yaml(val))
            continue

        if ":" not in stripped or not isinstance(parent, dict):
            continue
        key, val_part = stripped.split(":", 1)
        key = key.strip().strip('"').strip("'")
        val_part = val_part.strip()
        if val_part == "":
            next_is_list = (
                idx + 1 < len(lines)
                and lines[idx + 1][1] > indent
                and lines[idx + 1][2].startswith("- ")
            )
            container: Any = [] if next_is_list else {}
            parent[key] = container
            stack.append((indent, container))
        else:
            parent[key] = parse_scalar_yaml(val_part)
    return root


def flatten_mapping(
    obj: Any, prefix: str = ""
) -> list[tuple[str, Any]]:
    items: list[tuple[str, Any]] = []
    if isinstance(obj, dict):
        for k, v in obj.items():
            full = f"{prefix}.{k}" if prefix else str(k)
            if isinstance(v, (dict, list)) and v:
                items.extend(flatten_mapping(v, full))
            else:
                items.append((full, v))
    elif isinstance(obj, list):
        if all(not isinstance(x, (dict, list)) for x in obj):
            items.append((prefix, obj))
        else:
            for i, x in enumerate(obj):
                items.extend(flatten_mapping(x, f"{prefix}[{i}]"))
    else:
        items.append((prefix, obj))
    return items


class EvidenceCollector:
    def __init__(self, base_dir: Path) -> None:
        self.base_dir = base_dir
        self.items: list[EvidenceItem] = []
        self.case_meta: dict[str, Any] = {}
        self.markers: list[dict[str, str]] = []
        self.parse_errors: list[dict[str, str]] = []
        self.file_summaries: list[dict[str, Any]] = []
        self._counter = 0

    def record_parse_error(self, rel: str, suffix: str, message: str) -> None:
        self.parse_errors.append({"file": rel, "type": suffix, "error": message})
        for entry in reversed(self.file_summaries):
            if entry.get("file") == rel:
                entry["parse_error"] = message
                break

    def add(
        self,
        category: str,
        key: str,
        value: Any,
        source_file: str,
        locator: str,
        raw_snippet: str,
        source_kind: str,
        unit: str = "",
        confidence: str = "observed",
    ) -> None:
        if value is None or value == "" or value == {} or value == []:
            return
        if not unit:
            value, unit = split_value_and_unit(value)
        if not unit:
            unit = infer_unit_from_key(key)
        self._counter += 1
        self.items.append(
            EvidenceItem(
                id=f"EV-{self._counter:04d}",
                category=category,
                key=key,
                value=value,
                unit=unit,
                source_file=source_file,
                locator=locator,
                raw_snippet=raw_snippet[:240],
                source_kind=source_kind,
                confidence=confidence,
            )
        )

    def relpath(self, path: Path) -> str:
        try:
            return path.resolve().relative_to(self.base_dir.resolve()).as_posix()
        except ValueError:
            return path.as_posix()

    def scan_directory(self, directory: Path) -> None:
        if not directory.exists():
            return
        skip_names = {
            "task.md",
            "skill.md",
            "submission.md",
            "prompt.md",
            "instructions.md",
            "rubric.md",
            "github_url.txt",
            "result.json",
            "evidence_inventory.json",
            "audit_report.json",
            "audit_report.md",
            "clarification_checklist.md",
        }
        candidates = sorted(
            p for p in directory.rglob("*")
            if not any(part in SKIP_DIRS for part in p.parts) and p.name.lower() not in skip_names
        )
        for path in candidates:
            if path.is_symlink():
                self.file_summaries.append(
                    {"file": self.relpath(path), "type": path.suffix.lower(), "skipped": "symlink"}
                )
                continue
            if path.is_file():
                self.process_file(path)

    def process_file(self, path: Path) -> None:
        rel = self.relpath(path)
        size = path.stat().st_size
        suffix = path.suffix.lower()
        if size > MAX_TEXT_BYTES and suffix not in {".csv", ".tsv", ".log"}:
            self.file_summaries.append({"file": rel, "type": suffix, "skipped": "exceeds_512KB"})
            return

        try:
            text = path.read_text(encoding="utf-8-sig", errors="replace")
        except OSError as exc:
            self.file_summaries.append({"file": rel, "type": suffix, "error": str(exc)})
            return

        self.file_summaries.append({"file": rel, "type": suffix, "bytes": size})

        if path.name == "case.json":
            self._parse_case_json(rel, text)
        elif suffix == ".json":
            self._parse_json_config(rel, text)
        elif suffix in {".yaml", ".yml"}:
            self._parse_yaml_config(rel, text)
        elif suffix == ".toml":
            self._parse_toml_config(rel, text)
        elif suffix in {".ini", ".cfg", ".env"}:
            self._parse_kv_config(rel, text)
        elif suffix == ".py":
            self._parse_python(rel, text)
        elif suffix in {".c", ".cpp", ".h", ".hpp", ".ino", ".m"}:
            self._parse_c_or_matlab(rel, text)
        elif suffix in {".csv", ".tsv"}:
            self._parse_tabular(rel, path, delimiter="\t" if suffix == ".tsv" else ",")
        elif suffix in {".log", ".out"}:
            self._parse_log(rel, text)
        elif suffix in {".md", ".tex", ".txt"}:
            self._parse_text_doc(rel, text)

    def _parse_case_json(self, rel: str, text: str) -> None:
        try:
            data = json.loads(text)
        except json.JSONDecodeError as exc:
            self.record_parse_error(rel, ".json", f"JSONDecodeError: {exc}")
            return
        if isinstance(data, dict):
            self.case_meta = {
                "case_id": data.get("case_id") or data.get("id"),
                "output_contract": data.get("output_contract"),
                "keys": list(data.keys()),
            }
            # Only ingest explicitly declared scientific fact containers; never pollute
            # evidence_items with Harbor task envelope metadata (budget, output_contract, etc.).
            for fact_key in ("own_facts", "experiment_data", "experiment_config", "parameters", "scientific_facts"):
                sub = data.get(fact_key)
                if isinstance(sub, (dict, list)) and sub:
                    for k, v in flatten_mapping(sub, prefix=fact_key):
                        if isinstance(v, (str, int, float, bool)) and len(str(v)) < 160:
                            self.add(
                                infer_category(k, "parameters_and_sources"),
                                k,
                                v,
                                rel,
                                f"json:{k}",
                                f"{k}={v}",
                                "config",
                            )

    def _parse_json_config(self, rel: str, text: str) -> None:
        try:
            data = json.loads(text)
        except json.JSONDecodeError as exc:
            self.record_parse_error(rel, ".json", f"JSONDecodeError: {exc}")
            return
        for k, v in flatten_mapping(data):
            if isinstance(v, (int, float, bool)) or (isinstance(v, str) and len(v) < 120):
                self.add(
                    infer_category(f"{rel} {k}"),
                    k,
                    v,
                    rel,
                    f"json:{k}",
                    f"{k}: {v}",
                    "config",
                )

    def _parse_yaml_config(self, rel: str, text: str) -> None:
        malformed_lines = []
        for lineno, raw_line in enumerate(text.splitlines(), start=1):
            cleaned = strip_yaml_comment(raw_line).rstrip()
            if not cleaned.strip() or cleaned.strip() in {"---", "..."}:
                continue
            if cleaned.startswith("\t"):
                malformed_lines.append(f"line {lineno}: tab indentation")
            if ":" in cleaned:
                _, vpart = cleaned.split(":", 1)
                vpart = vpart.strip()
                if vpart.startswith("[") and not vpart.endswith("]"):
                    malformed_lines.append(f"line {lineno}: unclosed list bracket")
        if malformed_lines:
            self.record_parse_error(rel, ".yaml", f"Malformed YAML ({'; '.join(malformed_lines[:3])})")
            return
        data = parse_yaml_lines_with_lists(text)
        if not data and any(
            strip_yaml_comment(ln).strip() not in {"", "---", "..."}
            for ln in text.splitlines()
        ):
            self.record_parse_error(rel, ".yaml", "YAML yielded no structured key-value pairs")
            return
        for k, v in flatten_mapping(data):
            if isinstance(v, (int, float, bool)) or (isinstance(v, str) and len(v) < 120):
                self.add(
                    infer_category(f"{rel} {k}"),
                    k,
                    v,
                    rel,
                    f"yaml:{k}",
                    f"{k}: {v}",
                    "config",
                )

    def _parse_toml_config(self, rel: str, text: str) -> None:
        if tomllib is None:
            self._parse_kv_config(rel, text)
            return
        try:
            data = tomllib.loads(text)
        except Exception as exc:
            self.record_parse_error(rel, ".toml", f"TOMLParseError: {exc}")
            return
        for k, v in flatten_mapping(data):
            if isinstance(v, (int, float, bool)) or (isinstance(v, str) and len(v) < 120):
                self.add(
                    infer_category(f"{rel} {k}"),
                    k,
                    v,
                    rel,
                    f"toml:{k}",
                    f"{k} = {v}",
                    "config",
                )

    def _parse_kv_config(self, rel: str, text: str) -> None:
        cp = configparser.ConfigParser()
        try:
            cp.read_string(text)
            for sec in cp.sections():
                for k, v in cp.items(sec):
                    key_path = f"{sec}.{k}"
                    self.add(
                        infer_category(key_path),
                        key_path,
                        parse_scalar_yaml(v),
                        rel,
                        f"ini:{key_path}",
                        f"{k} = {v}",
                        "config",
                    )
            return
        except configparser.Error:
            pass
        for lineno, line in enumerate(text.splitlines(), start=1):
            s = line.strip()
            if not s or s.startswith("#") or "=" not in s:
                continue
            k, v = s.split("=", 1)
            k = k.strip()
            v = v.strip()
            self.add(
                infer_category(k),
                k,
                parse_scalar_yaml(v),
                rel,
                f"line:{lineno}",
                s,
                "config",
            )

    def _parse_python(self, rel: str, text: str) -> None:
        try:
            tree = ast.parse(text)
        except SyntaxError as exc:
            self.record_parse_error(rel, ".py", f"SyntaxError: {exc}")
            return
        lines = text.splitlines()

        for node in ast.walk(tree):
            if isinstance(node, ast.Assign) and len(node.targets) == 1:
                target = node.targets[0]
                if isinstance(target, ast.Name):
                    val = self._safe_eval_literal(node.value)
                    if val is not None:
                        lineno = getattr(node, "lineno", 1)
                        snippet = lines[lineno - 1].strip() if lineno <= len(lines) else ""
                        self.add(
                            infer_category(f"{target.id} {snippet}"),
                            target.id,
                            val,
                            rel,
                            f"line:{lineno}",
                            snippet,
                            "code",
                        )
            elif isinstance(node, ast.Call):
                func_name = self._call_name(node.func)
                lineno = getattr(node, "lineno", 1)
                snippet = lines[lineno - 1].strip() if lineno <= len(lines) else ""
                if func_name.endswith("add_argument") and node.args:
                    flag = self._safe_eval_literal(node.args[0])
                    default_kw = next(
                        (kw.value for kw in node.keywords if kw.arg == "default"), None
                    )
                    default_val = self._safe_eval_literal(default_kw) if default_kw else None
                    if isinstance(flag, str) and default_val is not None:
                        clean_flag = flag.lstrip("-").replace("-", "_")
                        self.add(
                            infer_category(f"{clean_flag} {snippet}"),
                            clean_flag,
                            default_val,
                            rel,
                            f"line:{lineno}",
                            snippet,
                            "code",
                        )
                elif "seed" in func_name.lower() and node.args:
                    seed_val = self._safe_eval_literal(node.args[0])
                    if isinstance(seed_val, int):
                        self.add(
                            "experimental_setup",
                            "seed",
                            seed_val,
                            rel,
                            f"line:{lineno}",
                            snippet,
                            "code",
                        )

    @staticmethod
    def _safe_eval_literal(node: ast.AST | None) -> Any:
        if node is None:
            return None
        try:
            val = ast.literal_eval(node)
            if isinstance(val, (int, float, bool, str)):
                if isinstance(val, str) and len(val) > 100:
                    return None
                return val
        except Exception:
            return None
        return None

    @staticmethod
    def _call_name(node: ast.AST) -> str:
        if isinstance(node, ast.Name):
            return node.id
        if isinstance(node, ast.Attribute):
            parent = EvidenceCollector._call_name(node.value)
            return f"{parent}.{node.attr}" if parent else node.attr
        return ""

    def _parse_c_or_matlab(self, rel: str, text: str) -> None:
        define_re = re.compile(r"^\s*#define\s+([A-Za-z_][A-Za-z0-9_]*)\s+([^\s/]+)(.*)$")
        assign_re = re.compile(
            r"^\s*(?:const\s+)?(?:int|float|double|long|uint\d+_t)?\s*"
            r"([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(-?\d+(?:\.\d+)?)\s*;?(.*)$"
        )
        for lineno, line in enumerate(text.splitlines(), start=1):
            m = define_re.match(line) or assign_re.match(line)
            if not m:
                continue
            name, raw_val, comment = m.group(1), m.group(2), m.group(3)
            val = parse_scalar_yaml(raw_val)
            unit_match = UNIT_PATTERN.search(comment)
            unit = unit_match.group(2) if unit_match else ""
            if isinstance(val, (int, float)):
                self.add(
                    infer_category(f"{name} {comment}"),
                    name,
                    val,
                    rel,
                    f"line:{lineno}",
                    line.strip(),
                    "code",
                    unit=unit,
                )

    def _parse_tabular(self, rel: str, path: Path, delimiter: str) -> None:
        try:
            with path.open("r", encoding="utf-8-sig", errors="replace", newline="") as f:
                reader = csv.DictReader(f, delimiter=delimiter)
                if not reader.fieldnames:
                    self.record_parse_error(rel, path.suffix.lower(), "Empty table or missing header row")
                    return
                headers = [h.strip() for h in reader.fieldnames if h]
                rows = list(reader)
        except Exception as exc:
            self.record_parse_error(rel, path.suffix.lower(), f"CSVParseError: {exc}")
            return

        self.add(
            "datasets_and_splits",
            f"{path.stem}.row_count",
            len(rows),
            rel,
            "csv:rows",
            f"columns={headers}, rows={len(rows)}",
            "table",
        )
        self.add(
            "datasets_and_splits",
            f"{path.stem}.columns",
            ", ".join(headers),
            rel,
            "csv:header",
            ", ".join(headers),
            "table",
        )

        # Compute summary stats for numeric columns and distinct categories for condition columns
        for col in headers:
            values = [r.get(col, "").strip() for r in rows if r.get(col, "").strip() != ""]
            if not values:
                continue
            nums: list[float] = []
            for v in values:
                try:
                    num = float(v)
                    if math.isfinite(num):
                        nums.append(num)
                except ValueError:
                    break
            if len(nums) == len(values) and len(nums) >= 2:
                mean_v = statistics.mean(nums)
                std_v = statistics.stdev(nums) if len(nums) >= 2 else 0.0
                unit_m = re.search(r"\(([^)]+)\)", col)
                unit = unit_m.group(1) if unit_m else ""
                summary = (
                    f"n={len(nums)}, min={min(nums):.4g}, max={max(nums):.4g}, "
                    f"mean={mean_v:.4g}, std={std_v:.4g}"
                )
                self.add(
                    infer_category(col, "baselines_and_comparisons"),
                    f"{path.stem}.{col}",
                    summary,
                    rel,
                    f"csv:column:{col}",
                    summary,
                    "table",
                    unit=unit,
                )
            elif len(set(values)) <= 12:
                distinct = sorted(set(values))
                self.add(
                    infer_category(col, "datasets_and_splits"),
                    f"{path.stem}.{col}.levels",
                    ", ".join(distinct),
                    rel,
                    f"csv:column:{col}",
                    f"distinct={distinct}",
                    "table",
                )

    def _parse_log(self, rel: str, text: str) -> None:
        kv_re = re.compile(
            r"\b([A-Za-z_][A-Za-z0-9_]{1,32})\s*[:=]\s*"
            r"(-?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?(?:\s*(?:kV|V|Hz|kHz|mm|um|N|mN|%|°C|s|ms))?)"
        )
        interesting_re = re.compile(
            r"(cuda|gpu|cpu|seed|epoch|accuracy|f1|loss|rmse|mae|python|torch|version|"
            r"humidity|temperature|voltage|force|error|warning|command)",
            re.IGNORECASE,
        )
        for lineno, line in enumerate(text.splitlines(), start=1):
            s = line.strip()
            if not s:
                continue
            for m in kv_re.finditer(s):
                key, raw_val = m.group(1), m.group(2)
                self.add(
                    infer_category(f"{key} {s}"),
                    key,
                    parse_scalar_yaml(raw_val),
                    rel,
                    f"line:{lineno}",
                    s,
                    "log",
                )
            if interesting_re.search(s) and len(s) < 220:
                if "command" in s.lower() or s.startswith("$ ") or s.startswith("python "):
                    self.add(
                        "reproducibility_and_limitations",
                        "command",
                        s,
                        rel,
                        f"line:{lineno}",
                        s,
                        "log",
                    )

    def _parse_text_doc(self, rel: str, text: str) -> None:
        kv_re = re.compile(
            r"(?<![A-Za-z0-9_])([A-Za-z][A-Za-z0-9_]{0,32})\s*[:=]\s*"
            r"([±~]?\s*-?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?(?:\s*(?:MV/m|kV/mm|kV|mV|V|kHz|MHz|Hz|mm|um|µm|μm|nm|cm|N|mN|kN|%|°C|℃|s|ms))?)"
        )
        prose_signal_re = re.compile(
            r"(步骤|制备|流程|台架|仪器|传感器|对照|基线|对标|校准|失效|局限|复现|命令|"
            r"漏电|滞后|高湿|模型|网格|构型|边界|"
            r"\b(?:step|fabricat\w*|rig|apparatus|sensor|baseline|limitation|failure|reproduc\w*|command)\b|et al)",
            re.IGNORECASE,
        )
        cmd_signal_re = re.compile(
            r"(?:^|\b(?:run|reproduce|command)\s*[:：]\s*)(?:python3?|bash|sh|make|pytest|git\s+clone|conda|pip\s+install|uv\s+run)\s+.+",
            re.IGNORECASE,
        )
        for lineno, line in enumerate(text.splitlines(), start=1):
            s = line.strip()
            if not s or s.startswith("$$"):
                continue
            if MARKER_PATTERN.search(s):
                self.markers.append({"file": rel, "line": str(lineno), "text": s[:200]})
            if cmd_signal_re.search(s) and len(s) <= 260:
                self.add(
                    "reproducibility_and_limitations",
                    "command",
                    s,
                    rel,
                    f"line:{lineno}",
                    s,
                    "draft",
                    confidence="inferred_from_draft",
                )

            cleaned = clean_latex_math_for_extraction(s)
            matched_kv = False

            for m in kv_re.finditer(cleaned):
                key, raw_val = m.group(1), m.group(2).lstrip("±~ ").strip()
                # Require either length >= 2 or an inline math / unit signal for 1-char variable names
                if len(key) == 1 and "$" not in s and not UNIT_PATTERN.search(raw_val):
                    continue
                matched_kv = True
                self.add(
                    infer_category(f"{key} {cleaned}"),
                    key,
                    parse_scalar_yaml(raw_val),
                    rel,
                    f"line:{lineno}",
                    s,
                    "draft",
                    confidence="inferred_from_draft",
                )

            for dm in DIM_CHAIN_PATTERN.finditer(cleaned):
                matched_kv = True
                dims, unit = dm.group(1), dm.group(2)
                self.add(
                    infer_category(cleaned, "datasets_and_splits"),
                    f"geometry_{unit}",
                    f"{dims} {unit}",
                    rel,
                    f"line:{lineno}",
                    s,
                    "draft",
                    unit=unit,
                    confidence="inferred_from_draft",
                )

            for um in UNIT_PATTERN.finditer(cleaned):
                matched_kv = True
                val_str, unit = um.group(1), um.group(2)
                self.add(
                    infer_category(cleaned),
                    f"claim_{unit}",
                    f"{val_str} {unit}",
                    rel,
                    f"line:{lineno}",
                    s,
                    "draft",
                    unit=unit,
                    confidence="inferred_from_draft",
                )

            if not matched_kv and prose_signal_re.search(s) and len(s) <= 260:
                self.add(
                    infer_category(s, "method_steps"),
                    "prose_note",
                    s,
                    rel,
                    f"line:{lineno}",
                    s,
                    "draft",
                    confidence="inferred_from_draft",
                )


def detect_conflicts(items: list[EvidenceItem]) -> list[ConflictItem]:
    skip_leafs = {"levels", "columns", "row_count", "prose_note"}
    by_key: dict[str, list[EvidenceItem]] = defaultdict(list)
    for item in items:
        leaf = item.key.split(".")[-1]
        if (
            leaf in skip_leafs
            or leaf.startswith(("claim_", "geometry_"))
            or (isinstance(item.value, str) and len(item.value) > 40)
        ):
            continue
        ckey = normalize_key(leaf)
        if not ckey or len(ckey) < 2:
            continue
        by_key[ckey].append(item)

    conflicts: list[ConflictItem] = []
    idx = 0
    for ckey, group in sorted(by_key.items()):
        distinct_vals: set[str] = set()
        for item in group:
            if isinstance(item.value, (int, float)) and not isinstance(item.value, bool):
                cval, cunit = canonicalize_value_unit(float(item.value), item.unit)
                val_repr = f"{cval:.6g} {cunit}".strip().lower()
            else:
                val_repr = f"{item.value} {item.unit}".strip().lower()
            distinct_vals.add(val_repr)
        if len(distinct_vals) > 1:
            idx += 1
            occs = [
                {
                    "value": g.value,
                    "unit": g.unit,
                    "source_file": g.source_file,
                    "locator": g.locator,
                    "source_kind": g.source_kind,
                    "raw_snippet": g.raw_snippet,
                }
                for g in group
            ]
            summary = "; ".join(
                f"{o['value']}{' ' + o['unit'] if o['unit'] else ''} ({o['source_file']}:{o['locator']})"
                for o in occs
            )
            conflicts.append(
                ConflictItem(
                    id=f"CONFLICT-{idx:03d}",
                    canonical_key=ckey,
                    occurrences=occs,
                    question=f"参数 `{ckey}` 在不同材料中数值不一致：{summary}。请确认以哪份文件/实验批次为准？",
                )
            )
    return conflicts


def detect_gaps(
    items: list[EvidenceItem],
    markers: list[dict[str, str]],
    parse_errors: list[dict[str, str]] | None = None,
) -> list[GapItem]:
    cats = defaultdict(list)
    all_keys = set()
    all_text = []
    for item in items:
        cats[item.category].append(item)
        all_keys.add(normalize_key(item.key.split(".")[-1]))
        all_text.append(f"{item.key} {item.raw_snippet}".lower())
    joined = " ".join(all_text)

    gaps: list[GapItem] = []
    counter = 0

    def add_gap(category: str, title: str, severity: str, reason: str, question: str) -> None:
        nonlocal counter
        counter += 1
        gaps.append(
            GapItem(
                id=f"GAP-{counter:03d}",
                category=category,
                title=title,
                severity=severity,
                reason=reason,
                question=question,
            )
        )

    if not cats["method_steps"]:
        add_gap(
            "method_steps",
            "缺少可执行的方法步骤序列",
            "high",
            "未从材料中抽取到清晰的步骤输入/操作/输出/判据说明。",
            "请补充方法或实验操作分步流程，每步需包含输入条件、具体操作、输出与判定标准。",
        )

    has_seed_or_repeat = (
        "seed" in all_keys
        or bool(re.search(r"\b(seed|repeat|repeats|trials?|replicates?)\b|重复", joined))
    )
    if not has_seed_or_repeat:
        add_gap(
            "experimental_setup",
            "缺少随机种子或独立重复实验次数",
            "high",
            "未在代码、配置或记录中检测到随机种子（seed）或重复试验次数（n）。",
            "请确认实验的随机种子（计算类）或独立重复测试次数 n（物理/工程类）及统计方式。",
        )

    has_hw_env = bool(
        re.search(
            r"\b(gpu|cpu|os|ubuntu|windows|linux|python|rig|sensor|apparatus|instrument)\b|传感器|试验台|电源|仪器",
            joined,
        )
    )
    if not has_hw_env:
        add_gap(
            "experimental_setup",
            "缺少软硬件平台/测试台架与环境条件说明",
            "medium",
            "未检测到完整的运行硬件、软件版本或实验室环境（如温湿度、测试仪型号）。",
            "请补充实验所用硬件/测试仪器型号、软件/固件版本以及关键环境条件（如温度、相对湿度）。",
        )

    if not cats["datasets_and_splits"]:
        add_gap(
            "datasets_and_splits",
            "缺少数据集版本/划分或测试试样规格",
            "high",
            "未在输入材料中识别到数据集规模/划分比例或试验试样尺寸与材质参数。",
            "请补充数据集名称、版本、规模、划分方式，或物理试验所用试样材质、尺寸与表面状态。",
        )

    if not cats["baselines_and_comparisons"]:
        add_gap(
            "baselines_and_comparisons",
            "缺少对照基线与同预算/同工况说明",
            "high",
            "未检测到明确的基线/对照组对象、版本或统一评测预算/工况条件。",
            "请明确对照组/基线方法的具体版本与参数设置，并确认是否在相同预算或环境工况下对比。",
        )

    has_repro_cmd = (
        "command" in all_keys
        or bool(re.search(r"\b(git|github\.com|gitlab\.com|python3?|bash|make|docker|conda|pip|uv)\b", joined))
    )
    if not has_repro_cmd:
        add_gap(
            "reproducibility_and_limitations",
            "缺少复现命令或开源/装置获取入口",
            "medium",
            "未在材料中提取到可复现的命令行或装置装配清单。",
            "请补充可复现运行命令、代码/数据获取方式或关键装配步骤清单。",
        )

    has_failure_boundary = bool(
        re.search(
            r"\b(limitations?|failures?|fails?|overfit\w*|degrad\w*|breakdown)\b|失效|局限|打滑|击穿",
            joined,
        )
    )
    if not has_failure_boundary:
        add_gap(
            "reproducibility_and_limitations",
            "缺少具体失效场景与适用边界",
            "medium",
            "未检测到指向具体失效条件或边界场景的限制说明。",
            "请指出方法或实验在哪些具体条件（如高湿、高粗糙度、特定分布偏移或超限负载）下会失效或精度下降。",
        )

    for pe in (parse_errors or [])[:10]:
        add_gap(
            "parse_error",
            f"输入文件解析失败 ({pe['file']})",
            "medium",
            f"文件 `{pe['file']}` 解析异常：{pe['error']}。",
            f"请直接核查原始文件 `{pe['file']}` 的语法或内容，并在正文中注明未能自动解析的字段。",
        )

    for m in markers[:10]:
        add_gap(
            "draft_marker",
            f"草稿中存在未决标记 ({m['file']}:{m['line']})",
            "high",
            f"原文包含待确认标记：{m['text']}",
            f"请确认并补全 `{m['file']}` 第 {m['line']} 行的待定内容：{m['text']}",
        )

    return gaps


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Extract verifiable experimental evidence, provenance, conflicts, and gaps."
    )
    parser.add_argument(
        "--input-dir",
        action="append",
        required=True,
        help="Input directory containing configs, code, logs, tables, or drafts (repeatable).",
    )
    parser.add_argument(
        "--out",
        default="evidence_inventory.json",
        help="Output JSON path (default: evidence_inventory.json).",
    )
    args = parser.parse_args()

    first_dir = Path(args.input_dir[0]).resolve()
    collector = EvidenceCollector(base_dir=first_dir)
    for d in args.input_dir:
        collector.scan_directory(Path(d).resolve())

    conflicts = detect_conflicts(collector.items)
    gaps = detect_gaps(collector.items, collector.markers, collector.parse_errors)

    coverage = {cat: 0 for cat in CATEGORY_KEYWORDS}
    for item in collector.items:
        if item.category in coverage:
            coverage[item.category] += 1

    payload = {
        "schema_version": "method-exp-evidence/v1",
        "case_meta": collector.case_meta,
        "scanned_files": collector.file_summaries,
        "parse_errors": collector.parse_errors,
        "category_counts": coverage,
        "evidence_items": [asdict(i) for i in collector.items],
        "conflicts": [asdict(c) for c in conflicts],
        "gaps": [asdict(g) for g in gaps],
    }

    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

    print(
        json.dumps(
            {
                "status": "ok",
                "output": out_path.as_posix(),
                "files_scanned": len(collector.file_summaries),
                "parse_error_count": len(collector.parse_errors),
                "evidence_count": len(collector.items),
                "conflict_count": len(conflicts),
                "gap_count": len(gaps),
                "category_counts": coverage,
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
