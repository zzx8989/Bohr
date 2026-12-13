---
name: nanopublication-builder
description: >-
  Decompose scientific paper claims into atomic, provenance-bound W3C
  Nanopublications (Head, Assertion, Provenance, PublicationInfo) with
  Trusty-style SHA-256 content-addressable URIs. Indexes source passages with
  authentic page/section/JATS locators, compiles compact claims_pack.json into
  full 4-subgraph Nanopublications with character-level evidence offsets and
  controlled predicate resolution, audits atomicity, evidence minimality,
  cited-vs-direct stratification, and numeric fidelity, exports canonical-quad
  JSON-LD, RDF TriG, and W3C N-Quads, and assembles Harbor result.json.
---

# 科研论文 Nanopublication 构建与溯源审计 Skill（`nanopublication-builder`）

本 Skill 用于将真实科研论文结论拆解为**拆得细、对得上、追得回、读得懂**的 W3C Nanopublication 知识单元（`Head` / `Assertion` / `Provenance` / `PublicationInfo`），通过紧凑语义打包器自动生成带 **Trusty 内容哈希 URI** 与原文字符级偏移量（`char_span`）的标准化四子图，并基于统一规范四元组数据集（canonical quad SSOT）导出可直接机读的 **JSON-LD 1.1、RDF 1.1 TriG 与 W3C N-Quads**。

## 1. 适用范围与触发条件

当遇到以下任意任务时启用本 Skill：
- 在 Harbor 评测环境中运行 `阅读14｜微型出版物（Nanopublication）`（读取 `/input/case.json`、`task.md` 与论文原文，输出至 `/app/output/`）；
- 需要把科研文献长段结论拆分为单命题、可独立判定真假的原子断言，并保留成立条件与限定范围；
- 需要核查已有断言是否存在“整段塞入单一字段”“主体混淆”“谓词关系/方向错误”“引文证据过宽或转述误标直接证据”，或需要导出标准 JSON-LD / TriG / N-Quads 序列化。

## 2. 依赖与路径约定

- **Python 环境**：Python 3.9+（核心切分、Pack 编译、四维审计、JSON-LD/TriG/N-Quads 导出与结果组装脚本**仅使用 Python 标准库**，零第三方 `pip` 依赖；若容器已预装 `fitz`/`pypdf` 或 `rdflib` 会自动调用增强 PDF 解析与 RDF 语义等价校验）。
- **路径规则与极速预算铁律（Harbor 64 请求 / 900 秒限制）**：
  - 设 `<SKILL_DIR>` 为当前读取到本 `SKILL.md` 所在的真实目录（可能位于 `/skills/weekly-skill`、`/app/submission` 或 `.dsh/skills/nanopopulation-builder` 等）。
  - **输入发现与防污染**：读取 `/input/case.json`、`task.md`（可能在 `/input/task.md` 或当前工作目录 `task.md`）并列举 `/input/` 定位真实目标论文文件 `<target_paper>`；**严禁**把 `task.md` 或 `case.json` 当作论文输入传给 `--input`。
  - **来源真值独立**：始终以原论文正文抽取的 `source_document` 元数据为事实真值；通过 `--case-json /input/case.json` 传入案例配置，脚本只做比对并记录冲突到 `document_boundaries`，**绝不会**用 `case.json` 的标签覆盖论文作者或 DOI。
  - **零冗余直跑原则（适配 64 请求预算）**：全部常用命令参数、23 谓词/11 实体/5 证据类型词表与紧凑 `claims_pack.json` 规范均已完整内联在下方（`apply_nanopub_pack.py` 与 `validate_nanopubs.py` 内置默认词表路径），**默认读完输入材料后直接执行步骤 1–4，无需预先遍历目录或读取源码**；仅当遇到罕见参数报错或未覆盖异常需要排障时，再按需查阅 `<SKILL_DIR>/references/nanopub_field_dictionary.md` 或运行 `--help`。严禁把 `task.md` 或 `case.json` 元数据当作原论文事实。
  - **有界重试与早停兜底**：步骤 3 修正最多迭代 **2 轮**；若输入被阻塞（空/扫描无文本层/缺 PDF 解析库）或 2 轮后仍有错误，直接执行步骤 4（缺省步传 `--status failed` 或由 `build_result_json.py` 自动判定诚实 `partial`/`failed`）落盘 `/app/output/result.json` 后结束。
  - **通过即停机（STOP IMMEDIATELY）**：一旦步骤 1–4 完成且 `/app/output/result.json` 已落盘，**严禁再自行编写 `verify_outputs.py`、`polish_report.py`、`make_overrides.py` 或 `RUN_NOTES.md` 等额外脚本**，立即输出简明结果总结结束任务！

## 3. 标准执行流程（4-Step Fast Pack Closed-Loop Workflow）

### 步骤 1：切分可寻址原文段落并识别高价值断言句
读取 `/input/case.json` 与 `task.md` 定位真实论文 `<target_paper>` 后直接运行：
```bash
python -B "<SKILL_DIR>/scripts/prepare_source_passages.py" \
  --input /input/<target_paper> \
  --case-json /input/case.json \
  --out /app/work/source_passages.json \
  --out-md /app/work/source_passages.md
```
查看 `/app/work/source_passages.md`：核对元数据、高价值候选断言句及物理页码/JATS/行号定位。若退出码非 `0` 或 `passages` 为空（无文字层扫描件、加密 PDF 或缺依赖），立即跳过步骤 2–3，直接运行：
```bash
python -B "<SKILL_DIR>/scripts/build_result_json.py" \
  --case-json /input/case.json \
  --passages /app/work/source_passages.json \
  --status failed \
  --out /app/output/result.json
```
并结束任务。

### 步骤 2：编写精简 `claims_pack.json` 并一键编译为 W3C 四子图 `nanopubs.json`
编写紧凑的 `/app/work/claims_pack.json`（每条仅需核心语义字段；`head`、`pubinfo`、`attributed_source`、规范谓词 URI、真实 `locator`、`sentence_ids`、字符偏移 `char_span` 与 Trusty 内容指纹 URI 全部由脚本确定性自动填充）：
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
      "scope_type": "conditional",
      "conditions": ["dry concrete substrate", "3000 V DC excitation"],
      "domain": "electroadhesion wall-climbing robotics",
      "limitations": "Measured under static dry indoor conditions.",
      "epistemic_status": "asserted",
      "evidence_type": "direct_evidence",
      "confidence": "high",
      "rationale": "Direct quantitative measurement stated verbatim in Table 1.",
      "passage_id": "PAS-0012",
      "quote": "The pad generates 20 N shear force on dry concrete at 3000 V.",
      "cited_work_reference": null
    }
  ],
  "unresolved": [
    {
      "item_id": "UNRES-0001",
      "topic_or_question": "dynamic turning force model",
      "status": "unreported_in_source",
      "reason": "Not reported in the text layer of the source document.",
      "checked_passage_ids": ["PAS-0010", "PAS-0011"],
      "manual_takeover_hint": "Check supplementary material or contact authors."
    }
  ]
}
```
**完整受控词表与必填字段规范（内联真值，严禁猜造）**：
- **全部 23 个受控 `predicate`**：`increases`、`decreases`、`outperforms`、`underperforms`、`performs_comparably_to`、`causes`、`inhibits`、`promotes`、`correlates_with`、`inversely_correlates_with`、`has_no_significant_effect_on`、`is_independent_of`、`depends_on`、`requires_condition`、`fails_under`、`operates_reliably_under`、`achieves_metric`、`has_parameter`、`consists_of`、`measures`、`approximates`、`deviates_from`、`is_unreported_for`（未知谓词将直接编译报错，不会静默降级）。
- **全部 11 个受控 `entity_type`**（`subject_type` / `object_type`）：`material_or_chemical`、`system_or_device`、`method_or_algorithm`、`parameter_or_variable`、`performance_metric`、`phenomenon_or_process`、`condition_or_regime`、`dataset_or_benchmark`、`biological_entity`、`theoretical_model`、`finding_or_claim`。
- **全部 5 个必填 `evidence_type`**：`direct_evidence`（本文直接实验/推导）、`indirect_inference`（间接机制推论）、`cited_claim`（转述他人文献，**必须同时填 `cited_work_reference`**，如 `"Prahlad et al. (2008)"` 或 `"[14]"`，且严禁标为 `direct_evidence`）、`cross_modal_table_figure`、`insufficient_or_unreported`。
- **`epistemic_status`**：`asserted` | `hypothesized` | `cited_prior_work` | `insufficient_evidence` | `conflicting_evidence`。
- **`scope_type`**：`conditional` | `domain_bounded` | `unrestricted_in_source`。
- **`confidence`**：`high` | `medium` | `low` | `unverifiable`（`rationale` 需 ≥ 12 字符）。

运行编译脚本生成完整四子图 `/app/output/nanopubs.json`：
```bash
python -B "<SKILL_DIR>/scripts/apply_nanopub_pack.py" \
  --passages /app/work/source_passages.json \
  --pack /app/work/claims_pack.json \
  --out /app/output/nanopubs.json
```
若返回非零退出码（`compile_errors`），按输出的错误码修正 `claims_pack.json` 中未知谓词、`evidence_type` 或 `entity_type` 后重跑。

### 步骤 3：四维度确定性质量审计与有界修正（最多 2 轮）
```bash
python -B "<SKILL_DIR>/scripts/validate_nanopubs.py" \
  --nanopubs /app/output/nanopubs.json \
  --passages /app/work/source_passages.json \
  --out-json /app/work/nanopub_audit.json \
  --out-md /app/output/nanopub_audit.md \
  --strict
```
若返回非零退出码（`error_count > 0`：如模糊主语、多句/复合句未拆分、引文失配、数值未落入绑定 `evidence_quote`、`char_span` 失配或 `cited_claim` 缺 `cited_work_reference`），按 `nanopub_audit.md` 修改 `claims_pack.json` 重跑步骤 2–3（**最多 2 轮**）；同时核查 `EVIDENCE_QUOTE_TOO_BROAD` 与 `CITATION_MARKER_IN_DIRECT_EVIDENCE` 警告。若 2 轮后仍有未清错误，直接进入步骤 4 如实落盘 `partial` 结果。

### 步骤 4：导出规范四元组 JSON-LD / TriG / N-Quads 并组装 Harbor `result.json`
```bash
python -B "<SKILL_DIR>/scripts/export_nanopubs.py" \
  --nanopubs /app/output/nanopubs.json \
  --out-jsonld /app/output/nanopubs.jsonld \
  --out-trig /app/output/nanopubs.trig \
  --out-nq /app/output/nanopubs.nq \
  --out-md /app/output/nanopubs_report.md \
  --out-summary /app/work/export_summary.json

python -B "<SKILL_DIR>/scripts/build_result_json.py" \
  --case-json /input/case.json \
  --passages /app/work/source_passages.json \
  --nanopubs /app/output/nanopubs.json \
  --audit /app/work/nanopub_audit.json \
  --export-summary /app/work/export_summary.json \
  --jsonld /app/output/nanopubs.jsonld \
  --trig /app/output/nanopubs.trig \
  --nq /app/output/nanopubs.nq \
  --report-md /app/output/nanopubs_report.md \
  --out /app/output/result.json
```
若 `build_result_json.py` 输出显示 `unmapped_contract_fields` 非空（即 `case.json` 的 `output_contract` 要求了额外自定义字段），可将真实计算出的自定义字段写入 `/app/work/overrides.json` 并加 `--overrides-json /app/work/overrides.json` 重跑最后一条命令；若无法真实产出则保留诚实的 `status="partial"`。

## 4. 异常处理与边界策略

| 异常情形 | 处理方式 |
|---|---|
| **无文字层扫描页 / PDF 加密 / 缺库** | `prepare_source_passages.py` 记录 `document_boundaries`（半数以上或全篇无文本升级 `high`），`build_result_json.py` 自动诚实置 `status="partial"` 或 `"failed"`。 |
| **case.json 与论文元数据冲突** | 保留论文真实元数据，`document_boundaries` 记录 `case_vs_source_metadata_conflict`，严禁篡改论文来源。 |
| **证据位于图片/补充材料而正文无数值** | 放入 `unresolved` 标为 `unreported_in_source`，提示图表定位，绝不猜填图片数值。 |
| **引文含他人引用但被误标直接证据** | 设为 `evidence_type="cited_claim"`、`epistemic_status="cited_prior_work"` 并填写 `cited_work_reference`。 |
| **同源重复命题或条件冲突** | `apply_nanopub_pack.py` 在兼容 `epistemic_status`/`evidence_type`/`limitations` 下合并重复命题证据并重算 `trusty_hash`；不同条件的相反结论在 `conditions_and_scope` 明确隔离。 |

## 5. 最小调用示例与 20 条可复用断言样例（Example Only）

详见 `<SKILL_DIR>/examples/nanopub_20_assertions_showcase/README.md`。
