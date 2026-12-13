---
name: literature-knowledge-graph
description: >-
  Build, validate, align, and query evidence-grounded scientific literature
  knowledge graphs across two or more papers (Harbor revised JATS/JSON/XML
  corpus or local PDF/Markdown inputs). Pre-computes cross-paper candidate
  alignment overlaps and numeric divergence signals, enforces strict per-paper
  DOI/author metadata isolation and same-paper multi-format view deduplication,
  compiles compact kg_pack.json into validated nodes and directed conditional
  edges anchored to canonical source_id, JATS paragraph_id, and verbatim
  short_quote (never fabricating pdf_page on JATS inputs), maintains dual
  merged_concepts and non_merged_boundaries ledgers, executes >=3 verifiable
  graph queries, and exports GraphML, JSON-LD, Mermaid, and Harbor result.json.
---

# 文献知识图谱构建 Skill（`literature-knowledge-graph`）

本 Skill 用于围绕明确科研主题，从多篇文献（特别兼容 Harbor `输入修订` 规定的双论文 JATS/JSON/XML 语料包，以及本地科研 PDF/Markdown 语料）抽取**抽得准、连得对、对得齐、查得到回得去**的有向条件知识图谱，执行至少 3 个可核验的图查询，并如实保留不可合并边界、源内冲突与无法确定的关系。

## 1. 适用范围与触发条件

当遇到以下任意任务时启用本 Skill：
- 在 Harbor 评测环境中运行 `阅读15｜文献知识图谱构建`（读取 `/input/case.json`、`corpus-manifest.json`、`material.json`、`primary-material.json`、`secondary-material.json`、`secondary-publisher.xml` 等文件，输出至 `/app/output/`）；
- 需要从两篇或多篇科研论文中构建实体—关系知识图谱，绑定每条节点与边的原文短引与段落定位，并执行跨篇对比、多跳路径或冲突查询；
- 需要进行跨篇概念对齐与严格防误合并审计（区分共享抽象概念与不同物理样品/模型实例/实验条件）、或对既有图谱执行稳定 ID 增量更新。

## 2. 核心防坑铁律（每次运行必守）

1. **Task-First 优先**：始终以 `/input/case.json` 与 `/input/task.md` 的显式任务目标、定制查询问题和 `output_contract` 字段为最高优先级。
2. **双论文元数据严格隔离**：根级 `/input/case.json` 中的 `DOI`、`title`、`authors` **只属于第一篇（primary）**，严禁套用到第二篇（secondary）。每篇元信息严格按 `corpus-manifest.json` 或各自文件头独立绑定。
3. **同篇多格式视图去重**：同篇论文的多种文件格式（如 `secondary-material.json` 与 `secondary-publisher.xml`，或 `material.json` 汇总索引）会归并为同一规范 `source_id` 的 `alternate_views`，**绝不算作跨篇证据**。
4. **JATS 段落锚点与禁造 PDF 页码**：若输入包无真实 PDF 页码（`has_authentic_pdf_pages: false`），所有证据记录的 `pdf_page` **必须为 `null`**，**绝不允许把自建页码 `1` 伪称为原 PDF 页码**；必须使用真实 `source_id`、`paragraph_id` 及原文短引 `short_quote`。
5. **不强制合并，严禁合成不同条件的数值结论**：相同通用方法/材料术语不代表两篇使用了相同物理样品、模型实例、数据集或实验条件。抽象概念可在 `merged_concepts` 对齐，但各自样品、条件与测量结论必须保留在 `paper_specific_instance` 节点并在 `non_merged_boundaries` 登记原因；跨篇不同条件下的性能高下记入 `undetermined_relations`，**严禁直连 `outperforms`**。
6. **严禁推断未提供的图像/附件/底层数据**：无图像像素、补充附件或原始数据时，未报告与源内冲突分别如实记录至 `unreported_items`、`in_source_conflicts` 与 `undetermined_relations`。

## 3. 依赖与路径约定

- **Python 环境**：Python 3.9+（核心摄取、Pack 编译、校验对齐、图查询与 GraphML/JSON-LD 导出脚本**仅使用 Python 标准库**，零第三方依赖；仅读取真实 `.pdf` 时依赖容器预装 `fitz` 或 `pypdf`，若均缺失则诚实记录 `pdf_parse_error` 边界并降级 `status`）。
- **路径规则与极速预算铁律（Harbor 64 请求 / 900 秒 / 单次响应 ≤ 16,384 tokens 含推理）**：
  - 设 `<SKILL_DIR>` 为当前读取到本 `SKILL.md` 所在的真实目录（可能位于 `/skills/weekly-skill`、`/app/submission` 或 `.dsh/skills/literature-knowledge-graph`）。
  - **严禁探索 Skill 目录与冗余查源码**：禁止列举 `<SKILL_DIR>` 目录、禁止读取 `references/`、`templates/`、`examples/`、`.py` 源码或 `Select-String` 查实现——所有 CLI 参数、合法枚举值与紧凑 `kg_pack.json` / `queries.json` 规范均已完整内联于下方，读完输入后直接执行步骤 1！
  - **真正完备再停机（STOP ONLY WHEN TRULY COMPLETE）**：不可只看命令行退出码为 `0` 就停机！必须确认 `/app/output/result.json` 满足：① `status == "completed"`；② `run_status.covered_source_ids` 覆盖语料中全部规范论文（`missing_corpus_source_ids` 为空）；③ 任务指定查询（或默认 4 套查询）均已实际返回结果。若为 `partial` 或 `failed` 且仍有预算，先针对性补齐再重跑；若遇不可恢复输入缺损（如缺失/损坏文件），仍须运行 `build_result_json.py`（或 `--status partial` / `failed`）诚实落盘后再停机。
  - **早存盘策略**：先用核心高价值实体与关系跑通步骤 1–4 落盘 `/app/output/knowledge_graph.json`、`query_results.json`、`result.json`，再视剩余步数增量扩展（可用 `--base-kg` 锁定已有 ID）。

## 4. 标准执行流程（4-Step Fast Pack Closed-Loop Workflow）

### 步骤 1：摄取隔离语料并查看预计算的跨篇候选对齐表
读取 `/input/case.json` 与 `/input/task.md` 后直接运行：
```bash
python -B "<SKILL_DIR>/scripts/ingest_corpus.py" \
  --input-dir /input \
  --case-json /input/case.json \
  --out /app/work/corpus_index.json \
  --out-md /app/work/corpus_summary.md
```
查看 `/app/work/corpus_summary.md`（若段落超过 20 段可按需查阅 `/app/work/corpus_index.json`）：确认独立 `source_id`、去重视图、**第 2.5 节预计算的跨篇候选对齐与数值分化提示**，以及标注 `[XML formula/sub/sup available]` 的公式段落。

### 步骤 2：编写精简 `kg_pack.json` 并一键编译为完整 `kg_draft.json`
编写紧凑的 `/app/work/kg_pack.json`（无需重复手写 `pdf_page: null`、`node_scope`、`mention_role` 或 `xml_formula_context`，脚本会自动从 `corpus_index.json` 确定性回填，并在段落号笔误时执行同篇精确短引重锚定）：
```json
{
  "topic": "跨论文主题简述",
  "nodes": [
    {
      "id": "CONCEPT-EA",
      "name": "Electroadhesion",
      "type": "method",
      "aliases": ["EA", "electrostatic adhesion"],
      "evidence": [
        {"source": "paper-primary", "pid": "sec1-p1", "quote": "原文精确短引", "strength": "author_interpretation"},
        {"source": "paper-secondary", "pid": "p1", "quote": "第二篇原文精确短引", "strength": "author_interpretation"}
      ]
    },
    {
      "id": "NODE-P1-PAD",
      "name": "Paper-1 copper-Kapton pad",
      "type": "material",
      "source": "paper-primary",
      "pid": "sec2-p1",
      "quote": "原文精确短引",
      "strength": "direct_experimental"
    }
  ],
  "edges": [
    {
      "id": "EDGE-001",
      "source": "NODE-P1-PAD",
      "target": "CONCEPT-EA",
      "rel": "instance_of",
      "condition": "Paper-1 copper-Kapton flexible pad implementation",
      "source_id": "paper-primary",
      "pid": "sec2-p1",
      "quote": "原文精确短引",
      "strength": "direct_experimental"
    }
  ],
  "merged_concepts": [
    {"id": "CONCEPT-EA", "basis": "两篇指代同一物理机制，但具体样品与实验条件保持独立。"}
  ],
  "non_merged_boundaries": [
    {
      "term": "electroadhesive pad",
      "nodes": ["NODE-P1-PAD", "NODE-P2-PAD"],
      "reason": "different_sample_or_condition",
      "dimension": "电极材料、驱动电压与测试基材",
      "explanation": "两篇物理样品与实验工况不同，禁止合并测量结论。"
    }
  ],
  "undetermined_relations": [
    {
      "subject": "NODE-P2-PAD",
      "object": "NODE-P1-PAD",
      "rel": "outperforms",
      "reason": "缺乏同基材同电压对照实验，无法判定绝对优劣。",
      "missing": "同基材同工况平行对照测试数据"
    }
  ],
  "unreported_items": [{"source_id": "paper-secondary", "item": "未提供图像像素与原始表格数据"}],
  "in_source_conflicts": []
}
```
允许的 `type`：`researcher`、`material`、`method`、`task`、`metric`、`finding`、`dataset_or_sample`、`condition`（其中 `condition`/`dataset_or_sample`/`finding` 必须为 `paper_specific_instance`，严禁跨篇合并）。
允许的 `rel`：`uses`、`evaluates_on`、`has_metric`、`reports_finding`、`compares_with`、`outperforms`、`supports`、`contradicts`、`requires_condition`、`variant_of`、`instance_of`。
允许的 `strength`：`direct_experimental`、`author_interpretation`、`background_citation`。
允许的 `non_merged_boundaries[].reason`：`different_sample_or_condition`、`homonym_conflict`、`conflicting_findings`、`different_model_or_dataset_instance`、`cited_vs_primary_scope`、`insufficient_alignment_evidence`。
`in_source_conflicts` 条目格式：`{"source_id": "paper-primary", "detail": "冲突或条件限制说明"}`。

运行 Pack 编译脚本（若做增量更新，**步骤 2 与步骤 3 均须追加 `--base-kg <prior_knowledge_graph.json>`** 以保留既有节点/边 ID 并执行增量审计）：
```bash
python -B "<SKILL_DIR>/scripts/apply_kg_pack.py" \
  --corpus /app/work/corpus_index.json \
  --pack /app/work/kg_pack.json \
  --out-draft /app/work/kg_draft.json
```
（注意：请使用上列允许的精确枚举值；`apply_kg_pack.py` 仅做显式同义词映射，不再静默改写非法 `entity_type`、`relation_type` 或 `evidence_strength`，以便步骤 3 精准拦截。）

### 步骤 3：确定性防坑校验与跨篇对齐审计
```bash
python -B "<SKILL_DIR>/scripts/validate_and_align_kg.py" \
  --corpus /app/work/corpus_index.json \
  --kg-draft /app/work/kg_draft.json \
  --out-kg /app/output/knowledge_graph.json \
  --out-report /app/work/kg_validation_report.json
```
（若在步骤 2 传入了 `--base-kg <prior_knowledge_graph.json>`，此处同样追加 `--base-kg <prior_knowledge_graph.json>`。）
若返回非零退出码（`critical_error_count > 0`），按 `kg_validation_report.json` 定位具体错误修改 `kg_pack.json` 后重跑步骤 2–3 直至零严重错误。

### 步骤 4：执行 ≥ 3 个图查询、导出标准图谱并组装 `result.json`
1. 若 `/input/task.md` 或 `case.json` 提出了特定查询问题，编写 `/app/work/queries.json`（列表格式：`[{"query_id":"Q1","title":"...","question":"...","query_type":"keyword_evidence_subgraph","parameters":{"keywords":["..."],"max_hops":2}}]`；仅支持 `cross_paper_concept_and_boundary`、`multi_hop_mechanism_to_finding`、`conflict_and_undetermined_audit`、`provenance_and_role_audit`、`keyword_evidence_subgraph`、`entity_shortest_paths`（参数 `start_keyword`/`end_keyword`））并通过 `--queries /app/work/queries.json` 传入（缺省时自动运行内置 4 套科研查询）：
```bash
python -B "<SKILL_DIR>/scripts/query_and_export_kg.py" \
  --kg /app/output/knowledge_graph.json \
  --queries /app/work/queries.json \
  --out-queries /app/output/query_results.json \
  --out-graphml /app/output/knowledge_graph.graphml \
  --out-jsonld /app/output/knowledge_graph.jsonld \
  --out-md /app/output/kg_and_queries_report.md
```
（若未创建 `/app/work/queries.json`，移除 `--queries /app/work/queries.json` 行即可自动执行内置 4 套查询。）
2. 组装 Harbor 合规 `/app/output/result.json`：
```bash
python -B "<SKILL_DIR>/scripts/build_result_json.py" \
  --case-json /input/case.json \
  --corpus /app/work/corpus_index.json \
  --kg /app/output/knowledge_graph.json \
  --validation /app/work/kg_validation_report.json \
  --queries /app/output/query_results.json \
  --graphml /app/output/knowledge_graph.graphml \
  --jsonld /app/output/knowledge_graph.jsonld \
  --report-md /app/output/kg_and_queries_report.md \
  --out /app/output/result.json
```

## 5. 异常处理与边界策略

| 异常情形 | 识别特征 | 处理方式 |
|---|---|---|
| **无真实 PDF 页码（JATS 输入）** | `has_authentic_pdf_pages=false` | `apply_kg_pack.py` 自动强制 `pdf_page=null` 并绑定 `paragraph_id`；`validate_and_align_kg.py` 拦截任何非空伪造页码。 |
| **同篇多文件视图伪装跨篇** | `secondary-material.json` 与 `secondary-publisher.xml` 或 `material.json` 混用 | `ingest_corpus.py` 按哈希/DOI/标题归并至单一 `source_id`，禁止将多视图计为跨篇对齐。 |
| **同术语不同样品/条件/冲突结论** | 预计算表标出 `has_divergent_numeric_conditions=true` | 抽象概念合并入 `merged_concepts`，各自样品/条件/数值保留为 `paper_specific_instance` 并登记 `non_merged_boundaries` 与 `undetermined_relations`。 |
| **图像像素/附件/原始数据缺失** | 正文提及补充图表或底层数据但包内无附件 | 记入 `unreported_items`，绝不推算或补全未报告数值。 |
| **基础 PDF 解析缺失或加密 / 前置步骤失败** | 容器无 `fitz/pypdf`、PDF 加密或前置报错 | `ingest_corpus.py` 写入 `ingestion_boundaries`；即使无法产出完整图谱，仍可通过 `--status partial`/`failed` 运行 `build_result_json.py` 诚实记录边界并落盘 `result.json`。 |

## 6. 最小调用示例（Example Only）

详见 `<SKILL_DIR>/examples/two_paper_jats_kg_example/README.md` 与 `sample_output_example.md`。
