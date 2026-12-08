---
name: intro-and-related-work-writer
description: >-
  Write, organize, and verify academic Introduction and Related Work sections
  from research drafts, experiment metrics, and bibliography corpora. Separates
  own-work facts (OWN-xxx) from literature evidence (LIT-xxx), enforces
  taxonomy-based comparative grouping instead of paper-by-paper laundry lists,
  derives research gaps from cited limitations, verifies 1:1 contribution-to-result
  grounding and zero-hallucination citations, and builds Harbor result.json.
---

# 引言与相关工作写作与对齐审计 Skill（`intro-and-related-work-writer`）

本 Skill 用于依据科研项目的实际材料与文献库，撰写或重构**立得住、分得清、说得实、对得上**的论文《引言与相关工作》章节（支持 Markdown 与 LaTeX `.tex`），用脚本强制隔离“本文实测事实（`OWN-xxx`）”与“外部文献（`LIT-xxx`）”，拦截空话套话、逐篇流水账、无据空白与夸大贡献。

## 1. 适用范围与触发条件

当遇到以下任意任务时启用本 Skill：
- 在 Harbor 评测环境中运行 `写作08｜引言与相关工作写作`（读取 `/input/case.json`、`task.md` 及相关材料，输出至 `/app/output/`）；
- 用户请求“写引言”“按路线整理相关工作”“凝练研究空白与贡献”或“核对引言/贡献与实验及文献库是否对得上”。

## 2. 输入与输出规范

### 输入
- **Harbor 环境**：`/input/case.json`、`task.md` 及 `/input/` 下的本文材料（方法/实验草稿、YAML/JSON/CSV 结果）与文献库（`.bib`/`.ris`/`.pdf`/文献笔记 `.md`/`.json`）。
- **本地模式**：用户指定的工程材料与文献库路径。

### 输出（Harbor 环境写入 `/app/output/`；本地模式写入指定输出目录）
1. **`intro_and_related_work.md`（或 `.tex`）**：包含研究背景、按技术路线分组的横向比较相关工作（含比较矩阵表）、由文献局限推导的研究空白、与本文实测事实 1:1 对应的贡献条目，以及同步的参考文献列表。
2. **`argument_blueprint.json`**：路线分组—空白推导—贡献对齐的结构化论证蓝图。
3. **`material_catalog.json` & `intro_audit.json`/`md`**：区分 `OWN-xxx` 与 `LIT-xxx` 的事实目录，及四维自动化审计报告。
4. **`result.json`**（Harbor 契约必需）：保留 `/input/case.json` 全部 `output_contract` 字段和 `case_id`，写入诚实状态与全套映射。

## 3. 依赖与路径约定

- **Python 环境**：Python 3.9+（核心编目、四维审计与组装脚本**仅依赖 Python 标准库**；读取参考 `.pdf` 时优先调用预装 `fitz` 或 `pypdf`）。
- **路径规则**：设 `<SKILL_DIR>` 为当前读取到本 `SKILL.md` 所在的真实目录（可能位于 `/skills/weekly-skill`、`/app/submission` 或 `.dsh/skills/intro-and-related-work-writer`），**严禁通读 `.py` 源码实现或大量示例再开工**——直接按以下 4 步命令行与内联格式执行即可，确保控制在 64 轮请求与 900 秒预算内完成并早存 `/app/output/` 产物。

## 4. 标准执行流程（4-Step Fast Closed-Loop Workflow）

### 步骤 1：严格编目本文事实（`OWN-xxx`）与文献库（`LIT-xxx`）
读取 `/input/case.json` 与 `task.md` 后直接运行（脚本已自动跳过 `task.md` 等平台元文件）：
```bash
python -B "<SKILL_DIR>/scripts/catalog_research_materials.py" \
  --input-dir /input \
  --out /app/work/material_catalog.json
```
核查 `material_catalog.json` 中的 `own_work_facts`（区分 `verified_fact` 与 `planned_or_pending`）、`literature_corpus` 与 `material_gaps`（文献库为空、PDF 不可读等）。

### 步骤 2：构建论证蓝图 `argument_blueprint.json` 并起草成稿
1. 按以下精简格式写入 `/app/work/argument_blueprint.json`：
```json
{
  "taxonomy_groups": [
    {"group_id": "ROUTE-1", "group_name": "Route A", "comparison_dimensions": ["dim1", "dim2"], "lit_ids": ["LIT-001", "LIT-002"], "shared_limitations": "Specific shared bottleneck."}
  ],
  "research_gaps": [
    {"gap_id": "GAP-01", "statement": "Gap derived from route limitations.", "derived_from_lit_ids": ["LIT-001", "LIT-002"], "is_author_judgment": false, "addressed_by_own_ids": ["OWN-001"]}
  ],
  "contributions": [
    {"contrib_id": "C1", "claim": "Grounded contribution.", "grounded_own_ids": ["OWN-001"], "figure_or_table_refs": ["Table 1"]}
  ]
}
```
   - **分得清**：按技术路线/评测维度将 `LIT-xxx` 分组，并在相关工作后附一张 **Markdown 横向对比矩阵表**，禁止连续 3 句以上单篇流水账；
   - **说得实**：每条研究空白显式链接到 `derived_from_lit_ids`；若无充分文献支撑，标 `is_author_judgment: true` 并在正文标注 `[作者判断]` 或 `[待补充文献证据]`；
   - **对得上**：每条贡献仅绑定 `verified_fact` 状态的 `OWN-xxx`，绝不把 `planned_or_pending` 写进已完成贡献；所有引用 `[n]`/`[LIT-xxx]` 必须全部来自 `literature_corpus`。
2. 撰写 `/app/output/intro_and_related_work.md`（若题目要求 `.tex` 则同步输出 `.tex`），包含背景、分组相关工作与对比表、可追溯研究空白、1:1 实证贡献及参考文献列表。

### 步骤 3：四维反幻觉与反流水账审计
运行 `<SKILL_DIR>/scripts/verify_intro_and_related_work.py`：
```bash
python -B "<SKILL_DIR>/scripts/verify_intro_and_related_work.py" \
  --catalog /app/work/material_catalog.json \
  --draft /app/output/intro_and_related_work.md \
  --blueprint /app/work/argument_blueprint.json \
  --out-json /app/work/intro_audit.json \
  --out-md /app/output/intro_audit.md
```
若存在套话开头、3 句以上连续单篇流水账、空白无依托、贡献引用 `planned_or_pending` / 未证实图表或幻觉引用，立即依据 `intro_audit.md` 修改重跑，直至 `error_count == 0`。

### 步骤 4：组装 Harbor `result.json`
```bash
python -B "<SKILL_DIR>/scripts/build_result_json.py" \
  --case-json /input/case.json \
  --catalog /app/work/material_catalog.json \
  --blueprint /app/work/argument_blueprint.json \
  --audit /app/work/intro_audit.json \
  --draft /app/output/intro_and_related_work.md \
  --audit-md /app/output/intro_audit.md \
  --out /app/output/result.json
```

## 5. 异常处理与边界策略

| 异常情形 | 处理方式 |
|---|---|
| **文献库为空或 PDF 无法解析** | `catalog_research_materials.py` 写入 `material_gaps`（`severity="high"`），`result.json` 诚实置 `status="partial"`，未证实引用处标 `[待补充文献证据]`。 |
| **本文实验结果尚处于 `planned_or_pending`** | 严禁写入已完成贡献；仅在研究设想中说明，防止虚假贡献。 |
| **目标期刊引用格式未知** | 默认采用顺序编码 `[n]` + 完整参考文献信息，并在边界记录中提示作者按目标刊物切换。 |

## 6. 最小调用示例（Example Only）

详见 `<SKILL_DIR>/examples/minimal_intro_example/README.md`。
