# 结构化文献笔记字段字典与锚点规范（v1.1）

## 1. 四项质量原则
- **对得上**：`section_summaries` 必须与 `paper_skeleton.json` 中原生 `sections` 先后论证顺序一致，且填明 `argument_role`（节内论证角色）与 `transition_to_next`（节间承接关系）。
- **留得住**：`paper_card` 必须具备横向对比七大要素：`research_question`、`data_or_specimens`、`method_and_setup`、`validity_preconditions`（成立前提条件）、`key_quantitative_findings`、`concrete_limitations`（失效边界）及 `unreported_items`；严格校验每条定量发现自身绑定的 `preconditions`（及可选 `precondition_anchors` / `limit_anchors`），禁止靠全局前提虚报 100% 绑定率；严格区分 `machine_verified`、`needs_manual_check` 与 `not_reported`。
- **找得回**：每条摘要、卡片要素、未报告项核查范围（`checked_anchors`）、案例定向回答（`task_answers`）与知识点均需绑定真实存在于 `valid_anchor_index` 的锚点（单篇用 `P-xxxx`、`SEC-xxx`、`FIG-xxx`、`TAB-xxx` 或 JATS `paragraph_id`；多篇汇总用 `DOC1:P-xxxx`、`DOC2:SEC-xxx` 前缀）；所有定量论断的**数值、单位与比较符极性**必须在绑定锚点原文中回溯。
- **用得上**：`knowledge_units` 为扁平可检索单元，含 `unit_id`、`unit_type`、`canonical_term`、`aliases`、`definition_or_claim`、`conditions`、`verification_status`、`anchors`，跨全 Unicode 字符集规范化去重并导出为 `.jsonl` 与 UTF-8-SIG 单行 `comparable_card.csv`。
