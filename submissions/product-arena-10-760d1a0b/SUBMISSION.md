# 作品提交说明（阅读15｜文献知识图谱构建）

## 一、好任务：解决什么真实科研痛点

在跨文献知识图谱构建与多篇对比阅读中，普通大模型（基础 Agent）面临五类高频结构性失败：
1. **元数据串篇污染**：多篇输入时误把根级 `case.json` 的第一篇 DOI/作者套用到第二篇新增论文；
2. **同篇多视图伪装跨篇**：把同一篇论文的 JSON、XML 或汇总索引当成“两篇独立论文”，制造虚假的跨篇证据；
3. **伪造 PDF 页码**：输入包只有 JATS 段落 ID（`paragraph_id`）而无 PDF 页码时，凭空自造 `page: 1`；
4. **同名概念强制合并、抹平条件**：把两篇都出现的“electroadhesive pad / shear adhesion”强行合并成单一节点，把不同电压、基材和物理样品的测量数值混为一谈，甚至无对照依据就断定谁 `outperforms` 谁；
5. **无证据共现边与缺口掩盖**：把引言转述别人的结果当成本文实验直接证据，或忽略缺失的图像像素/补充附件直接编造数值。

本作品开发 `literature-knowledge-graph` Skill，严格围绕题面“抽得准、连得对、对得齐、查得到回得去”及 `输入修订` 契约，构建零第三方依赖的确定性摄取—对齐校验—图查询闭环工具链。

---

## 二、好作品：核心方法与使用方式

### 1. 四步闭环流水线（Pure Python 3.9+ 标准库）
1. **语料摄取与元数据隔离（`scripts/ingest_corpus.py`）**：
   - 原生支持 `corpus-manifest.json`、`primary-material.json`、`secondary-material.json`、`secondary-publisher.xml`、`material.json`（及通用 PDF/Markdown 语料）；
   - 根 `case.json` 元数据严格只绑定第一篇；同篇多种文件格式经哈希/DOI/标题归一为单一 `source_id` 的 `alternate_views`；无真实 PDF 时强制 `pdf_page = null` 并保留 JATS `paragraph_id` 与 XML `<sub>`/`<sup>`/`<inline-formula>` 富文本对照。
2. **双账本跨篇对齐与原文短引核验（`scripts/validate_and_align_kg.py`）**：
   - 受控 8 类实体与 11 类有向条件关系（拒绝无条件共现边）；
   - 建立 `alignment_ledger.merged_concepts`（仅允许抽象概念跨篇对齐）与 `alignment_ledger.non_merged_boundaries`（强制隔离不同物理样品、实验条件、数值指标并记录 `non_merge_reason`）；
   - 逐条回查 `short_quote` 是否真实存在于指定 `(source_id, paragraph_id)` 原文中（支持 JATS 线性化/XML 公式对齐与 Unicode 连字符归一化），支持 `--base-kg` 增量更新 ID 守恒核验。
3. **可核验图查询与标准导出（`scripts/query_and_export_kg.py`）**：
   - 执行至少 3 个真实结构化查询（跨篇共享概念 vs 不合并边界、主实验多跳证据链、冲突与 `undetermined_relations` 审计、主实验 vs 背景转述与 XML 公式溯源），导出 `query_results.json`、标准 XML `knowledge_graph.graphml` 与 `kg_and_queries_report.md`。
4. **Harbor 契约组装（`scripts/build_result_json.py`）**：
   - 保留 `case.json` 全部 `output_contract` 字段，生成完整 `result.json`。

### 2. 调用方式与最小示例
完整 CLI 命令与双论文 JATS 最小仿真示例见 `README.md` 与 `examples/two_paper_jats_kg_example/`。

---

## 三、好效果：最小双论文闭环与真实两篇 PDF 实测结果

以下均为本地真实运行脚本的实测输出（非平台白板分）：

| 测试场景 | 输入与测试动作 | 实测验证结果 |
|---|---|---|
| **双论文 JATS/JSON/XML 最小示例**（`examples/two_paper_jats_kg_example/`） | `corpus-manifest.json` + `primary/secondary-material.json` + `secondary-publisher.xml` + `material.json` | 隔离识别 `2` 篇独立论文（`deduped_views=3`）；校验通过 `10` 节点、`8` 有向边、`1` 个共享概念合并（`CONCEPT-EA`）、`2` 条不合并边界、`1` 条 `undetermined_relations`、`4` 处 XML 公式锚点；执行 `3` 个图查询并生成 GraphML 与 `result.json`（`honest_status="completed"`） |
| **反例陷阱拦截测试**（`kg_draft_trap_example.json`） | 故意植入根 DOI 串用到第二篇、JATS 伪造 `pdf_page: 1`、同篇 JSON+XML 冒充跨篇、无条件 `outperforms` 与编造短引 | `validate_and_align_kg.py` 精准截获 `5` 类共 `7` 条严重错误：`root_metadata_bleed_to_secondary`、`fabricated_pdf_page_on_jats_source`、`same_source_multiformat_disguised_as_cross_paper`、`missing_applicability_condition`、`ungrounded_short_quote` |
| **真实科研双论文 PDF 实测**（`Gu2018_SoftWallClimbing.pdf` + `Liu2013_EC_WallClimbing.pdf`） | 双真实 PDF 语料摄取 + 跨篇图谱构建 + 3 图查询 | 隔离提取 `2` 篇文献（`paper-primary` 13 段含 DOI、`paper-secondary` 45 段）；通过校验输出 `6` 节点、`5` 条有向条件边、`1` 个跨篇概念对齐、`1` 条机械/材料不合并边界、`1` 条 `undetermined_relations`；执行 `3` 个图查询并交付 `result.json`（`honest_status="completed"`） |

### Bare Agent（无约束抽图） vs 本 Skill 定量对照（基于双论文 JATS 示例与反例实测）

| 评估指标 | Bare 抽图典型失效（`kg_draft_trap_example.json`） | `literature-knowledge-graph`（本 Skill 正例闭环） |
|---|---|---|
| 跨篇元数据与多视图隔离 | 根 DOI 串篇污染 + 同篇 JSON/XML 冒充跨篇（触发严重错误） | 精确识别 `2` 篇独立论文，同篇 `3` 视图去重归并（`deduped_views=3`） |
| JATS 位置锚点诚实性 | 无 PDF 时编造 `pdf_page: 1`（违反契约） | 强制 `pdf_page: null` + 保留 `paragraph_id` 与 **4** 处 XML 公式锚点 |
| 实体条件对齐与防混同 | 无条件 `outperforms` + 同名异构节点强行合并 | **1** 个概念对齐 + **2** 条条件/样本不合并边界 + **1** 条 `undetermined_relations` |
| 原文短引校验与图查询交付 | 编造 `short_quote`（反例共拦截 **5** 类 **7** 条严重错误） | **10** 节点 / **8** 边 100% 原文短引落盘 + **3** 项图查询 + GraphML 与 `result.json` |
