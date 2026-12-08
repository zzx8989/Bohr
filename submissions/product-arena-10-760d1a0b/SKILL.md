---
name: literature-knowledge-graph
description: >-
  Build, validate, align, and query evidence-grounded scientific literature
  knowledge graphs across two or more papers (Harbor revised JATS/JSON/XML
  corpus or local PDF/Markdown inputs). Enforces per-paper DOI/author metadata
  isolation, deduplicates same-paper multi-format views, binds every node and
  directed conditional edge to canonical source_id, JATS paragraph_id, and
  verbatim short_quote (never fabricating pdf_page on JATS inputs), maintains
  dual merged_concepts and non_merged_boundaries ledgers, executes >=3
  verifiable graph queries, and exports GraphML and Harbor result.json.
---

# 文献知识图谱构建 Skill（`literature-knowledge-graph`）

本 Skill 用于围绕明确科研主题，从多篇文献（特别兼容 Harbor `输入修订` 规定的双论文 JATS/JSON/XML 语料包，以及本地科研 PDF/Markdown 语料）抽取**抽得准、连得对、对得齐、查得到回得去**的有向条件知识图谱，执行至少 3 个可核验的图查询，并如实保留不可合并边界、源内冲突与无法确定的关系。

## 1. 适用范围与触发条件

当遇到以下任意任务时启用本 Skill：
- 在 Harbor 评测环境中运行 `阅读15｜文献知识图谱构建`（读取 `/input/case.json`、`corpus-manifest.json`、`material.json`、`primary-material.json`、`secondary-material.json`、`secondary-publisher.xml` 等文件，输出至 `/app/output/`）；
- 需要从两篇或多篇科研论文中构建实体—关系知识图谱，绑定每条节点与边的原文短引与段落定位，并执行多跳/对比/冲突查询；
- 需要进行跨篇概念对齐与严格防误合并审计（区分共享抽象概念与不同物理样品/模型实例/实验条件）、或对既有图谱执行增量更新并保持原有节点/边 ID 稳定。

## 2. 核心防坑铁律（每次运行必守）

1. **双论文元数据严格隔离**：根级 `/input/case.json` 中的 `DOI`、`title`、`authors` **只属于第一篇（primary）**，严禁套用到第二篇（secondary）。每篇元信息严格按 `corpus-manifest.json` 或各自文件头独立绑定。
2. **同篇多格式视图去重**：同篇论文的多种文件格式（如 `secondary-material.json` 与 `secondary-publisher.xml`，或 `material.json` 汇总索引）会归并为同一规范 `source_id` 的 `alternate_views`，**绝不算作跨篇证据**。
3. **JATS 段落锚点与禁造 PDF 页码**：若输入包无真实 PDF 页码（`has_authentic_pdf_pages: false`），所有证据记录的 `pdf_page` **必须为 `null`**，**绝不允许把自建页码 `1` 伪称为原 PDF 页码**；必须使用真实 `source_id`、`paragraph_id` 及原文短引 `short_quote`，并在线性化公式处对照 `secondary-publisher.xml`。
4. **不强制合并，严禁合成不同条件的数值结论**：相同通用方法/材料术语不代表两篇使用了相同物理样品、模型实例、数据集或实验条件。抽象概念可在 `merged_concepts` 对齐，但各自样品、条件与测量结论必须保留在 `paper_specific_instance` 节点并在 `non_merged_boundaries` 登记原因。
5. **严禁推断未提供的图像/附件/底层数据**：无图像像素、补充附件或原始临床/实验表格时，严禁猜测其中数值；未报告与源内冲突分别如实记录至 `unreported_items`、`in_source_conflicts` 与 `undetermined_relations`。

## 3. 输入与输出规范

### 输入
- **Harbor 环境**：`/input/case.json`、`task.md` 及 `/input/`（或 `/app/work/`）下的 `corpus-manifest.json`、`material.json`、`primary-material.json`、`secondary-material.json`、`secondary-publisher.xml` 等语料文件。
- **本地模式**：任意包含两篇或多篇 `.json`/`.xml`/`.md`/`.pdf` 文献的目录。

### 输出（Harbor 环境写入 `/app/output/`；本地模式写入指定输出目录）
1. **`knowledge_graph.json`**：经确定性校验的完整知识图谱（含 `sources`、`same_paper_multiformat_dedup_records`、`nodes`、`edges`、`alignment_ledger.{merged_concepts, non_merged_boundaries}`、`undetermined_relations`、`unreported_items`、`in_source_conflicts`、`incremental_changelog`）。
2. **`knowledge_graph.graphml`**：标准 XML GraphML 1.0 可移植图谱文件（可直接导入 Gephi / NetworkX / Cytoscape）。
3. **`query_results.json`**：至少 3 个实际执行的图查询（覆盖跨篇对比、多跳证据链、冲突与 `undetermined` 探测、主实验 vs 转述与 XML 公式溯源）及其返回子图和原文证据。
4. **`kg_and_queries_report.md`**：人类可复核的图谱构建、对齐/不合并边界与查询报告。
5. **`result.json`**（Harbor 契约必需）：保留 `/input/case.json` 全部 `output_contract` 字段和 `case_id`，以及诚实状态（`completed` / `partial` / `failed`）、`reading_result`、`evidence_and_boundaries`、`uncertainty`、`change_records`、`artifacts` 与 `run_status`。

## 4. 依赖与路径约定

- **Python 环境**：Python 3.9+（核心流水线**仅使用 Python 标准库**，零第三方依赖；仅当输入为真实 `.pdf` 时自适应使用预装 `fitz` 或 `pypdf`，无 PDF 解析库时也会诚实记录边界）。
- **路径规则**：设 `<SKILL_DIR>` 为本 `SKILL.md` 所在目录（Harbor 中为 `/skills/weekly-skill`）。所有脚本、参考规范与模板均以 `<SKILL_DIR>` 拼接相对路径，**禁止硬编码任何个人本机路径**。

## 5. 标准执行流程（4-Step Closed-Loop Workflow）

### 步骤 1：阅读契约并摄取隔离语料
1. 读取 `/input/case.json`（确认 `case_id`、`output_contract`、自定义查询需求）及 `task.md`，阅读 `<SKILL_DIR>/references/kg_schema_and_alignment_rules.md` 与 `<SKILL_DIR>/references/harbor_contract.md`。
2. 运行语料摄取脚本，生成元数据严格隔离且多格式视图已去重的 `/app/work/corpus_index.json`：
```bash
python "<SKILL_DIR>/scripts/ingest_corpus.py" \
  --input-dir /input \
  --case-json /input/case.json \
  --out /app/work/corpus_index.json \
  --out-md /app/work/corpus_summary.md
```
查看 `corpus_summary.md`：确认各篇独立 `source_id`、DOI/作者归属、JATS `paragraph_id` 列表，以及 `xml_rich_text` 标记出的行内公式/上下标段落。

### 步骤 2：构建候选图谱草稿 `kg_draft.json`
严格对照 `corpus_index.json` 与 `<SKILL_DIR>/references/kg_schema_and_alignment_rules.md` 编写 `/app/work/kg_draft.json`（先保存早期完整版，再增量细化）：
- 为共享抽象概念建立 `cross_paper_shared_concept` 节点，并在 `alignment_ledger.merged_concepts` 说明跨篇合并依据；
- 为每篇各自的样品/数据集、条件、指标数值、结论建立 `paper_specific_instance` 节点，通过 `instance_of` / `variant_of` 挂接共享概念，并在 `alignment_ledger.non_merged_boundaries` 明确登记不可合并原因；
- 每条节点与每条有向边都必须带 `source_id`、`paragraph_id`、`pdf_page: null`（无真实 PDF 时）、可逐字回溯的 `short_quote` 及 `evidence_strength`（明确区分 `direct_experimental`、`author_interpretation` 与 `background_citation`）；
- 若做增量更新，传入 `--base-kg <prior_knowledge_graph.json>` 确保已有节点和边 ID 100% 保留。

### 步骤 3：确定性校验与对齐审计
运行 `<SKILL_DIR>/scripts/validate_and_align_kg.py`（先不加 `--allow-invalid`，若报错则按规则列表逐项修正 `kg_draft.json` 直至零严重错误）：
```bash
python "<SKILL_DIR>/scripts/validate_and_align_kg.py" \
  --corpus /app/work/corpus_index.json \
  --kg-draft /app/work/kg_draft.json \
  --out-kg /app/output/knowledge_graph.json \
  --out-report /app/work/kg_validation_report.json
```
核查脚本是否拦截了：根 DOI 串用到第二篇、伪造 `pdf_page`、同篇多视图冒充跨篇、`short_quote` 不在指定 `paragraph_id` 原文、不同条件的实例数值被强行合并、无证据共现边或无条件限制的跨篇 `outperforms`。

### 步骤 4：执行 ≥ 3 个图谱查询、导出 GraphML 并组装 `result.json`
1. 运行查询与导出脚本（若案例在 `case.json` 或题面提出了特定查询问题，按 `<SKILL_DIR>/templates/queries_template.json` 格式写入 `/app/work/queries.json` 并通过 `--queries` 传入；否则使用内置 4 套结构化科研查询）：
```bash
python "<SKILL_DIR>/scripts/query_and_export_kg.py" \
  --kg /app/output/knowledge_graph.json \
  --out-queries /app/output/query_results.json \
  --out-graphml /app/output/knowledge_graph.graphml \
  --out-md /app/output/kg_and_queries_report.md
```
2. 组装 Harbor 合规 `/app/output/result.json`：
```bash
python "<SKILL_DIR>/scripts/build_result_json.py" \
  --case-json /input/case.json \
  --corpus /app/work/corpus_index.json \
  --kg /app/output/knowledge_graph.json \
  --validation /app/work/kg_validation_report.json \
  --queries /app/output/query_results.json \
  --graphml /app/output/knowledge_graph.graphml \
  --report-md /app/output/kg_and_queries_report.md \
  --out /app/output/result.json
```

## 6. 异常处理与边界策略

| 异常情形 | 识别特征 | 处理方式 |
|---|---|---|
| **无真实 PDF 页码（JATS 输入）** | `has_authentic_pdf_pages=false` | 强制要求所有证据 `pdf_page=null`，使用 `paragraph_id` 定位；若检测到非空页码则触发 `fabricated_pdf_page_on_jats_source` 报错拦截。 |
| **同篇多文件视图伪装跨篇** | `secondary-material.json` 与 `secondary-publisher.xml` 或 `material.json` 混用 | `ingest_corpus.py` 通过哈希/DOI/标题归一至单一 `source_id`；若仅凭多视图声称跨篇对齐，触发 `same_source_multiformat_disguised_as_cross_paper`。 |
| **同术语不同样品/条件/冲突结论** | 两篇均含同一表面词但电压/基材/数据集不同 | 保留各自 `paper_specific_instance` 节点并记入 `non_merged_boundaries`；跨篇直接性能高下记入 `undetermined_relations`，禁止强行连 `outperforms`。 |
| **图像像素/附件/原始数据缺失** | 正文提及补充图表或底层数据但包内无附件 | 记录至 `unreported_items`，绝不推算或补全未报告数值。 |
| **基础 PDF 解析缺失或加密** | 容器无 `fitz/pypdf` 或 PDF 加密 | `ingest_corpus.py` 在 `ingestion_boundaries` 记明高风险缺失，`build_result_json.py` 诚实置 `status="partial"` 或 `"failed"`。 |

## 7. 最小调用示例（Example Only）

详见 `<SKILL_DIR>/examples/two_paper_jats_kg_example/README.md` 与 `sample_output_example.md`。
