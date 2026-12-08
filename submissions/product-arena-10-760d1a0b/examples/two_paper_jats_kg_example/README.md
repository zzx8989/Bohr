# 双论文 JATS/JSON/XML 知识图谱最小示例（Example Only）

> **重要声明**：本目录下全部输入与输出仅作接口演示与自检参考（**Example Only / 非正式案例结果**），绝不冒充平台正式测评案例。

## 示例构造内容（完全贴合题面“输入修订”结构）

- `inputs/case.json`：含根级 `doi`、`title`、`authors`（仅属于第一篇原论文）及 `output_contract`。
- `inputs/corpus-manifest.json`：独立登记 `paper-primary` 与 `paper-secondary` 的 DOI、作者、许可证与独立视图。
- `inputs/primary-material.json`：第一篇论文正文段落（JATS `paragraph_id`，无 PDF 页码）。
- `inputs/secondary-material.json`：第二篇论文线性化正文段落。
- `inputs/secondary-publisher.xml.txt`：第二篇 JATS XML 原文件（`.xml.txt` 满足平台资源后缀约束，脚本同时支持 `.xml` 与 `.xml.txt`），保留 `<sub>`/`<inline-formula>` 上下标语义供核对。
- `inputs/material.json`：两篇段落的汇总索引（由 `ingest_corpus.py` 自动识别为视图归并，不计为第三篇）。
- `kg_draft_example.json`：符合规范的候选图谱草稿，包含共享概念合并（`CONCEPT-EA`）、物理样品/工况不可合并边界（`BND-001`、`BND-002`）、无法确定的跨篇优劣关系（`UND-001`）、源内权衡/冲突（`in_source_conflicts`）与未报告图像边界（`unreported_items`）。
- `kg_draft_trap_example.json`：反例测试文件——故意包含 4 类典型错误（把根 DOI 套用到第二篇、伪造 `pdf_page: 1`、拿同篇 `secondary-material.json` + `secondary-publisher.xml` 冒充跨篇合并、强行合并不同电压/基材下的测试指标），用于验证 `validate_and_align_kg.py` 的精准拦截能力。
- `sample_output_example.md`：示意输出说明。
