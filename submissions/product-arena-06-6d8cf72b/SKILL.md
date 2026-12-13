---
name: structured-literature-notes
description: >-
  Generate section-aligned, provenance-anchored, comparable literature notes
  from research papers (PDF, JATS XML, LaTeX, JSON, Markdown). Extracts native
  section hierarchy and valid anchors (P-xxxx, SEC-xxx, FIG-xxx, TAB-xxx) with
  pypdf 6.x column-collision repair, compiles compact notes packs into verified
  paper cards, Claim-Precondition-Boundary matrices, native-order section chains,
  searchable JSONL knowledge units, task-specific Q&A answers, and comparable CSV
  cards, and builds Harbor result.json in a fast 3-step closed loop.
---

# 文献总结与结构化笔记 Skill（`structured-literature-notes`）

本 Skill 用于将真实科研论文转化为**对得上、留得住、找得回、用得上**的结构化阅读笔记：严格遵循原论文自身章节骨架与论证顺序，用**结论—成立前提—失效边界对照矩阵**锁住让结论成立的条件，为每条笔记绑定细粒度可回查锚点并核验全部定量数值、单位与比较符极性，同时导出可直接用于多篇横向比较的 Markdown 卡片、CSV 对比表、JSONL 可检索知识点库与 Harbor `result.json`。

## 1. 适用范围、Task-First 优先级与触发条件

- **应触发**：运行 `阅读10｜文献总结与结构化笔记`，或需要将科研论文整理为横向可比论文卡片、原序章节论证总结、结论前提矩阵、有依据的科研问答与可检索知识点库时。
- **Task-First 与输入隔离铁律**：
  1. 先读取 `/input/case.json` 与 `/input/task.md`，识别真实论文文件列表（**严禁**将 `task.md`、`case.json` 或 `<SKILL_DIR>/*` 说明文件当作论文喂给 `parse_paper_structure.py`）。
  2. 若 `/input/case.json` 或 `/input/task.md` 指定了特定问答清单（如 `answers` / `task_answers`）或额外 `output_contract` 字段，在 `notes_pack.json` 中填写 `task_answers`（每条绑定真实 `anchors`）及 `contract_overrides` 一律优先覆盖；若无法完成某契约字段，切勿填写占位字符串，`build_result_json.py` 会自动记录 `unfulfilled_contract_fields` 并将状态降级为 `partial`。
  3. 若输入包含多篇论文，逐篇运行 `parse_paper_structure.py` 生成多个骨架 JSON，并在步骤 3 传入 `--skeleton /app/work/skel1.json /app/work/skel2.json`，所有锚点与 `section_id` 显式带 `DOC1:` / `DOC2:` 前缀（如 `DOC1:P-0003`、`DOC2:SEC-001`）。

## 2. 依赖与执行纪律（严禁空转与源码通读）

- **Python 环境**：Python 3.9+（`notes_common.py`、`apply_notes_pack.py`、`audit_notes.py`、`render_notes.py`、`build_result_json.py` **零第三方依赖**；`parse_paper_structure.py` 处理 PDF 时自适应调用预装 `fitz`、`pypdf`（含 `tm[5]` 防串栏修复，并在 `fitz` 异常时安全回退）或 `pdftotext` CLI，亦原生支持 JATS XML（含 `.xml.txt`/`.nxml`）、LaTeX、JSON 与 Markdown）。
- **路径与防空转铁律（极其重要）**：
  1. 设 `<SKILL_DIR>` 为本 `SKILL.md` 所在的真实目录（如 `/skills/weekly-skill` 或 `/app/submission`）。
  2. **严禁通读 `<SKILL_DIR>/scripts/*.py`、`references/` 或 `examples/` 文件，也不要另写 `pypdf`/`fitz` 临时脚本重拆 PDF**——本文件已内联全部 CLI、紧凑 `notes_pack.json` 结构与异常回退命令。
  3. **最多 2 轮修订 & 通过即停机**：当步骤 3 返回 `error_count == 0`、`unfulfilled_contract_fields == []` 且 `/app/output/result.json` 已落盘后，**立即停止并输出简明交付摘要**；若对 `notes_pack.json` 修订 **2 轮** 后仍因缺页/未解析图表或契约缺失无法全绿，保留诚实 `partial`/`failed` 态 `result.json` 并立即停机，严禁循环消耗 64 轮预算。

## 3. 标准执行流程（Fast 3-Step Compact Pack Workflow）

> **预算保护策略（64 请求 / 900 秒 / 16,384 token 限制）**：只需编写紧凑语义包 `/app/work/notes_pack.json`，由 `apply_notes_pack.py` 确定性继承元数据、回填精确 `section_title` 与 `locator`、解析图表别名（如 `Table 1 -> TAB-001`）并组装结论前提矩阵。

### 步骤 1：抽取原论文骨架、有效锚点与前提/定量候选
锁定 `/input/` 下的真实论文文件后运行：
```bash
python -B "<SKILL_DIR>/scripts/parse_paper_structure.py" \
  --input /input/<target_paper> \
  --out /app/work/paper_skeleton.json \
  --out-md /app/work/paper_skeleton.md
```
- 若返回退出码 `1`（如加密/纯扫描无文字层 PDF、空文件或环境缺失全部 PDF 解析后端）：**直接执行第 5 节的失败落盘命令生成诚实 `status: "failed"` 的 `/app/output/result.json` 并立即停机**。
- 若返回退出码 `0`：阅读 `/app/work/paper_skeleton.md`，重点查看 **第 1 节原生章节表（`Core == Yes` 的全部 `SEC-xxx` 及原始顺序）**、**第 2 节图表索引（`FIG-xxx`/`TAB-xxx`）**、**第 3 节前提/局限候选**、**第 4 节定量候选**、**第 5 节告警边界** 与 **第 6 节锚定段落（`P-xxxx`）**。

### 步骤 2：编写紧凑语义包 `/app/work/notes_pack.json`
参照下方内联结构编写 `/app/work/notes_pack.json`（JSON 严格合规，严禁 `NaN`/`Infinity`）：
```json
{
  "paper_metadata": {
    "authors": ["First Author", "Second Author"],
    "year": 2025,
    "doi": "10.xxxx/example"
  },
  "paper_card": {
    "research_question": {
      "statement": "Quantify shear adhesion pressure and humidity limits of electroadhesive pads.",
      "verification_status": "machine_verified",
      "anchors": ["P-0001"]
    },
    "data_or_specimens": [
      {
        "statement": "Float glass and cast acrylic tested across 5 trials at 23 °C and 40% RH.",
        "verification_status": "machine_verified",
        "anchors": ["P-0002"]
      }
    ],
    "method_and_setup": [
      {
        "statement": "Copper interdigital electrodes (1.2 mm width/spacing) in 50 um polyimide driven at 3.2 kV DC or 5 Hz bipolar.",
        "verification_status": "machine_verified",
        "anchors": ["P-0002", "P-0003"]
      }
    ],
    "validity_preconditions": [
      {
        "precondition": "Stable clamping requires dry conditions below 55% RH on smooth glass or acrylic.",
        "verification_status": "machine_verified",
        "anchors": ["P-0002", "P-0004"]
      }
    ],
    "key_quantitative_findings": [
      {
        "statement": "Shear adhesion reaches 15.8 kPa on dry glass and 11.4 kPa on acrylic at 3.2 kV DC; 5 Hz bipolar cuts release time from 1.95 s to 0.18 s.",
        "preconditions": "3.2 kV DC or 5 Hz bipolar, 23 °C, 40% RH, dry smooth glass/acrylic (<55% RH)",
        "precondition_anchors": ["P-0002", "P-0003", "P-0004"],
        "counterexample_or_limit": "Breaks down above 3.8 kV under >80% RH with dust contamination.",
        "limit_anchors": ["P-0004"],
        "verification_status": "machine_verified",
        "anchors": ["P-0003"]
      }
    ],
    "concrete_limitations": [
      {
        "limitation": "Above 80% RH with dust, surface breakdown occurs above 3.8 kV.",
        "verification_status": "machine_verified",
        "anchors": ["P-0004"]
      }
    ],
    "unreported_items": [
      {
        "field_or_question": "Long-term cyclic fatigue beyond 10,000 cycles",
        "status": "not_reported",
        "reason": "Explicitly stated as not measured in Section 4.",
        "checked_anchors": ["P-0004"]
      }
    ]
  },
  "section_summaries": [
    {
      "section_id": "SEC-001",
      "role": "Establishes motivation and humidity-limit research gap.",
      "summary": "Introduces silent electroadhesion and defines the need to bound humidity effects.",
      "next": "Leads to standardized specimen fabrication and test setup in Section 2.",
      "anchors": ["SEC-001", "P-0001"]
    }
  ],
  "knowledge_units": [
    {
      "type": "finding",
      "term": "Shear adhesion pressure",
      "aliases": ["shear clamping pressure"],
      "claim": "Reaches 15.8 kPa on dry glass and 11.4 kPa on cast acrylic at 3.2 kV DC.",
      "conditions": "3.2 kV DC, 40% RH, n=5 trials",
      "verification_status": "machine_verified",
      "anchors": ["P-0002", "P-0003"]
    }
  ],
  "task_answers": []
}
```

- **合法枚举**（严禁乱填自定义字符串）：
  - `verification_status`：`machine_verified`（原文直接核实）、`needs_manual_check`（图表读数/推论等需人工复核；文本层未包含数值时降为告警而不触发 `--strict` 死锁）、`not_reported`（原文未报告）。
  - `knowledge_units[].type`：`concept`、`variable`、`metric`、`method`、`finding`、`limitation`、`dataset`、`material`。
- **四维硬约束**：
  1. **对得上**：`section_summaries` 严格按 `paper_skeleton.md` 原生 `SEC-xxx` 顺序覆盖全部 `Core == Yes` 章节，填写 `role` 与非末节 `next`。
  2. **留得住**：`paper_card` 七大要素齐全，每条定量发现绑定自身的 `preconditions`（建议同时提供 `precondition_anchors` 与 `limit_anchors`）。
  3. **找得回**：仅引用真实存在的锚点（含 `unreported_items[].checked_anchors`）；所有声明的**数值、单位与比较符极性**必须与绑定锚点原文一致。
  4. **用得上**：`knowledge_units` 去重规范命名（支持全 Unicode 字符集）并保留别名与适用条件，避免同词同条件下自相矛盾。

### 步骤 3：一键编译、四维严格审计、导出全套复用产物与 Harbor `result.json`
执行单条原子命令（自动完成严格校验、渲染、原子落盘与契约组装）：
```bash
python -B "<SKILL_DIR>/scripts/apply_notes_pack.py" \
  --skeleton /app/work/paper_skeleton.json \
  --pack /app/work/notes_pack.json \
  --out-notes /app/output/literature_notes.json \
  --finalize-dir /app/output \
  --case-json /input/case.json \
  --strict
```
- 若返回退出码 `0`（`error_count == 0` 且 `unfulfilled_contract_fields == []`）：**立即停机**并汇报摘要（注意：若原论文存在未解析图表等 `partial` 解析告警，`result.json` 会如实保持 `status: "partial"` 并记录 `uncertainty`，这同样是合法的诚实交付，无需强行改写为 `completed`）。
- 若退出码非 `0`：仅针对 `blocking_errors` / `unfulfilled_contract_fields` 修正 `/app/work/notes_pack.json`（最多 2 轮）后重跑步骤 3 即可。

## 4. 产出清单（`/app/output/`）

1. **`literature_notes.json`**：含 `paper_metadata`、`paper_card`、`claim_precondition_matrix`、`section_summaries`、`knowledge_units`（及可选 `task_answers`）的完整结构化数据。
2. **`literature_notes.md`**：可读复用笔记（论文卡片 + 结论—成立前提—失效边界矩阵 + 原序章节承接链 + 可检索知识点与分类倒排索引 + 案例定向问答（如有）+ 未报告/待确认清单）。
3. **`knowledge_units.jsonl`**：扁平可检索 JSONL 知识点库。
4. **`comparable_card.csv`**：UTF-8-SIG 单行标准化论文卡片 CSV（LF 换行）。
5. **`notes_audit.json` & `notes_audit.md`**：四维核验报告。
6. **`result.json`**：Harbor 契约合规结果（保留 `case_id` 及全部 `output_contract` 字段，完整包含 `status`、`summary`、`sources`、`reading_result`、`evidence_and_boundaries`、`uncertainty`、`change_records`、`artifacts`、`run_status`）。

## 5. 异常处理与直接失败落盘路径

| 异常情形 | 处理方式 |
|---|---|
| **扫描无文字层 / 加密 / 空 PDF / 缺后端** | `parse_paper_structure.py` 返回退出码 `1` 并写入高风险 `skeleton_warnings`；此时直接执行下方单命令输出诚实 `failed` `result.json` 并立即停机： |
| **矢量转曲 / 图片型表格（`partial`）** | 保留题注 `TAB-xxx` 与警告，将未读出数值记入 `unreported_items` 或标 `needs_manual_check` 写入 `task_answers`/`paper_card`，`result.json` 自动如实保持 `partial` 并填充 `manual_confirmation_needed`。 |
| **多格式与双栏错序** | `pypdf` 内置 `tm[5]` 防串栏与 PUA 恢复，`fitz` 打开失败自动回退 `pypdf`/`pdftotext`；兼容 JATS XML（含 `.xml.txt`）、LaTeX、JSON 与 Markdown。 |

直接失败落盘命令（仅在步骤 1 无法抽取出正文段落时使用）：
```bash
python -B "<SKILL_DIR>/scripts/build_result_json.py" \
  --case-json /input/case.json \
  --skeleton /app/work/paper_skeleton.json \
  --out /app/output/result.json \
  --status failed
```

## 6. 最小调用示例（Example Only）

详见 `<SKILL_DIR>/examples/minimal_notes_example/README.md` 与 `<SKILL_DIR>/examples/minimal_notes_example/sample_output_example.md`。
