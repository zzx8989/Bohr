---
name: latex-writing-and-compilation
description: >-
  Scientific LaTeX authoring, multi-file AST & log root-cause diagnosis,
  deterministic multi-pass compilation, and reproducible build verification.
  Detects table column mismatches, unescaped math characters, package load-order
  conflicts (hyperref/cleveref), dangling \ref/\cite keys, and BibTeX errors
  even without a local TeX compiler; when pdflatex/xelatex/lualatex is
  available, runs Pass1->bib->Pass2->Pass3 convergence, verifies PDF pages,
  renders PNG previews, and builds Harbor result.json.
---

# LaTeX 写作与可重复编译 Skill（`latex-writing-and-compilation`）

本 Skill 用于解决科研 LaTeX 写作与编译工程中的高频故障，确保源码**编译得通、改得对、交得可用、复现得了**；同时兼顾**“无编译器环境也能做全工程跨文件 AST + `.log`/`.blg` 深度根因诊断，有编译器环境则执行确定性多轮编译收敛与 PDF/PNG 渲染校验”**的双模可靠运行。

## 1. 适用范围与触发条件

当遇到以下任意任务时启用本 Skill：
- 在 Harbor 评测环境中运行 `写作13｜LaTeX 写作与编译`（读取 `/input/case.json`、`task.md` 及 `.tex`/`.bib`/`.cls`/`.log` 工程，输出至 `/app/output/`）；
- 诊断并修复无法编译的 LaTeX 工程（定位全量根因而非仅停在第一条报错，消除 `Extra alignment tab`、`Missing $`、宏包加载顺序冲突与 `??`/`[?]` 未定义引用）；
- 将散落草稿/公式/宽表迁入指定期刊或学位论文模板（`booktabs` 三线表、`tabularx` 列宽对齐、多行 `align` 公式编号及跨文件 `\input`/`\include` 组织），并输出可重复构建清单。

## 2. 输入与输出规范

### 输入
- **Harbor 环境**：`/input/case.json`、`task.md` 及 `/input/` 下的 LaTeX 工程文件（`.tex`、`.bib`、`.cls`、`.sty`、图片及可选 `.log`/`.blg`）。
- **本地模式**：用户指定的 `.tex` 工程目录或报错日志。

### 输出（Harbor 环境写入 `/app/output/`；本地模式写入指定输出目录）
1. **可继续编辑的干净源码**：修复或编写后的 `.tex` / `.bib` 工程（**绝不用 PDF/截图充当源码**）。
2. **`reproducibility_manifest.json` & `build_report.md`**：记录 TeX 引擎与工具版本、精确编译命令序列、编译轮次收敛状态、PDF 页数验证及全量静态/日志诊断摘要。
3. **真实编译 PDF 与 PNG 预览**（当环境存在 TeX 编译器且静态零错误时生成）。
4. **`result.json`**（Harbor 契约必需）：保留 `/input/case.json` 全部 `output_contract` 字段和 `case_id`，写入诚实状态与可复核修改记录。

## 3. 依赖与路径约定

- **Python 环境**：Python 3.9+（**核心探测、多文件静态 AST、`.log`/`.blg` 根因解析、多轮编译编排与组装脚本仅使用 Python 标准库**）。
- **外部 TeX 工具（按环境自适应）**：`pdflatex`、`xelatex`、`lualatex`、`bibtex`、`biber`、`pdftoppm`/`fitz`。无编译器时自动降级为静态深度校验并诚实标记 `static_verified_compiler_unavailable`，绝不伪造编译成功。
- **路径规则**：设 `<SKILL_DIR>` 为当前读取到本 `SKILL.md` 所在的真实目录（可能位于 `/skills/weekly-skill`、`/app/submission` 或 `.dsh/skills/latex-writing-and-compilation`），**无需先通读 `.py` 源码或整本参考错误目录**——直接按以下 4 步命令行执行即可节约请求轮数。

## 4. 标准执行流程（4-Step Fast Closed-Loop Workflow）

### 步骤 1：探测 TeX 发行版与字体/渲染能力
读取 `/input/case.json` 与 `task.md` 后直接运行：
```bash
python -B "<SKILL_DIR>/scripts/probe_tex_env.py" --out /app/work/tex_env.json
```

### 步骤 2：全工程跨文件 AST 与编译日志根因诊断
运行 `<SKILL_DIR>/scripts/diagnose_latex_project.py`（若已有失败 `.log`/`.blg` 一并传入 `--log-file`；若需核对数值保真可传入 `--source-draft`）：
```bash
python -B "<SKILL_DIR>/scripts/diagnose_latex_project.py" \
  --project-dir /input \
  --out-json /app/work/diagnosis_report.json \
  --out-md /app/work/diagnosis_report.md
```
检查 `diagnosis_report.md` 中的**非衍生根因错误（`root_cause_error_count`）**：
- 环境/花括号/数学模式错配、表格列数与 `&` 数量失配、宏包顺序冲突（如 `hyperref`/`cleveref`）、中文引擎不匹配；
- 悬空 `\ref`/`\label`、缺失 `.bib` 条目或 `.bib` 语法错误、缺失 `\includegraphics` 资源、宽表滥用 `\resizebox`。

### 步骤 3：编辑修复源码并执行多轮确定性编译收敛
将修复后的可编辑工程写入 `/app/output/latex_project/`，然后运行 `<SKILL_DIR>/scripts/compile_and_verify.py`：
```bash
python -B "<SKILL_DIR>/scripts/compile_and_verify.py" \
  --project-dir /app/output/latex_project \
  --work-dir /app/work/build \
  --engine auto \
  --out-pdf /app/output/compiled.pdf \
  --preview-dir /app/output/previews \
  --out-manifest /app/output/reproducibility_manifest.json \
  --out-report /app/output/build_report.md
```
若存在编译报错或 `Rerun` 未收敛，依据日志根因继续修正并重跑直至零错误、零未定义引用。

### 步骤 4：组装 Harbor `result.json`
```bash
python -B "<SKILL_DIR>/scripts/build_result_json.py" \
  --case-json /input/case.json \
  --manifest /app/output/reproducibility_manifest.json \
  --main-tex /app/output/latex_project/main.tex \
  --report-md /app/output/build_report.md \
  --out /app/output/result.json
```

## 5. 异常处理与边界策略

| 异常情形 | 处理方式 |
|---|---|
| **本地/沙盒无 TeX 编译器** | `compile_and_verify.py` 诚实设为 `compilation_mode="static_verified_compiler_unavailable"`、`status="partial"`，输出精确容器复现命令，绝不伪造 PDF。 |
| **缺宏包 `.sty`/模板 `.cls`/字体** | 从日志提取精确缺失文件或字体名称写入 `diagnosis_report.md` 与 `result.json` 边界，提示环境需补装项。 |
| **报错级联（一错引发 20 条衍生报错）** | `diagnose_latex_project.py` 按 `root_cause_error_count` 去级联排序，优先修最上游根因。 |

## 6. 最小调用示例（Example Only）

详见 `<SKILL_DIR>/examples/minimal_latex_project_example/README.md`。
