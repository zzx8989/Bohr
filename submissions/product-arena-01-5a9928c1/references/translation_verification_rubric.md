# 科研文献翻译四维核验口径（术语稳、段落全、关系准、可核验）

1. **段落全（Completeness & Alignment）**：
   - `bilingual_segments.json` 与 `segments.json` 的 `SEG-xxxx` 顺序必须 1:1 对齐，不允许漏段、重段、错位或把英文正文未译原样透传（参考文献条目可按任务要求保留原文或附中文说明）。
2. **术语稳（Terminology Consistency）**：
   - 先提取并锁定 `glossary.json`（`en`、`abbr`、`zh_locked`、`forbidden_zh`）。
   - 全篇跨标题、摘要、正文、图注、表格与结论扫描，同一英文术语必须保持唯一锁定译名；首次出现缩写须遵循 `锁定中文全称（ABBR）` 格式。
3. **关系准（Invariant & Modality/Logic Conservation）**：
   - 数值+单位（含 SI 等价与 `±` 误差区间）、行内/独立公式编号、图表编号与文献引用标记必须 100% 守恒。
   - 否定词（`not/never/no/neither/fails to`）、限定词（`may/might/suggest/only/at most/under ... conditions`）与让步/转折词（`although/whereas/however`）必须在中文译文中保留对应语义强度，严禁将或然推论改写为绝对肯定。
4. **可核验（Provenance & Uncertainty Ledger）**：
   - 每段译文必须保留 `locator`（页码/JATS `paragraph_id`/行号），关键译法附 `translation_notes`，低置信或一词多义处记入 `uncertainties` 供人工复核。
