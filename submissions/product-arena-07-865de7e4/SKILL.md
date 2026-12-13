---
name: latex-writing-and-compilation
description: >-
  Scientific LaTeX authoring, template migration, multi-file AST & log
  root-cause diagnosis, provably safe deterministic auto-fixing, multi-pass
  compilation convergence, numeric/diff fidelity verification, and Harbor
  result.json assembly. Detects custom \newcolumntype and tabular column
  mismatches, missing packages, package load-order conflicts (hyperref/cleveref),
  float \label-before-\caption traps, unescaped text specials, dangling
  \ref/\cite keys, and BibTeX/Biber errors; auto-fixes safe mechanical defects
  with unified diff/changelog, compiles with stale-aux cleanup and auto-engine
  selection, extracts loaded package versions & PDF unresolved ??/[?] checks,
  and finishes in a fast 3-step closed loop.
---

# LaTeX 写作与可重复编译 Skill（`latex-writing-and-compilation`）

本 Skill 用于解决科研 LaTeX 工程修复、稿件模板迁移、公式/宽表排版与可重复多轮编译中的核心痛点，紧扣**编译得通、改得对、交得可用、复现得了**：同时支持 **已有 `.tex` 工程修复（`repair_existing_tex`）** 与 **从底稿/数据向目标 `.cls` 模板写作迁移（`author_or_migrate_to_tex`）** 双模式，并在有/无本地 TeX 编译器环境下均诚实、可复核地闭环交付。

## 1. 适用范围、Task-First 优先级与触发条件

- **应触发**：运行 `写作13｜LaTeX 写作与编译`（读取 `/input/case.json`、`task.md` 及工程/底稿材料，交付至 `/app/output/`）；或需要诊断修复无法编译的 `.tex`/`.bib` 工程、将论文草稿/宽表/公式迁入指定期刊或学位论文模板并核验可重复构建。
- **Task-First 优先级**：若 `/input/case.json` 或 `/input/task.md` 明确指定了目标输出路径（如特定主文件名、子目录结构）、指定引擎（`pdflatex`/`xelatex`/`lualatex`）、模板必填项或 `output_contract` 字段，一律优先完整满足题面要求。

## 2. 依赖与防空转执行纪律（极其重要）

- **Python 环境**：Python 3.9+（**全部 5 个核心脚本仅使用 Python 标准库**，零第三方强依赖；PDF 页数与 `??`/`[?]` 检测优先自适应调用预装 `fitz`/`pypdf`/`pdfinfo`）。
- **外部 TeX 工具（自动探测与降级）**：`pdflatex`、`xelatex`、`lualatex`、`bibtex`、`biber`、`kpsewhich`、`fc-list`、`pdftoppm`。无编译器时自动降级为全量静态 AST + 日志校验并诚实标记 `compilation_mode="static_verified_compiler_unavailable"`、`status="partial"`，绝不伪造 PDF。
- **防空转铁律**：
  1. 设 `<SKILL_DIR>` 为当前读取到本 `SKILL.md` 所在的真实目录（可能位于 `/skills/weekly-skill`、`/app/submission` 或 `.dsh/skills/latex-writing-and-compilation`）。
  2. **严禁通读 `<SKILL_DIR>/scripts/*.py`、`references/` 或 `examples/` 源码**——本文件已内联全部 CLI 命令与修复策略，直接执行步骤 1–3 可节省 60%+ 轮次与 Token。
  3. **严禁联网下载或安装 TeX 发行版（如 `tectonic`、`MiKTeX`、`TeX Live`）或全盘搜索系统目录**：步骤 1 已探测当前环境；若 `compiler_available == false`，直接按静态全量核验 + 输出容器复现命令收尾，绝不浪费轮次尝试安装外部编译器。
  4. **严禁手写二次后处理脚本（如 `enrich_result.py`）覆盖 `result.json`**：如需记录手工语义修复理由与人工确认项，只需写一个极简 `/app/work/semantic_decisions.json` 传给步骤 3 的 `--decisions-json`。
  5. **通过即停机**：当步骤 3 返回 `exit_code == 0`（`strict_pass: true`）且 `/app/output/result.json` 已落盘后，**立即停止并输出简明中文/英文交付总结**，严禁再运行额外校验命令或反复重读已生成产物。

## 3. 标准执行流程（Fast 3-Step Closed-Loop Workflow）

> **预算保护策略（64 请求 / 900 秒限制）**：无需先手动逐行排查 `.tex`/`.bib` 机械语法错误，也无需单独运行 `probe_tex_env.py` 与 `build_result_json.py`——步骤 1 自动探测环境与项目模式，步骤 2 确定性自动秒修全部安全机械故障，步骤 3 一键完成隔离多轮编译、包版本抓取、PDF `??`/`[?]` 扫描、Diff/数值保真核验与 Harbor `result.json` 组装。

### 步骤 1：一体化环境探测 + 跨文件 AST / 日志根因诊断（或底稿编目）
读取 `/input/case.json` 与 `/input/task.md`（若 `case.json` 指定了子目录、特定主 `.tex` 或引擎，优先传给 `--project-dir` / `--main-tex` / `--engine`），然后直接运行：
```bash
python -B "<SKILL_DIR>/scripts/diagnose_latex_project.py" \
  --project-dir /input \
  --out-json /app/work/diagnosis_report.json \
  --out-md /app/work/diagnosis_report.md \
  --out-env /app/work/tex_env.json
```
（若 `/input/` 下存在现成失败 `.log`/`.blg` 或 `.log.txt`，追加 `--log-file /input/<name>`；若存在需要核对数值保真的原始草稿，追加 `--source-draft /input/<draft>`。）

查看 stdout 及 `/app/work/diagnosis_report.md`，按返回的 `project_mode` 执行对应分支：

### 步骤 2：安全自动修复 + 精准语义修订（双分支）

- **分支 A（`project_mode == "repair_existing_tex"`：修复已有 `.tex` 工程）**：
  1. 先执行确定性安全自动修复（拷贝干净工程至 `/app/output/latex_project/`，自动修复 `hyperref`/`cleveref` 等宏包加载顺序、缺失标准宏包、缺失 CJK 支持包、浮动体 `\label` 错置于 `\caption` 之前、正文/表格裸 `_`/`&`/`#` 转义以及 `.bib` 缺失逗号，并生成 `autofix_changelog.json` 与 `remaining_issues.md`）：
     ```bash
     python -B "<SKILL_DIR>/scripts/autofix_latex_project.py" \
       --project-dir /input \
       --out-dir /app/output/latex_project \
       --out-changelog /app/work/autofix_changelog.json \
       --out-diff /app/work/autofix.diff \
       --out-remaining-md /app/work/remaining_issues.md
     ```
  2. 阅读 stdout 的 `remaining_error_codes`（必要时查看 `/app/work/remaining_issues.md`），**只针对需要语义判断的剩余条目**修改 `/app/output/latex_project/` 中的 `.tex`/`.bib`：
     - `TABLE_EXTRA_ALIGNMENT_TAB` / `TABLE_RESIZEBOX_ABUSE`：改用 `booktabs`（`\toprule`/`\midrule`/`\bottomrule`）+ `tabularx`（`X` 列自动折行，移除 `\resizebox{\textwidth}{!}`）并保留全部原始数值列（绝不擅自删除数据列）；
     - `UNDEFINED_REF_LABEL` / `UNDEFINED_CITE_KEY`：优先匹配工程内已有 `\label` 或 `.bib` 条目修正拼写；若材料中确无对应图表/文献，诚实改为明确占位注释或按题面约束处理，**严禁编造文献元数据或数据**；
     - 公式与模板必填项：多行公式统一用 `amsmath` 的 `align`/`equation`（禁用 `eqnarray`/`$$`），核对 `\title`/`\author`/`\maketitle`/`abstract` 与题面指定改动点。

- **分支 B（`project_mode == "author_or_migrate_to_tex"`：从底稿/数据迁入 LaTeX 模板）**：
  1. 依据 `diagnosis_report.md` 中的 `Source Material Inventory`，读取 `/input/` 的底稿、`.bib` 与模板 `.cls`/`.sty`；
  2. 将可编辑的完整 `.tex` 工程与配套 `.bib`/图片写入 `/app/output/latex_project/`（确保数值、符号、公式、引用 100% 忠于 `/input` 原始材料，宽表用 `booktabs`+`tabularx`，多行公式用 `align`，宏包顺序满足 `hyperref` 后置、`cleveref` 紧随其后）。

### 步骤 3：一键清理编译、收敛验证、Diff/保真核验与组装 Harbor `result.json`
（可选）若步骤 2 做了手工语义修复或存在需作者确认项（如移除无法查证的悬空 `\cite` 键），先写一份极简 `/app/work/semantic_decisions.json`：
```json
{
  "manual_changes": [
    {"category": "table", "file": "sections/experiments.tex", "change": "Upgraded tabular to 4-col tabularx + booktabs and removed resizebox", "rationale": "Preserved all data columns without distortion."}
  ],
  "manual_confirmations": [
    {"item": "ghost_ref_2025", "reason": "Absent from refs.bib; removed rather than fabricating metadata.", "recommended_action": "Supply verified BibTeX entry if citation is required."}
  ]
}
```
然后执行单条原子命令（自动清理隔离构建目录旧 `.aux`、配置 `TEXINPUTS`/`BIBINPUTS`、运行 `Pass 1 -> bibtex/biber -> Pass 2 -> Pass 3 (+Pass 4)` 且在 UTF-8/fontspec 错误时自动切换 `xelatex`、抓取 `.log` 宏包与模板版本、扫描 PDF 文本 `??`/`[?]`、生成统一 `changes.diff` 与数值保真报告，并内部调用 `build_result_json.py` 写入保留全部 `output_contract` 字段与 `case_id` 的 `/app/output/result.json`）：
```bash
python -B "<SKILL_DIR>/scripts/compile_and_verify.py" \
  --project-dir /app/output/latex_project \
  --orig-dir /input \
  --work-dir /app/work/build \
  --engine auto \
  --autofix-changelog /app/work/autofix_changelog.json \
  --decisions-json /app/work/semantic_decisions.json \
  --out-pdf /app/output/compiled.pdf \
  --preview-dir /app/output/previews \
  --out-diff /app/output/changes.diff \
  --out-manifest /app/output/reproducibility_manifest.json \
  --out-report /app/output/build_report.md \
  --finalize-result /app/output/result.json \
  --case-json /input/case.json \
  --strict
```
（若题面另指定了原始草稿文件用于数值保真，追加 `--source-draft /input/<draft>`；若指定特定主文件或引擎，追加 `--main-tex` / `--engine`。）

- 若 stdout 返回 `"strict_pass": true` 且退出码为 `0`：**立即停机**，禁止再编写后处理脚本或重读产物，直接向用户简明汇报编译模式、自动/手工修复摘要、数值保真率、可复现命令序列与产物路径。
- 若退出码为 `2`：仅依据 stdout 的 `blocking_errors` 修正 `/app/output/latex_project/`（或修正格式错误的 `semantic_decisions.json`）后重跑步骤 3，**最多重跑 2 轮**；若因缺失私有 `.cls`/字体、空输入、非 UTF-8 原件无法安全解码或编译超时等不可恢复边界仍为 `exit 2`，**立即停机**并交付已落盘的诚实 `partial`/`failed` `result.json` 与边界说明，严禁空转消耗 64 轮预算。

## 4. 产出清单（`/app/output/`）

1. **`latex_project/`**：结构清晰、可继续编辑的干净 `.tex` / `.bib` 源码工程（**绝不用 PDF/截图替代源码**）。
2. **`reproducibility_manifest.json` & `build_report.md`**：记录 TeX 发行版、加载的 `.cls`/`.sty` 版本快照、精确多轮编译命令、轮次收敛状态、PDF 页数与 `??`/`[?]` 扫描结果、以及数值保真审计。
3. **`changes.diff`**：`/input` 原工程与 `/app/output/latex_project` 的标准统一差异补丁，便于审阅人逐行复核。
4. **`compiled.pdf` & `previews/page-*.png`**（当环境具备 TeX 编译器与渲染工具时真实生成；无编译器时绝不伪造）。
5. **`result.json`**：Harbor 契约合规结构化结果（保留 `/input/case.json` 全部 `output_contract` 字段与 `case_id`、诚实 `status`、`change_records`、`fact_source_mapping`、`version_and_boundaries`、`uncertainty` 与 `artifacts`）。

## 5. 异常处理与边界策略

| 异常情形 | 处理方式 |
|---|---|
| **本地/沙盒无 TeX 编译器** | `compile_and_verify.py` 诚实设为 `compilation_mode="static_verified_compiler_unavailable"`、`status="partial"`，输出精确容器复现命令，绝不伪造 PDF。 |
| **缺宏包 `.sty`/模板 `.cls`/字体** | 自动记录精确缺失文件名或字体名（`LOG_FILE_NOT_FOUND` / `LOG_MISSING_FONT` / `MISSING_CLASS_FILE`）写入 `build_report.md` 与 `result.json` 边界，并在容器有可用替代字体/标准类时给出最小兼容建议。 |
| **旧 `.aux` 残留或报错级联** | 编译前自动清空隔离 `work_dir` 内全部旧辅助文件；`diagnose_latex_project.py` 对 5 行内衍生错误做去级联排序，始终直击最上游根因。 |
| **PDF 已生成但含 `??`/`[?]` 或无法解析** | 绝不虚报 `completed`：若 PDF 含字面 `??`/`[?]` 降级为 `compiled_with_unresolved_refs`（`partial`）；若 PDF 页数/文本无法被 `fitz`/`pypdf` 实读核验降级为 `compiled_unverified_pdf`（`partial`）；若缺失所需 `bibtex`/`biber` 降级为 `compiled_missing_bib_tool`（`partial`）。 |
| **编译超时 / 非 UTF-8 源码 / 脏 JSON** | 编译受总时长预算保护（默认 `240s`），单轮或总超时均捕获并落盘诚实 `failed` `result.json`（`compilation_timeout`）；非 UTF-8 `.tex`/`.bib` 跳过自动改写并报 `NON_UTF8_ENCODING` 阻止乱码交付；`--decisions-json` 格式错误报 `INVALID_DECISIONS_JSON` 阻止静默丢弃确认项。`result.json` 的 `boundary_classification` 明确分列 `missing_materials`、`indeterminate_items` 与 `runtime_failures`。 |

## 6. 最小调用示例（Example Only）

详见 `<SKILL_DIR>/examples/minimal_latex_project_example/README.md`（独立脚本 `probe_tex_env.py` 与 `build_result_json.py` 亦可分步单独调用）。
