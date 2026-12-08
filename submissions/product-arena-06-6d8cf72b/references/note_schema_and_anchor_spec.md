# 结构化文献笔记字段字典与锚点规范

## 1. 四项质量原则
- **对得上**：`section_summaries` 必须与 `paper_skeleton.json` 中原生 `sections` 先后论证顺序一致，且填明 `argument_role`（节内论证角色）与 `transition_to_next`（节间承接关系）。
- **留得住**：`paper_card` 必须具备横向对比七大要素：`research_question`、`data_or_specimens`、`method_and_setup`、`validity_preconditions`（成立前提条件）、`key_quantitative_findings`、`concrete_limitations`（失效边界）及 `unreported_items`；区分 `machine_verified` 与 `needs_manual_check`/`not_reported`。
- **找得回**：每条摘要、卡片要素与知识点均需绑定真实存在于 `valid_anchor_index` 的锚点（`P-xxxx`、`SEC-xxx`、`FIG-xxx`、`TAB-xxx` 或 JATS `paragraph_id`），定量数值必须能在绑定锚点原文中回溯。
- **用得上**：`knowledge_units` 为扁平可检索单元，含 `unit_id`、`unit_type`、`canonical_term`、`aliases`、`definition_or_claim`、`conditions`、`anchors`，并可导出为 `.jsonl` 供跨篇检索对比。
