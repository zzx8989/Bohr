---
name: nanopublication-builder
description: >-
  Decompose scientific paper claims into atomic, provenance-bound W3C
  Nanopublications (Head, Assertion, Provenance, PublicationInfo). Indexes
  source passages with authentic page/section/JATS locators, enforces a
  controlled predicate vocabulary, verifies verbatim minimum-sufficient
  evidence quotes and condition preservation, catches paragraph-stuffing and
  fabricated claims, exports machine-parseable JSON-LD and RDF TriG, and
  assembles Harbor-compliant result.json.
---

# 科研论文 Nanopublication 构建与溯源审计 Skill（`nanopublication-builder`）

本 Skill 用于将真实科研论文结论拆解为**拆得细、对得上、追得回、读得懂**的 W3C Nanopublication 知识单元（`Head` / `Assertion` / `Provenance` / `PublicationInfo`），为每条原子断言绑定最小充分原文引文与精确位置锚点，保留成立条件与限定范围，并导出可被下游知识图谱或三元组库直接解析的标准 JSON-LD 与 RDF TriG 文件。

## 1. 适用范围与触发条件

当遇到以下任意任务时启用本 Skill：
- 在 Harbor 评测环境中运行 `阅读14｜微型出版物（Nanopublication）`（读取 `/input/case.json`、`task.md` 与论文原文，输出至 `/app/output/`）；
- 需要把科研文献长段结论拆分为单命题、可独立判定真假的原子断言，并保留成立条件与限定范围；
- 需要核查已有断言是否存在“整段塞入单一字段”“主体混淆”“谓词关系/方向错误”“引文证据缺失或与断言冲突”，或需要导出标准 JSON-LD / TriG 序列化。

## 2. 输入与输出规范

### 输入
- **Harbor 环境**：`/input/case.json`、`task.md` 及 `/input/`（或 `/app/work/`）下的论文材料（支持 `.pdf`、JATS `.xml`、`.json`、`.md`、`.txt`）。
- **本地模式**：用户指定的本地论文路径及可选元数据 JSON。

### 输出（Harbor 环境写入 `/app/output/`；本地模式写入指定输出目录）
1. **`nanopubs.json`**：符合 `<SKILL_DIR>/references/nanopub_field_dictionary.md` 的结构化 Nanopublication 集合（含 `unresolved_or_rejected_claims` 未报告/拒答清单）。
2. **`nanopubs.jsonld`**：含标准 `@context` 与 `@graph` 四命名子图的 JSON-LD 1.1 导出文件（自动通过 `json.loads` 回读校验）。
3. **`nanopubs.trig`**：标准 W3C RDF 1.1 TriG 导出文件（自动通过前缀声明与括号/命名图语法校验）。
4. **`nanopubs_report.md` & `nanopub_audit.md`**：人类可核验的断言—证据—位置对照表与四维度质量审计报告。
5. **`result.json`**（Harbor 契约必需）：保留 `/input/case.json` 全部 `output_contract` 字段和 `case_id`，写入诚实状态（`completed` / `partial` / `failed`）、`reading_result`、`evidence_and_boundaries`、`uncertainty` 与 `artifacts`。

## 3. 依赖与路径约定

- **Python 环境**：Python 3.9+（核心切分、审计、JSON-LD/TriG 导出与结果组装脚本**仅使用 Python 标准库**，零第三方 `pip` 依赖；仅当输入为 `.pdf` 时自适应调用环境预装 `fitz` 或 `pypdf`，若无文本层则诚实记录边界）。
- **路径规则**：设 `<SKILL_DIR>` 为当前读取到本 `SKILL.md` 所在的真实目录（可能位于 `/skills/weekly-skill`、`/app/submission` 或 `.dsh/skills/nanopublication-builder`），**禁止先通读 `.py` 源码实现**——直接按下方 4 条命令执行，可节省大量请求轮数与 Token。

## 4. 标准执行流程（4-Step Fast Closed-Loop Workflow）

> **核心铁律与预算保护（Harbor 64 请求 / 900 秒限制）**：
> 1. 每条断言只表达一个可独立核验的科学命题；必须保留前提/实验条件；每条 `evidence_quote` 必须真实存在于对应 `passage_id` 原文中；无真实 PDF 页码时绝不伪造页码。
> 2. **长文早存盘策略**：若论文较长，先从摘要、方法与核心结果提取高价值 Nanopublication（建议用短 Python 脚本从骨架批量映射生成 `nanopubs.json` 以免 JSON 笔误），尽早走通步骤 3–4 生成 `nanopubs.jsonld`/`nanopubs.trig`/`result.json`，再视剩余步数增量补充其余章节断言。

### 步骤 1：读取契约并切分可寻址原文段落
1. 读取 `/input/case.json` 与 `task.md`，并阅读 `<SKILL_DIR>/references/nanopub_field_dictionary.md` 与 `<SKILL_DIR>/references/predicate_vocabulary.json`。
2. 运行段落索引脚本生成 `/app/work/source_passages.json`：
```bash
python "<SKILL_DIR>/scripts/prepare_source_passages.py" \
  --input /input/<target_paper> \
  --meta-json /input/case.json \
  --out /app/work/source_passages.json \
  --out-md /app/work/source_passages.md
```
检查提取出的 `passages`、`candidate_claims` 以及物理页码/JATS `paragraph_id` 是否完整（如遇无文字层扫描件或加密 PDF，立即记录预警）。

### 步骤 2：原子断言拆解与证据绑定（写入 `/app/output/nanopubs.json`）
参照 `<SKILL_DIR>/templates/nanopub_template.json` 与 `predicate_vocabulary.json` 编写 `/app/output/nanopubs.json`：
- **拆得细**：拆分并列/因果复合句为单命题断言，拒绝将多句摘要塞进同一 `statement`，拒绝使用 `it`/`this method` 等模糊主语；
- **留条件**：将电压、温度、基材、数据集、样本量或对比基线写入 `conditions_and_scope`，避免把局部条件结论扩写为无条件普适真理；
- **对得上**：绑定最小充分 `evidence_quote`（从 `source_passages.json` 原样复制）、准确 `passage_id` 与 `locator`，并诚实区分 `direct_evidence`、`indirect_inference` 与 `cited_claim`（转述他人研究）；
- **标边界**：原文未报告、证据跨图无法读数或与任务要求冲突的命题，放入 `unresolved_or_rejected_claims`。

### 步骤 3：四维度质量审计（拦截错误并迭代修正）
运行 `<SKILL_DIR>/scripts/validate_nanopubs.py`（默认严格校验；若存在错误则修正后重跑）：
```bash
python "<SKILL_DIR>/scripts/validate_nanopubs.py" \
  --nanopubs /app/output/nanopubs.json \
  --passages /app/work/source_passages.json \
  --vocab "<SKILL_DIR>/references/predicate_vocabulary.json" \
  --out-json /app/work/nanopub_audit.json \
  --out-md /app/output/nanopub_audit.md \
  --strict
```
确认 `error_count == 0`：无模糊主语、无越界复合句、无词表外谓词、无编造数值/引文失配、无同源重复或未处理冲突。

### 步骤 4：导出 JSON-LD / RDF TriG 并组装 `result.json`
1. 执行标准化导出与机器回读自检：
```bash
python "<SKILL_DIR>/scripts/export_nanopubs.py" \
  --nanopubs /app/output/nanopubs.json \
  --out-jsonld /app/output/nanopubs.jsonld \
  --out-trig /app/output/nanopubs.trig \
  --out-md /app/output/nanopubs_report.md
```
2. 组装 Harbor 合规 `/app/output/result.json`：
```bash
python "<SKILL_DIR>/scripts/build_result_json.py" \
  --case-json /input/case.json \
  --passages /app/work/source_passages.json \
  --nanopubs /app/output/nanopubs.json \
  --audit /app/work/nanopub_audit.json \
  --jsonld /app/output/nanopubs.jsonld \
  --trig /app/output/nanopubs.trig \
  --report-md /app/output/nanopubs_report.md \
  --out /app/output/result.json
```

## 5. 异常处理与边界策略

| 异常情形 | 处理方式 |
|---|---|
| **无文字层扫描页 / PDF 加密** | `prepare_source_passages.py` 诚实记录 `warnings`，将无法抽取的页面标明需视觉/人工接管，`result.json` 状态设为 `partial` 或 `failed`。 |
| **证据位于图片/补充材料而正文无数值** | 在 `unresolved_or_rejected_claims` 标为 `unreported_in_text_layer` 并提示可查图表位置，绝不猜测图片数值。 |
| **断言与原文或邻段结论冲突** | 在 `validate_nanopubs.py` 中自动报出冲突警告；若原文在两个不同条件得出相反现象，需在 `conditions_and_scope` 明确隔离各自条件。 |
| **自然语言谓词未命中受控词表** | 审计脚本自动给出 `suggest_predicate` 映射建议，修正为标准 URI 谓词后再导出 TriG/JSON-LD。 |

## 6. 最小调用示例与 20 条可复用断言样例（Example Only）

详见 `<SKILL_DIR>/examples/nanopub_20_assertions_showcase/README.md`。
