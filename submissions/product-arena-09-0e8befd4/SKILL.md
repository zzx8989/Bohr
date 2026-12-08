---
name: nanopublication-builder
description: >-
  Decompose scientific paper claims into atomic, provenance-bound W3C
  Nanopublications (Head, Assertion, Provenance, PublicationInfo) with
  Trusty-style SHA-256 content-addressable URIs. Indexes source passages with
  authentic page/section/JATS locators, compiles compact claims_pack.json into
  full 4-subgraph Nanopublications with character-level evidence offsets and
  controlled predicate resolution, audits atomicity, evidence minimality,
  cited-vs-direct stratification, and numeric fidelity, exports roundtrip-checked
  JSON-LD, RDF TriG, and W3C N-Quads, and assembles Harbor result.json.
---

# 科研论文 Nanopublication 构建与溯源审计 Skill（`nanopublication-builder`）

本 Skill 用于将真实科研论文结论拆解为**拆得细、对得上、追得回、读得懂**的 W3C Nanopublication 知识单元（`Head` / `Assertion` / `Provenance` / `PublicationInfo`），通过紧凑语义打包器自动生成带 **Trusty 内容哈希 URI** 与原文字符级偏移量（`char_span`）的标准化四子图，并导出可直接被下游三元组库/程序零清洗解析的 **JSON-LD 1.1、RDF 1.1 TriG 与 W3C N-Quads**。

## 1. 适用范围与触发条件

当遇到以下任意任务时启用本 Skill：
- 在 Harbor 评测环境中运行 `阅读14｜微型出版物（Nanopublication）`（读取 `/input/case.json`、`task.md` 与论文原文，输出至 `/app/output/`）；
- 需要把科研文献长段结论拆分为单命题、可独立判定真假的原子断言，并保留成立条件与限定范围；
- 需要核查已有断言是否存在“整段塞入单一字段”“主体混淆”“谓词关系/方向错误”“引文证据过宽或转述误标直接证据”，或需要导出标准 JSON-LD / TriG / N-Quads 序列化。

## 2. 依赖与路径约定

- **Python 环境**：Python 3.9+（核心切分、Pack 编译、四维审计、JSON-LD/TriG/N-Quads 导出与结果组装脚本**仅使用 Python 标准库**，零第三方 `pip` 依赖；若容器已预装 `fitz`/`pypdf` 或 `rdflib` 会自动调用增强解析与 RDF 往返校验）。
- **路径规则与极速预算铁律（Harbor 64 请求 / 900 秒限制）**：
  - 设 `<SKILL_DIR>` 为当前读取到本 `SKILL.md` 所在的真实目录（可能位于 `/skills/weekly-skill`、`/app/submission` 或 `.dsh/skills/nanopublication-builder`）。
  - **Task-First 优先**：始终优先满足 `/input/case.json` 与 `/input/task.md` 的显式抽取重点、限定范围与 `output_contract` 字段；若 `case.json` 元数据与原论文正文冲突，如实记入 `unresolved` 或 `source_document`，严禁篡改原论文事实。
  - **严禁探索 Skill 目录与冗余查源码**：禁止列举 `<SKILL_DIR>` 目录、禁止读取 `references/`、`templates/`、`examples/`、`.py` 源码或运行 `--help`——全部命令参数、受控枚举与紧凑 `claims_pack.json` 规范已 100% 内联在下方，读完输入材料后直接跑步骤 1！
  - **通过即停机（STOP IMMEDIATELY）**：一旦步骤 1–4 全部退出码为 `0`（`validate_nanopubs.py --strict` 通过、`export_nanopubs.py` 通过、`result.json` 已落盘），**严禁再自行编写 `verify_outputs.py`、`polish_report.py`、`make_overrides.py` 或 `RUN_NOTES.md` 等额外脚本**，立即输出简明结果总结结束任务！
  - **早存盘策略**：长文先提取摘要、方法与核心结果的高价值断言跑通步骤 1–4 落盘 `/app/output/result.json` 与全套导出文件，再视剩余轮数增量扩展。

## 3. 标准执行流程（4-Step Fast Pack Closed-Loop Workflow）

### 步骤 1：切分可寻址原文段落并识别高价值断言句
读取 `/input/case.json` 与 `/input/task.md` 后直接运行：
```bash
python -B "<SKILL_DIR>/scripts/prepare_source_passages.py" \
  --input /input/<target_paper> \
  --meta-json /input/case.json \
  --out /app/work/source_passages.json \
  --out-md /app/work/source_passages.md
```
查看 `/app/work/source_passages.md`：核对元数据、高价值候选断言句及物理页码/JATS 定位（若为扫描无文本层或加密 PDF，立即在边界项中诚实记录）。

### 步骤 2：编写精简 `claims_pack.json` 并一键编译为 W3C 四子图 `nanopubs.json`
编写紧凑的 `/app/work/claims_pack.json`（每条仅需核心语义字段；`head`、`pubinfo`、`attributed_source`、规范谓词 URI、真实 `locator`、`sentence_ids`、字符偏移 `char_span` 与 Trusty 内容指纹 URI 全部由脚本确定性自动填充，可节省 ~70% 输出 Token）：
```json
{
  "claims": [
    {
      "id": "NP-0001",
      "statement": "The flexible copper-Kapton electroadhesive pad achieves a 20 N shear adhesion force on dry concrete at 3000 V DC.",
      "subject": "flexible copper-Kapton electroadhesive pad",
      "subject_type": "system_or_device",
      "predicate": "achieves_metric",
      "object": "shear adhesion force of 20 N",
      "object_type": "performance_metric",
      "quant": {"operator": "=", "value": 20, "unit": "N", "raw_text": "20 N"},
      "conditions": ["dry concrete substrate", "3000 V DC excitation"],
      "domain": "electroadhesion wall-climbing robotics",
      "limitations": "Measured under static dry indoor conditions.",
      "evidence_type": "direct_evidence",
      "confidence": "high",
      "rationale": "Direct quantitative measurement stated verbatim in Table 1.",
      "passage_id": "PAS-0012",
      "quote": "The pad generates 20 N shear force on dry concrete at 3000 V."
    }
  ],
  "unresolved": [
    {
      "topic": "dynamic turning force model",
      "status": "unreported",
      "reason": "Not reported in the text layer of the source document.",
      "passage_ids": []
    }
  ]
}
```
常用受控 `predicate`（支持自然语言别名自动映射）：`increases`、`decreases`、`outperforms`、`underperforms`、`performs_comparably_to`、`causes`、`inhibits`、`promotes`、`correlates_with`、`inversely_correlates_with`、`has_no_significant_effect_on`、`achieves_metric`、`depends_on`、`requires_condition`、`exhibits_property`、`is_composed_of`、`is_limited_by`。
允许的 `evidence_type`：`direct_evidence`（本文直接实验/推导）、`indirect_inference`（间接机制推论）、`cited_claim`（转述他人文献，**严禁标为 `direct_evidence`**）、`cross_modal_table_figure`、`insufficient_or_unreported`。

运行编译脚本生成完整四子图 `/app/output/nanopubs.json`：
```bash
python -B "<SKILL_DIR>/scripts/apply_nanopub_pack.py" \
  --passages /app/work/source_passages.json \
  --vocab "<SKILL_DIR>/references/predicate_vocabulary.json" \
  --pack /app/work/claims_pack.json \
  --out /app/output/nanopubs.json
```

### 步骤 3：四维度确定性质量审计与迭代修正
```bash
python -B "<SKILL_DIR>/scripts/validate_nanopubs.py" \
  --nanopubs /app/output/nanopubs.json \
  --passages /app/work/source_passages.json \
  --vocab "<SKILL_DIR>/references/predicate_vocabulary.json" \
  --out-json /app/work/nanopub_audit.json \
  --out-md /app/output/nanopub_audit.md \
  --strict
```
若返回非零退出码（存在 `error_count > 0`：如模糊主语、未拆复合句、引文失配、数值篡改或伪造页码），按 `nanopub_audit.md` 修改 `claims_pack.json` 重跑步骤 2–3 直至 `error_count == 0`；同时核查 `EVIDENCE_QUOTE_TOO_BROAD`（引文过宽）与 `CITATION_MARKER_IN_DIRECT_EVIDENCE`（转述误标直接证据）提示。

### 步骤 4：导出 JSON-LD / TriG / N-Quads 并组装 Harbor `result.json`
```bash
python -B "<SKILL_DIR>/scripts/export_nanopubs.py" \
  --nanopubs /app/output/nanopubs.json \
  --out-jsonld /app/output/nanopubs.jsonld \
  --out-trig /app/output/nanopubs.trig \
  --out-nq /app/output/nanopubs.nq \
  --out-md /app/output/nanopubs_report.md

python -B "<SKILL_DIR>/scripts/build_result_json.py" \
  --case-json /input/case.json \
  --passages /app/work/source_passages.json \
  --nanopubs /app/output/nanopubs.json \
  --audit /app/work/nanopub_audit.json \
  --jsonld /app/output/nanopubs.jsonld \
  --trig /app/output/nanopubs.trig \
  --nq /app/output/nanopubs.nq \
  --report-md /app/output/nanopubs_report.md \
  --out /app/output/result.json
```

## 4. 异常处理与边界策略

| 异常情形 | 处理方式 |
|---|---|
| **无文字层扫描页 / PDF 加密** | `prepare_source_passages.py` 记录 `document_boundaries`，`build_result_json.py` 自动诚实置 `status="partial"` 或 `"failed"`。 |
| **证据位于图片/补充材料而正文无数值** | 放入 `unresolved` 标为 `unreported`，提示图表定位，绝不猜填图片数值。 |
| **引文含他人引用但被误标直接证据** | `validate_nanopubs.py` 检出 `CITATION_MARKER_IN_DIRECT_EVIDENCE`，应改为 `evidence_type="cited_claim"` 与 `epistemic_status="cited_prior_work"`。 |
| **同源重复命题或条件冲突** | `apply_nanopub_pack.py` 按 Trusty 内容哈希自动合并重复命题证据；不同条件的相反结论在 `conditions_and_scope` 明确隔离。 |

## 5. 最小调用示例与 20 条可复用断言样例（Example Only）

详见 `<SKILL_DIR>/examples/nanopub_20_assertions_showcase/README.md`。
