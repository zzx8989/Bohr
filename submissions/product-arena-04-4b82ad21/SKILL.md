---
name: intro-and-related-work-writer
description: >-
  Write, organize, and verify academic Introduction and Related Work sections
  from research drafts, experiment metrics, and bibliography corpora (BibTeX,
  RIS, PDF, JATS XML, JSON, Markdown). Isolates verified own-work facts
  (OWN-xxx) from pending/planned items and literature evidence (LIT-xxx),
  compiles compact intro_pack.json into publication-ready Markdown/LaTeX with
  deterministic order-of-appearance citations, 2D taxonomy comparison matrix,
  typo-free verified References, 1:1 evidence traceability map, four-pillar
  anti-hallucination/anti-laundry-list audit, and Harbor result.json in a fast
  3-step closed loop.
---

# 引言与相关工作写作与对齐审计 Skill（`intro-and-related-work-writer`）

本 Skill 用于依据科研项目的实际材料与文献库，撰写或重构**立得住、分得清、说得实、对得上**的论文《引言与相关工作》章节（支持 Markdown 与 LaTeX `.tex`/`.bib` 双格式导出）：先用脚本严格隔离“本文实测事实（`OWN-xxx`）”与“待办计划项（`planned_or_pending`）”及“外部文献（`LIT-xxx`）”，再编写极简语义包 `intro_pack.json`，由确定性编译器一键生成顺序编号引用、二维路线对比矩阵表、零拼错核验参考文献表、1:1 证据溯源映射表、四维反幻觉审计报告与 Harbor `result.json`。

## 1. 适用范围、Task-First 优先级与触发条件

- **应触发**：运行 `写作08｜引言与相关工作写作`（读取 `/input/case.json`、`task.md` 及相关材料，交付至 `/app/output/`）；或用户请求“写引言”“按路线整理相关工作”“凝练研究空白与贡献”“核对引言与实验/文献库是否对得上”。
- **Task-First 优先级**：若 `/input/case.json` 或 `/input/task.md` 明确指定了写作语言（中文/英文）、目标格式（`.md` / `.tex` / 两者兼出）、引用风格（`numeric` / `author_year` / `latex_cite`）、自定义交付文件名或 `output_contract` 字段，一律优先完整满足题面要求。

## 2. 依赖与防空转执行纪律（极其重要）

- **Python 环境**：Python 3.9+（**全部核心编目、编译、四维审计与组装脚本仅使用 Python 标准库**；读取含文本层的参考 `.pdf` 时自适应调用预装 `fitz` 或 `pypdf`——脚本**不内置 OCR**，无文本层扫描件会诚实记录为 `scanned_pdf_without_text_layer` 缺口；原生兼容 `.bib`/`.ris`/`.ris.txt`/`.xml`/`.xml.txt`/`.json`/`.md`）。
- **防空转铁律**：
  1. 设 `<SKILL_DIR>` 为当前读取到本 `SKILL.md` 所在的真实目录（可能位于 `/skills/weekly-skill`、`/app/submission` 或 `.dsh/skills/intro-and-related-work-writer`）。
  2. **严禁通读 `<SKILL_DIR>/scripts/*.py`、`references/`、`templates/` 或 `examples/` 源码**——本文件已内联全部命令行、紧凑 `intro_pack.json` 结构与四维门禁规则，直接执行以下 3 步可显著减少手工排表与编号轮次。
  3. **通过即停机**：当步骤 3 返回 `exit_code == 0`（`strict_pass: true`、`contract_valid: true`、`error_count == 0` 且 `invalid_output_contract_fields` 为空；若仅非必填 `output_contract` 字段使用类型合法的默认值，不影响停机）且 `/app/output/result.json` 已落盘后，**立即停止并输出简明交付总结**，严禁手写二次修改脚本、严禁反复重读或微调已通过的 Markdown 稿件。

## 3. 标准执行流程（Fast 3-Step Compact Pack Workflow）

> **预算保护策略（64 请求 / 900 秒限制）**：无需手工同步 `[1]..[N]` 编号、手排 Markdown/LaTeX 对比矩阵表、手写 `argument_blueprint.json` 或手绘 `evidence_traceability_map.md`！只需编写一份紧凑的 `/app/work/intro_pack.json`（正文全部使用稳定 `[LIT-001]` 标签），由 `apply_intro_pack.py` 在 1 秒内确定性编译、校验并组装全部 `/app/output/` 产物。

### 步骤 1：严格隔离编目本文事实（`OWN-xxx`）与文献库（`LIT-xxx`）
读取 `/input/case.json` 与 `/input/task.md` 后直接运行（脚本自动跳过 `task.md` 等平台元文件，输出紧凑可读摘要 `material_catalog_summary.md`）：
```bash
python -B "<SKILL_DIR>/scripts/catalog_research_materials.py" \
  --input-dir /input \
  --out /app/work/material_catalog.json \
  --out-md /app/work/material_catalog_summary.md
```
阅读 `/app/work/material_catalog_summary.md`（切勿盲读冗长原 JSON）：明确区分 **Section 0（置顶高风险 `material_gaps`）**、**Section 1（可写进贡献的 `verified_fact` `OWN-xxx`）**、**Section 2（严禁写进已完成贡献的 `[PENDING]` 项）**、**Section 3（前 30 条可读 `LIT-xxx` 及其局限；若语料超过 30 篇可按 ID 查阅 `material_catalog.json`）**与 **Section 4（其余 `material_gaps`）**。

### 步骤 2：编写紧凑语义包 `/app/work/intro_pack.json`
参照下方内联结构编写 `/app/work/intro_pack.json`（所有引文统一用 `[LIT-001]` 或 `[LIT-001, LIT-002]`，切勿手写数字 `[1]`，脚本会自动按首次出现顺序重排并从 `material_catalog.json` 生成零拼错参考文献表）：
```json
{
  "language": "en",
  "output_format": "md",
  "citation_style": "numeric",
  "title": "Introduction and Related Work",
  "background_paragraphs": [
    "Open directly with the domain bottleneck, physical/computational constraints, and cited motivation [LIT-001, LIT-002] (NEVER start with clichés like 'in recent years ... attracted widespread attention')."
  ],
  "comparison_axes": ["Method & Mechanism", "Operating Regime", "Key Trade-off"],
  "taxonomy_groups": [
    {
      "group_id": "ROUTE-1",
      "group_name": "Technical Route A",
      "comparison_dimensions": ["Method & Mechanism", "Operating Regime", "Key Trade-off"],
      "lit_ids": ["LIT-001", "LIT-002"],
      "dimension_cells": {
        "Method & Mechanism": "Concise route summary",
        "Operating Regime": "Tested domain/conditions",
        "Key Trade-off": "Core performance trade-off"
      },
      "shared_limitations": "Concrete shared bottleneck grounded in LIT-001 and LIT-002.",
      "synthesis_paragraph": "Horizontal comparative synthesis of [LIT-001] and [LIT-002] using contrastive markers (whereas, however, compared with, in contrast); NEVER write 3+ consecutive single-paper summary sentences."
    }
  ],
  "comparison_takeaway": "Cross-route synthesis connecting the comparative matrix to the unresolved trade-offs [LIT-001, LIT-003].",
  "research_gaps": [
    {
      "gap_id": "GAP-01",
      "statement": "Concise research gap derived from cited route limitations.",
      "derived_from_lit_ids": ["LIT-001", "LIT-003"],
      "is_author_judgment": false,
      "addressed_by_own_ids": ["OWN-001", "OWN-002"],
      "derivation_prose": "Explicit derivation showing how limitations of [LIT-001] and [LIT-003] leave this gap open and how our verified approach bridges it."
    }
  ],
  "contributions": [
    {
      "contrib_id": "C1",
      "claim": "Verifiable contribution strictly grounded in OWN-001 and OWN-002 (exact verified metrics and Fig./Table refs only).",
      "grounded_own_ids": ["OWN-001", "OWN-002"],
      "figure_or_table_refs": ["Table 1", "Fig. 2"],
      "scope_boundary": "Tested substrate/dataset/condition boundary"
    }
  ],
  "planned_or_boundaries_note": "Honest disclosure of scope limits and any excluded planned_or_pending items (strictly separated from completed contributions).",
  "paper_organization": "Brief roadmap of remaining sections."
}
```
- **`output_format` 选项**：`"md"`（仅 Markdown）、`"tex"` 或 `"both"`（同时生成 `intro_and_related_work.tex` + `references.bib`）。
- **`citation_style` 选项**：`"numeric"`（顺序 `[1]`）、`"author_year"`（`(Author et al., Year)`）或 `"latex_cite"`（`\cite{cite_key}`）。
- **四维硬约束（违反会触发 `--strict` 阻断）**：
  1. **立得住**：开篇直击真实技术矛盾与引用/定量锚点，严禁“近年来受到广泛关注 / has attracted widespread attention in recent years”等空转套话。
  2. **分得清**：≥ 3 篇文献时至少划分 2 条技术路线，段内使用横向对比衔接词（`whereas` / `in contrast` / `however` / `相比之下` / `不同于`），严禁连续 3 句以上单篇流水账；所有可读 `LIT-xxx` 尽量完整覆盖。
  3. **说得实**：每条研究空白显式关联 `derived_from_lit_ids`；若确无文献支撑，设 `is_author_judgment: true` 并在正文标注 `[作者判断]`/`[Author Judgment]`；严禁无限定词的绝对化“尚无任何研究 / no prior work has ever”。
  4. **对得上**：每条贡献只绑定 `verified_fact` 状态的 `OWN-xxx`、`Fig./Table` 与精确实测数值，严禁将 `planned_or_pending` 或未证实图表/数值写入贡献，零幻觉引用。

### 步骤 3：一键编译、渲染、四维严格审计与组装 Harbor `result.json`
执行单条原子命令（自动生成成稿、二维对比矩阵表、核验参考文献表、`argument_blueprint.json`、`evidence_traceability_map.md`、`intro_audit.json`/`md` 并内部调用 `build_result_json.py` 写入保留全部 `output_contract` 字段与 `case_id` 的 `/app/output/result.json`）：
```bash
python -B "<SKILL_DIR>/scripts/apply_intro_pack.py" \
  --catalog /app/work/material_catalog.json \
  --pack /app/work/intro_pack.json \
  --finalize-dir /app/output \
  --case-json /input/case.json \
  --strict
```
（若 `task.md` 要求自定义稿件文件名，追加 `--out-draft /app/output/<custom_name>.md`；若 `/input/case.json` 的 `output_contract` 包含自定义字段，可写入合法 JSON 对象文件 `/app/work/overrides.json` 并追加 `--overrides-json /app/work/overrides.json` 精准映射——保留字段 `case_id`/`status` 等不可被覆盖，且路径缺失或 JSON 损坏会在编译前直接返回退出码 `2`。）

- 若 stdout 返回 `"strict_pass": true`、`contract_valid: true`、`error_count == 0`、`invalid_output_contract_fields` 为空且退出码为 `0`：**立即停机**，向用户简明汇报四维门禁结果、文献覆盖率、已核验/已排除的 `OWN-xxx` 统计与产出清单（若非必填字段存在 `unmapped_output_contract_fields`，已自动填充类型合法默认值，不阻断停机；如需定制内容可另配 `--overrides-json`）。
- 若退出码为 `2`、`strict_pass: false` 或 `contract_valid: false`（存在 `blocking_errors`、未映射必填字段或 `invalid_output_contract_fields`）：仅按 stdout 打印的错误信息修正 `/app/work/intro_pack.json`（或 `--overrides-json`）后重跑步骤 3；**最多重试 3 轮**，若仍因原始材料缺口或不可满足约束未全绿，则保留诚实的 `status="partial"` 产物并立即停机汇报，严禁陷入无限循环。

## 4. 产出清单（`/app/output/`）

1. **`intro_and_related_work.md`**（及请求时的 **`intro_and_related_work.tex`** + **`references.bib`**）：可直接并入论文的可编辑章节，含背景、分组横向比较相关工作、二维对比矩阵表、研究空白推导、1:1 实证贡献、适用边界与零拼错参考文献表。
2. **`argument_blueprint.json`**：路线分组—空白推导—贡献对齐—引文编号映射的结构化论证蓝图。
3. **`evidence_traceability_map.md`**：贡献↔`OWN-xxx`、空白↔`LIT-xxx`、编号↔来源文件与排除计划项的 1:1 核查总表。
4. **`material_catalog.json` & `intro_audit.json`/`md`**：隔离事实目录与四维自动化审计报告。
5. **`result.json`**：Harbor 契约合规结果（含 `case_id`、全部 `output_contract` 字段、诚实 `status`、`fact_source_mapping`、`version_and_boundaries`、`change_records` 与 `artifacts`）。

## 5. 异常处理与边界策略

| 异常情形 | 处理方式 |
|---|---|
| **文献库为空或 PDF 加密/扫描不可读** | `catalog_research_materials.py` 在 `material_gaps` 标注高/中风险缺口，`result.json` 诚实置 `status="partial"`，正文中未证实引用处标 `[待补充文献证据]`，严禁编造文献。 |
| **本文实验尚处于 `planned_or_pending`** | `apply_intro_pack.py` 与 `verify_intro_and_related_work.py` 双重硬拦截，严禁写入已完成贡献，仅在 `planned_or_boundaries_note` 中诚实披露。 |
| **用户已有手写稿件只需核验** | 可跳过步骤 2 直接运行独立脚本 `verify_intro_and_related_work.py --strict` 与 `build_result_json.py`。 |

## 6. 最小调用示例（Example Only）

详见 `<SKILL_DIR>/examples/minimal_intro_example/README.md`（包含紧凑包 `intro_pack_pass.json`、正例 `draft_pass.md` 与反例陷阱 `draft_trap.md`）。
