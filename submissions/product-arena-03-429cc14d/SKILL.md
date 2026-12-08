---
name: reference-and-citation-manager
description: >-
  Multi-source bibliography deduplication, cascade citation renumbering,
  multi-style formatting (GB/T 7714-2015, APA 7, IEEE), and claim-level
  citation alignment auditing. Ingests BibTeX, RIS, EndNote, CNKI, and JSON
  libraries, merges preprints/bilingual duplicates while guarding against
  same-author near-miss merges, synchronizes body/caption/table/appendix
  markers with bibliography order, flags bare claims and topic mismatches,
  and builds Harbor-compliant result.json.
---

# 参考文献与引用管理 Skill（`reference-and-citation-manager`）

本 Skill 用于将散落的多源文献库与学术草稿整理为**挂得对、编得顺、收得净、对得上**的规范化稿件与参考文献表，覆盖多格式文献摄取、可解释去重归并、防误合并保护、正文—图表—文末连锁重编号、`GB/T 7714—2015` / `APA 7` / `IEEE` 格式转换，以及论断级引用位置与主题一致性核验。

## 1. 适用范围与触发条件

当遇到以下任意任务时启用本 Skill：
- 在 Harbor 评测环境中运行 `写作04｜参考文献与引用管理`（读取 `/input/case.json`、`task.md` 及稿件与文献库，输出至 `/app/output/`）；
- 需要合并去重混合来自 BibTeX（`.bib`）、RIS（`.ris`）、EndNote（`.enw`/`.ciw`）、CNKI 导出或 JSON 的文献库，区分“预印本与正式版/中英双语重复”与“同名作者同年不同论文”；
- 需要插入/删除/调序后重排正文、图片题注、表格注与附录编号，或转换参考文献为 `GB/T 7714—2015`、`APA 7`、`IEEE` 标准；
- 需要核查无文献支撑的裸断言、段末堆砌引用、悬空未解析引用及张冠李戴的论断—文献错配。

## 2. 输入与输出规范

### 输入
- **Harbor 环境**：`/input/case.json`、`task.md` 及 `/input/` 下的草稿（`.md`/`.tex`）与文献库文件。
- **本地模式**：用户指定的稿件与一个或多个文献库文件/目录。

### 输出（Harbor 环境写入 `/app/output/`；本地模式写入指定输出目录）
1. **`updated_manuscript.md`（或 `.tex`）& `formatted_references.txt`**：编号连锁同步后的可编辑稿件与规范化文末参考文献表。
2. **`clean_library.json`、`clean_library.bib` & `dedup_report.md`**：去重后规范文献库、干净 BibTeX 及含合并判据与防误合并记录的去重报告。
3. **`renumber_mapping.json` & `citation_audit.json`/`md`**：旧编号→新编号映射账本，以及引用位置/顺序/论断对齐审计报告。
4. **`result.json`**（Harbor 契约必需）：保留 `/input/case.json` 全部 `output_contract` 字段和 `case_id`，写入诚实状态与全套映射记录。

## 3. 依赖与路径约定

- **Python 环境**：Python 3.9+（**全部脚本仅使用 Python 标准库**，零第三方 `pip` 依赖）。
- **路径规则**：设 `<SKILL_DIR>` 为当前读取到本 `SKILL.md` 所在的真实目录（可能位于 `/skills/weekly-skill`、`/app/submission` 或 `.dsh/skills/reference-and-citation-manager`），**无需通读 `.py` 源码实现**——直接按以下 4 步命令行执行即可节约请求轮数。

## 4. 标准执行流程（4-Step Fast Closed-Loop Workflow）

### 步骤 1：多源文献库摄取与可解释去重（收得净）
读取 `/input/case.json` 与 `task.md` 后直接运行（脚本已自动跳过 `task.md` 等平台元文件）：
```bash
python -B "<SKILL_DIR>/scripts/ingest_and_dedup_bib.py" \
  --inputs /input \
  --out-json /app/work/clean_library.json \
  --out-bib /app/output/clean_library.bib \
  --out-report /app/output/dedup_report.md
```
检查 `dedup_report.md` 中的合并簇判据、`near_miss_non_merged` 防误合并保护与 `metadata_issues`（缺失年份/载体或可疑 DOI 格式）。

### 步骤 2：定位修正、连锁重编号与标准格式化（编得顺）
根据题面要求先在草稿中补齐无证裸断言的引用位置、拆散段末堆砌引用并剔除错配引用；然后运行连锁重排与格式转换（按需指定 `--style gbt7714-2015|apa7|ieee` 与 `--mode numeric|author-year`）：
```bash
python -B "<SKILL_DIR>/scripts/sync_and_format_citations.py" \
  --draft /app/work/edited_draft.md \
  --library /app/work/clean_library.json \
  --style gbt7714-2015 \
  --mode numeric \
  --out-draft /app/output/updated_manuscript.md \
  --out-refs /app/output/formatted_references.txt \
  --out-map /app/work/renumber_mapping.json
```

### 步骤 3：引用位置与论断级对齐审计（挂得对、对得上）
根据文献库题名/摘要/原文为正文重要论断填写 `/app/work/claim_citation_links.json`（模板见 `<SKILL_DIR>/templates/claim_citation_links_template.json`），运行审计脚本：
```bash
python -B "<SKILL_DIR>/scripts/audit_citation_alignment.py" \
  --draft /app/output/updated_manuscript.md \
  --library /app/work/clean_library.json \
  --mapping /app/work/renumber_mapping.json \
  --links /app/work/claim_citation_links.json \
  --out-json /app/work/citation_audit.json \
  --out-md /app/output/citation_audit.md \
  --strict
```
确认无悬空引用（Phantom Citation）、无编号断号、无主题错配（`CLAIM_CITATION_MISMATCH`）。若存在不可消除的字段缺失或待核查论断，诚实保留于审计清单。

### 步骤 4：组装 Harbor `result.json`
```bash
python -B "<SKILL_DIR>/scripts/build_result_json.py" \
  --case-json /input/case.json \
  --library /app/work/clean_library.json \
  --mapping /app/work/renumber_mapping.json \
  --audit /app/work/citation_audit.json \
  --draft /app/output/updated_manuscript.md \
  --bib /app/output/clean_library.bib \
  --refs /app/output/formatted_references.txt \
  --dedup-report /app/output/dedup_report.md \
  --audit-md /app/output/citation_audit.md \
  --out /app/output/result.json
```

## 5. 异常处理与边界策略

| 异常情形 | 处理方式 |
|---|---|
| **悬空引用（正文引了但库中无记录）** | `sync_and_format_citations.py` 保留原始未解析标记并写入 `unresolved_tokens`，`audit_citation_alignment.py` 阻断报错并列明行号，绝不瞎编一条文献补数。 |
| **同作者同年不同文章** | `ingest_and_dedup_bib.py` 触发 `near_miss_non_merged` 阻止误合并；`author-year` 模式自动分配 `2020a`、`2020b` 消歧。 |
| **可疑 DOI 或元数据缺失** | 在 `metadata_issues` 中标记欠缺字段（缺卷期/页码/可疑 DOI），绝不凭空补造页码或 DOI。 |

## 6. 最小调用示例（Example Only）

详见 `<SKILL_DIR>/examples/minimal_citation_example/README.md`。
