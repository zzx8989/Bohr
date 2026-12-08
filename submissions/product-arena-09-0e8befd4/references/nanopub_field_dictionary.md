# Nanopublication 字段字典与拆解对齐规范（`nanopublication-builder`）

本文档定义 `nanopublication-builder` 的核心数据结构、W3C Nanopublication 四子图映射关系、原子断言粒度判据、最小充分证据绑定规则与去重/冲突检测规范，供其他科研团队与 Agent 直接复用。

---

## 1. W3C 四子图架构映射

每条微型出版物（Nanopublication）严格遵循 W3C / Nanopublication Guidelines 的四命名子图范式：

| 子图名称 | JSON 字段路径 | RDF / TriG 命名图 | 核心职责 |
|---|---|---|---|
| **Head** | `nanopublications[i].head` | `sub:Head` | 声明该 Nanopublication 的唯一根 URI，并通过 `np:hasAssertion`、`np:hasProvenance`、`np:hasPublicationInfo` 绑定其余三个子图。 |
| **Assertion** | `nanopublications[i].assertion` | `sub:assertion` | 承载**单一、可独立判断真假**的科研断言（主体 `subject`、受控关系 `predicate`、客体与定量值 `object`、成立条件与适用范围 `conditions_and_scope`）。 |
| **Provenance** | `nanopublications[i].provenance` | `sub:provenance` | 记录该断言如何从原论文得出：证据类型（直接实验证据/间接推论/引述前人/跨图表证据/未报告）、原文最小引文片段 `evidence_quote`、精确原文位置 `locator`、源文献元数据与置信度依据 `confidence_rationale`。 |
| **PublicationInfo** | `nanopublications[i].pubinfo` | `sub:pubinfo` | 记录该 Nanopublication 自身的生成时间、构建工具/版本、许可证、演化状态与人工/自动复核状态。 |

---

## 2. 顶层与单条记录字段字典

### 2.1 顶层集合字段（`nanopubs.json`）

| 字段名 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `schema_version` | `string` | 是 | 固定为 `"1.0.0"`。 |
| `example_only` | `boolean` | 是 | 示例数据设为 `true`，实际案例运行结果必须设为 `false`。 |
| `base_namespace` | `string (URI)` | 是 | Nanopublication 默认命名空间前缀，如 `"https://purl.org/nanopub/temp/bohr-np/"`。 |
| `source_document` | `object` | 是 | 主文献级元数据：`source_id`、`doi`（未知填 `null` 并在不确定性说明，严禁编造）、`title`、`authors`（字符串数组）、`year`、`venue_or_journal`、`version`、`source_file`、`source_format`（`pdf`/`jats_xml`/`json`/`markdown`/`text`）。 |
| `nanopublications` | `array<object>` | 是 | 拆解并绑定证据后的 Nanopublication 列表。 |
| `unresolved_or_rejected_claims` | `array<object>` | 否 | 因无文本层、跨图表缺失、原文未报告或证据不足而拒绝写成事实断言的问题/候选记录。 |

### 2.2 `Assertion` 子图字段

| 字段名 | 类型 | 必填 | 约束与使用边界 |
|---|---|---|---|
| `assertion_id` | `string` | 是 | 唯一断言 ID，如 `"NP-0001-A1"`。 |
| `statement` | `string` | 是 | 单句自然语言原子陈述。**上限约束**：英文 ≤ 45 词（或 ≤ 320 字符），中文 ≤ 140 字；禁止把整段摘要或多句结论塞入单个 `statement`。 |
| `epistemic_status` | `string` | 是 | 枚举：`asserted`（原文确立结论）、`hypothesized`（假设/推测）、`cited_prior_work`（引述前人结论）、`insufficient_evidence`（证据不足/未报告）、`conflicting_evidence`（材料内部或跨源冲突）。 |
| `subject.label` | `string` | 是 | 被研究或施事的明确主体名称（禁止用 `"it"` / `"this method"` 等无指代代词）。 |
| `subject.entity_type` | `string` | 是 | 受控实体类型，见 `predicate_vocabulary.json` 的 `entity_types`。 |
| `subject.identifier` | `string` | 否 | 规范局部标识符或外部本体 URI（如 `CHEBI:...`, `local:...`）。 |
| `predicate.id` | `string` | 是 | 必须取自 `references/predicate_vocabulary.json` 中的受控谓词键名（如 `increases`、`outperforms`、`fails_under`、`achieves_metric`、`is_unreported_for`）。 |
| `predicate.uri` | `string` | 是 | 受控谓词对应的标准 URI（导出器可按 `predicate.id` 自动补全校验）。 |
| `predicate.polarity` | `string` | 是 | `positive` / `negative` / `neutral`。 |
| `predicate.direction` | `string` | 是 | `forward`（`subject -> object`）或 `symmetric`。严禁颠倒施受方向！ |
| `predicate.surface_form` | `string` | 否 | 原文中对应的自然语言动词短语。 |
| `object.label` | `string` | 是 | 受事客体、对比基线或被测指标名称。 |
| `object.entity_type` | `string` | 是 | 受控实体类型。 |
| `object.quantification` | `object \| null` | 否 | 定量效应/测量值，含 `operator`（`=`, `>=`, `<=`, `~`, `range`）、`value`、`min_value`、`max_value`、`unit`、`raw_text`。断言中出现的数值必须与原文证据完全一致。 |
| `conditions_and_scope` | `object` | **是** | **必填防泛化结构**：`scope_type`（`conditional` / `domain_bounded` / `unrestricted_in_source`）、`conditions`（条件列表，如电压、温度、数据集、样本量）、`material_or_domain`（材料/研究体系）、`limitations`（失效边界或局限）。若原文确未限定范围，必须显式设 `scope_type="unrestricted_in_source"` 并说明，绝不静默丢弃前提。 |

### 2.3 `Provenance` 子图字段

| 字段名 | 类型 | 必填 | 约束与使用边界 |
|---|---|---|---|
| `evidence_type` | `string` | 是 | `direct_evidence`（本文直接实验/观测）、`indirect_inference`（作者基于现象的机理推论）、`cited_claim`（转述参考文献）、`cross_modal_table_figure`（跨正文与图表联合证据）、`insufficient_or_unreported`（材料缺失或未报告）。 |
| `confidence` | `string` | 是 | `high` / `medium` / `low` / `unverifiable`。 |
| `confidence_score` | `number` | 否 | `0.0`–`1.0` 参考区间值。 |
| `confidence_rationale` | `string` | 是 | **可复现的置信度判定依据**（说明证据是直接测量表值、多处印证，还是单句定性推论或图表转曲残缺）。 |
| `extraction_method` | `string` | 是 | 记录抽取方式（如 `passage_grounded_atomic_decomposition`）。 |
| `evidence_bindings` | `array<object>` | 是 | 至少 1 条证据绑定（`insufficient_or_unreported` 时记录检索过的范围与缺失位置）。每条含：`evidence_id`、`passage_id`、`sentence_ids`、`evidence_quote`（**原文最小充分精确引文**）、`locator`（含 `source_file`、`locator_type` 及真实 `pdf_page`/`printed_page`/`paragraph_id`/`line_range`/`section`/`figure_or_table`）。 |
| `attributed_source` | `object` | 是 | 溯源文献元数据（`source_id`, `doi`, `title`, `authors`, `year`, `version`）；若 `evidence_type == "cited_claim"`，必须在 `cited_work_reference` 中指明被引用文献标记（如 `"[14] Prahlad et al., 2008"`），防止把前人结果误算作本文实验成果！ |

---

## 3. 核心质量判据（`validate_nanopubs.py` 自动化执行）

1. **原子粒度判据（拆得细）**
   - 单条 `statement` 不得超过长度阈值，不得包含多个句号分隔的独立句子；
   - 若原句含有并列多指标结论（如“速度达到 75 mm/s，且在 4 kV 下功耗低于 50 mW”）或因果+转折复合结论（如“湿度升高增强水膜导电性，但在 >85% RH 时导致击穿失效”），**必须拆分为 2 条及以上独立 Nanopublication**，各自绑定对应的最小子句或共享原句。
2. **最小充分证据判据（对得上）**
   - `evidence_quote` 必须在 `source_passages.json` 对应 `passage_id` 原文中可经空白/连字符归一化后精确命中子串；
   - 单条 `evidence_quote` 应仅截取支撑该断言的最小充分句/子句（超过 120 英文词或 550 字符整段照搬将触发 `OVERLONG_EVIDENCE_SPAN` 告警）；
   - `statement` 和 `quantification` 中出现的数值必须全部在绑定证据原文中可查，杜绝幻觉数字或单位换算未注明。
3. **来源定位真实性判据（追得回）**
   - `locator` 类型必须与输入材料真实形态一致：PDF 必须给出真实物理 `pdf_page`；JATS XML 给出 `paragraph_id` 与 `section`；纯 Markdown/TXT 给出 `section` + `line_range`，**严禁对无页码文本捏造 `pdf_page`**。
4. **去重与冲突检测规则**
   - **去重**：当两条断言的归一化 `(subject.label, predicate.id, object.label, quantification, conditions)` 完全一致时，合并其 `evidence_bindings` 到同一 Nanopublication（多处证据共同支撑同一断言），避免冗余计数；
   - **冲突检测**：当相同 `(subject, object)` 在重叠 `conditions_and_scope` 下出现 `predicate_vocabulary.json` 定义的 `conflicts_with` 谓词或相反 `polarity` 时，校验器自动标记 `ASSERTION_CONFLICT`，区分“原文展示不同条件对比（需补齐 `conditions_and_scope`）”与“材料真实学术争议（应设 `epistemic_status="conflicting_evidence"`）”。
