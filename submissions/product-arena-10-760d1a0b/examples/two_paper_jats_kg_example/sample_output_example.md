# 最小双论文 JATS 知识图谱示意输出（Example Only）

> 本文件仅演示最小双论文示例运行 `literature-knowledge-graph` Skill 后的结构化输出形态，**并非平台正式测评案例结果**。

1. **`corpus_index.json`**：隔离识别出 2 篇规范文献 `paper-primary`（DOI `10.1000/example.primary.2013`）与 `paper-secondary`（DOI `10.1000/example.secondary.2018`），将 `secondary-material.json`、`secondary-publisher.xml.txt` 与 `material.json` 自动去重归并为各自视图，所有段落 `pdf_page` 保持为 `null`。
2. **`knowledge_graph.json`**：包含 `10` 个实体节点、`8` 条带 `applicability_condition` 的有向边、`1` 个共享概念对齐（`CONCEPT-EA`）、`2` 条不合并边界（`BND-001`、`BND-002`）、`1` 条无法确定关系（`UND-001`）、`1` 条源内冲突及 `1` 条未报告边界。
3. **`query_results.json`**：实际执行 `Q1–Q4` 共 4 个图查询，返回完整子图与 JATS `paragraph_id` + `short_quote` 原文短引（含 `secondary-publisher.xml` 中 `\sigma_{max} = 11.4\text{ kPa}` 的公式核对）。
4. **反例拦截（`kg_draft_trap_example.json`）**：`validate_and_align_kg.py` 自动截获 `root_metadata_bleed_to_secondary`、`fabricated_pdf_page_on_jats_source`、`same_source_multiformat_disguised_as_cross_paper`、`illegal_cross_paper_condition_or_finding_merge`、`missing_applicability_condition` 与 `ungrounded_short_quote` 全部 6 类共 8 条严重错误。
