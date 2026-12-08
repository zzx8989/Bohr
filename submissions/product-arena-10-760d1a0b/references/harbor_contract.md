# Harbor 评测运行契约与输入修订核查清单（阅读15｜文献知识图谱构建）

## 1. 提交包技术约束
- 评测环境将参赛 Skill 安装至 `/skills/weekly-skill/`，所有脚本、模板与参考文档调用必须以 `<SKILL_DIR>`（`SKILL.md` 所在目录）拼接相对路径，严禁硬编码个人主机路径。
- 资源限制：最多 **50 个 UTF-8 文本文件**，单文件 **≤ 500 KB**，总大小 **≤ 2 MB**，无符号链接，**严禁携带 `.pdf`、`.docx`、`.pptx`、`.png`、`.pyc` 等二进制文件**。
- 严禁写入任何 API Key、账号令牌或预先生成的正式测评答案。

## 2. 题面“输入修订”六条核心铁律（每次执行必查）
1. **双论文独立语料与元数据隔离**：
   - 输入目录包含两篇独立、真实且许可可再分发的论文文本：`corpus-manifest.json`（各篇 `source_id`、DOI、作者、来源哈希、许可证）、`material.json`（两篇正文段落汇总索引）、`primary-material.json`（第一篇原论文）、`secondary-material.json`（第二篇新增论文）、`secondary-publisher.xml`（保留行内公式与上下标供核对）。
   - **铁律**：根级 `/input/case.json` 中的 `DOI / title / authors` **仅属于第一篇（primary），严禁套用到第二篇（secondary）**！
2. **同篇多格式视图去重（不算跨篇证据）**：
   - 同篇论文的不同文件表示（如 `secondary-material.json` 与 `secondary-publisher.xml`，或 `material.json` 汇总索引，或同篇 JSON + Markdown）必须归并到同一规范 `source_id` 的 `alternate_views`，**绝不能当作两篇独立文献或跨篇对齐证据**。
3. **JATS 段落锚点与禁造 PDF 页码**：
   - 每个实质节点和有向边必须绑定独立论文 `source_id`、组织方 JATS `paragraph_id` 及原文短引 `short_quote`。
   - **铁律**：修订输入包无真实 PDF 页码，`pdf_page` **必须为 `null`**，**严禁把自建页码 `1` 伪称为原 PDF 页码**！（仅当输入本身为真实 `.pdf` 文件时才允许记录物理 PDF 页码）。
4. **跨篇对齐与不可合并边界双账本（`alignment_ledger`）**：
   - `merged_concepts`：记录跨篇同一抽象概念的合并依据与两篇各自原文短引；不能强迫每个别名都合并。
   - `non_merged_boundaries`：相同通用方法/材料术语**不代表**两篇使用了相同物理样品、模型实例、数据集或实验条件；**严禁把不同论文的条件、样本和数值结果合成一个节点或合成结论**。
5. **公式核对与诚实缺失边界**：
   - JSON 正文中的行内公式与上下标被线性化时，必须结合 `secondary-publisher.xml` 核对原始 `<sub>`、`<sup>`、`<inline-formula>` 语义。
   - 输入包不提供图像像素、补充附件、底层临床或实验原始数据，**严禁推断或脑补其中未报告的数值**；未报告项（`unreported_items`）、源内冲突（`in_source_conflicts`）与无法确定的关系（`undetermined_relations`）必须明确保留。
6. **至少 3 个实际执行的图查询与 `/app/output/` 交付物**：
   - 工作中目录在 `/app/work/`，最终产物输出至 `/app/output/`，包含保留全部 `output_contract` 字段与 `case_id` 的 `result.json`、`knowledge_graph.json`、`knowledge_graph.graphml`、`query_results.json`（≥ 3 个实际执行查询及结果子图、支撑证据、无法确定的关系）与 `kg_and_queries_report.md`。
