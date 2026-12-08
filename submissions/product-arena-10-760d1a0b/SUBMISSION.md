# 作品提交说明（阅读15｜文献知识图谱构建）

## 一、好任务：解决什么真实科研痛点

在跨文献知识图谱构建与多篇对比阅读中，普通大模型（基础 Agent）面临五类高频结构性失败：
1. **元数据串篇污染**：多篇输入时误把根级 `case.json` 的第一篇 DOI/作者套用到第二篇新增论文；
2. **同篇多视图伪装跨篇**：把同一篇论文的 JSON、XML 或汇总索引当成“两篇独立论文”，制造虚假的跨篇证据；
3. **伪造 PDF 页码**：输入包只有 JATS 段落 ID（`paragraph_id`）而无 PDF 页码时，凭空自造 `page: 1`；
4. **同名概念强制合并、抹平条件**：把两篇都出现的“electroadhesive pad / shear adhesion”强行合并成单一节点，把不同电压、基材和物理样品的测量数值混为一谈，甚至无对照依据就断定谁 `outperforms` 谁；
5. **长上下文超时与无证据共现边**：人工逐篇比对和手写巨型图谱 JSON 极易耗尽步数与时间预算导致超时，或把引言转述当成本文直接实验证据。

本作品升级打造 `literature-knowledge-graph` Skill，严格围绕题面“抽得准、连得对、对得齐、查得到回得去”及 `输入修订` 契约，构建**跨篇候选对齐预计算 + 紧凑 Pack 编译与稳定 ID 增量合并 + 确定性双账本防坑校验 + 多算法图查询与标准导出**全闭环工具链。

---

## 二、好作品：核心方法与使用方式

### 1. 四步极速闭环流水线（Pure Python 3.9+ 标准库）
1. **语料摄取、元数据隔离与跨篇候选对齐预计算（`scripts/ingest_corpus.py`）**：
   - 原生支持 `corpus-manifest.json`、`primary-material.json`、`secondary-material.json`、`secondary-publisher.xml`、`material.json`（及通用 PDF/Markdown 语料）；
   - 根 `case.json` 元数据严格只绑定第一篇；同篇多视图经哈希/DOI/标题归一为单一 `source_id` 的 `alternate_views`；无真实 PDF 时强制 `pdf_page = null`；
   - **新增跨篇候选对齐预计算器**：自动提取跨篇共享术语/缩写及各自伴随的数值条件分化信号（`has_divergent_numeric_conditions`），辅助 Agent 秒级锁定“应合并的抽象概念”与“须隔离的物理/条件实例”。
2. **紧凑语义 Pack 编译与确定性增量更新（`scripts/apply_kg_pack.py`）**：
   - Agent 仅需编写精简的 `kg_pack.json`（节省 ~70% 样板输出），脚本自动绑定规范 `source_id`、强制 `pdf_page = null`、关联 `xml_formula_context`、并在段落号笔误时执行同篇原文短引自动重锚定；支持 `--base-kg` 100% 锁定既有节点/边 ID 的增量更新。
3. **双账本防坑校验（`scripts/validate_and_align_kg.py`）**：
   - 严格执行受控 8 类实体与 11 类有向条件关系，建立 `merged_concepts` 与 `non_merged_boundaries` 双账本，确定性拦截 5 类严重违规（根 DOI 串篇、多视图冒充跨篇、JATS 伪造页码、短引失配、跨篇数值/条件非法合并与无条件 `outperforms`）。
4. **多模式图查询、三格式导出与 Harbor 契约组装（`scripts/query_and_export_kg.py` + `scripts/build_result_json.py`）**：
   - 支持 6 类图查询（跨篇概念与边界、主实验多跳证据链、冲突与 `undetermined` 审计、角色与 XML 公式溯源、通用关键词子图 `keyword_evidence_subgraph`、任意实体最短路径 `entity_shortest_paths`），导出 **`query_results.json`、`knowledge_graph.graphml`、`knowledge_graph.jsonld`、内嵌 Mermaid 分层子图的 `kg_and_queries_report.md`** 及兼容全格式 `output_contract` 的 `result.json`。

---

## 三、好效果：本地 DeepSeek Harness 真机 Bare vs Skill 对照与回归验证

以下均为本地真实脚本与官方 DeepSeek Harness（`@deepseek-ai/dsh`）同输入对照实测结果（明确标明为本地双论文仿真对照，非平台正式白板分）：

### 1. 同输入真机 Bare DeepSeek vs 本 Skill 量化对照（双论文 JATS/JSON/XML 修订包）

| 评估维度 | Bare DeepSeek（无 Skill 基线） | 加载 `literature-knowledge-graph`（本 Skill） | 实测增益 |
|---|---|---|---|
| **完成状态与耗时** | `300.09s` **超时终止**（`exit=124`，未生成 `result.json`） | **`155.61s` 零错完结**（`exit=0`，`status=completed`） | 耗时降低 **48.1%**，彻底消除超时 |
| **执行步数与 Token 成本** | `12` 步即在半途超时（`670,907` tokens，无最终交付） | **`17` 步 / `635,644` tokens** 全量闭环交付（相对首版 37 步/221 万 tokens 步数降 **54%**、Token 降 **71%**） | 17 步稳定跑完全流程 |
| **图谱结构与跨篇边界** | 无 `query_results.json`、无最终对齐报告、无 `result.json` | **`24` 节点 / `30` 有向条件边**，`5` 组跨篇概念对齐、`5` 条不合并边界（含 `cited_vs_primary_scope`）、`3` 条 `undetermined_relations`、`6` 条未报告项、`2` 条源内张力，**0 errors / 0 warnings** | 100% 原文短引与 JATS 定位，`pdf_page` 全为 `null` |
| **查询与标准导出** | **0** 项可执行图查询，无 GraphML / JSON-LD | **`6` 项真实执行图查询**（含最短路径与关键词子图）+ **GraphML + JSON-LD + Mermaid 报告 + Harbor `result.json`** | 完整可复用图谱生态交付 |

### 2. 最小闭环、增量更新、反例陷阱与真实双论文 PDF 回归测试

| 测试场景 | 输入与测试动作 | 实测验证结果 |
|---|---|---|
| **双论文 JATS/JSON/XML Pack 闭环与增量更新** | `ingest_corpus.py` → `apply_kg_pack.py`（含刻意植入段落号笔误与 `--base-kg` 增量）→ 校验与查询 | 隔离识别 `2` 篇独立论文（`deduped_views=3`，预计算 `12` 组跨篇候选对齐）；自动重锚定 `1` 处段落笔误；`validate_and_align_kg.py` 零错通过；`--base-kg` 增量更新 100% 保留原有节点与边 ID；导出 GraphML/JSON-LD/Mermaid 与 `result.json` |
| **反例陷阱拦截测试**（`kg_draft_trap_example.json`） | 故意植入根 DOI 串用到第二篇、JATS 伪造 `pdf_page: 1`、同篇 JSON+XML 冒充跨篇、无条件 `outperforms` 与编造短引 | `validate_and_align_kg.py` 精准截获 **`5` 类共 `7` 条严重错误**（`root_metadata_bleed_to_secondary`、`fabricated_pdf_page_on_jats_source`、`same_source_multiformat_disguised_as_cross_paper`、`missing_applicability_condition`、`ungrounded_short_quote`） |
| **真实科研双论文 PDF 实测**（`Gu2018` + `Liu2013`） | 双真实 PDF 语料摄取 + 跨篇图谱构建 + 3 图查询 | 隔离提取 `2` 篇文献，通过校验输出完整跨篇概念对齐、机械/材料不合并边界与 `undetermined_relations`（`honest_status="completed"`） |
