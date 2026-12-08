---
name: structured-literature-notes
description: >-
  Generate section-aligned, provenance-anchored, comparable literature notes
  from research papers (PDF, JATS XML, LaTeX, JSON, Markdown). Extracts native
  section hierarchy and valid anchors (P-xxxx, SEC-xxx, FIG-xxx, TAB-xxx) with
  pypdf 6.x column-collision repair, compiles compact notes packs into verified
  paper cards, Claim-Precondition-Boundary matrices, native-order section chains,
  searchable JSONL knowledge units, and comparable CSV cards, and builds Harbor
  result.json in a fast 3-step closed loop.
---

# 文献总结与结构化笔记 Skill（`structured-literature-notes`）

本 Skill 用于将真实科研论文转化为**对得上、留得住、找得回、用得上**的结构化阅读笔记：严格遵循原论文自身章节骨架与论证顺序，用**结论—成立前提—失效边界对照矩阵**锁住让结论成立的条件，为每条笔记绑定细粒度可回查锚点并核验全部定量数值，同时导出可直接用于多篇横向比较的 Markdown 卡片、CSV 对比表、JSONL 可检索知识点库与 Harbor `result.json`。

## 1. 适用范围、Task-First 优先级与触发条件

- **应触发**：运行 `阅读10｜文献总结与结构化笔记`，或需要将科研论文整理为横向可比论文卡片、原序章节论证总结、结论前提矩阵与可检索知识点库时。
- **Task-First 优先级**：若 `/input/case.json` 或 `/input/task.md` 指定了特定关注问题、字段清单、额外交付文件或 `output_contract` 字段，一律优先完整覆盖题面要求；若输入包含多篇论文，可逐篇生成骨架与笔记并汇总进最终交付。

## 2. 依赖与执行纪律（严禁空转）

- **Python 环境**：Python 3.9+（`apply_notes_pack.py`、`audit_notes.py`、`render_notes.py`、`build_result_json.py` **零第三方依赖**；`parse_paper_structure.py` 处理 PDF 时自适应调用预装 `fitz` 或含 `tm[5]` 防串栏修复的纯 `pypdf` 引擎，亦支持 `pdftotext`、JATS XML、LaTeX、JSON、Markdown）。
- **路径与防空转铁律（极其重要）**：
  1. 设 `<SKILL_DIR>` 为本 `SKILL.md` 所在的真实目录（可能位于 `/skills/weekly-skill`、`/app/submission` 或 `.dsh/skills/structured-literature-notes`）。
  2. **严禁通读 `<SKILL_DIR>/scripts/*.py`、`references/` 或 `examples/` 文件，也不要另写 `pypdf`/`fitz` 临时脚本重拆 PDF**——`parse_paper_structure.py` 已完整抽取全部双栏正文、图表、元数据线索与锚点，本文件也已内联全部 CLI、紧凑 `notes_pack.json` 结构与枚举值。
  3. **通过即停机**：当步骤 3 返回 `exit_code == 0`、`error_count == 0` 且 `/app/output/result.json` 已落盘后，**立即停止并输出简明交付摘要**，严禁编写额外临时检查脚本、读取 CSV/MD 复核或重复列出输出目录。

## 3. 标准执行流程（Fast 3-Step Compact Pack Workflow）

> **预算保护策略（64 请求 / 900 秒限制）**：无需手写冗长嵌套的完整 `literature_notes.json`！只需编写紧凑语义包 `/app/work/notes_pack.json`，由 `apply_notes_pack.py` 确定性继承元数据、回填精确 `section_title` 与 `locator`、解析图表别名（如 `Table 1 -> TAB-001`）并组装结论前提矩阵。面对超长论文（`> 15` 节），可先分批完成核心章节并尽早执行步骤 3 落盘全部产物。

### 步骤 1：抽取原论文骨架、有效锚点与前提/定量候选
读取 `/input/case.json` 与 `/input/task.md`，锁定论文文件后直接运行：
```bash
python -B "<SKILL_DIR>/scripts/parse_paper_structure.py" \
  --input /input/<target_paper> \
  --out /app/work/paper_skeleton.json \
  --out-md /app/work/paper_skeleton.md
```
阅读 `/app/work/paper_skeleton.md`：重点查看 **第 1 节原生章节表（`Core == Yes` 的全部 `SEC-xxx` 及原始顺序）**、**第 2 节图表索引（`FIG-xxx`/`TAB-xxx`）**、**第 3 节前提/局限候选**、**第 4 节定量发现候选**与 **第 6 节锚定段落（`P-xxxx`）**。

### 步骤 2：编写紧凑语义包 `/app/work/notes_pack.json`
参照下方内联结构编写 `/app/work/notes_pack.json`（只填核心语义，标题/页码定位/矩阵/编号均由脚本自动补全）：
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
        "preconditions": "3.2 kV DC or 5 Hz bipolar, 23 °C, 40% RH, dry smooth glass/acrylic",
        "counterexample_or_limit": "Breaks down above 3.8 kV under >80% RH with dust contamination.",
        "verification_status": "machine_verified",
        "anchors": ["P-0003", "P-0004"]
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
  ]
}
```

- **合法枚举**：
  - `verification_status`：`machine_verified`（原文直接核实）、`needs_manual_check`（图表/公式/推论需人工复核）、`not_reported`（原文未报告）。
  - `knowledge_units[].type`：`concept`、`variable`、`metric`、`method`、`finding`、`limitation`、`dataset`、`material`。
- **四维硬约束（违反会触发 `--strict` 阻断）**：
  1. **对得上**：`section_summaries` 必须严格按 `paper_skeleton.md` 中的原生 `SEC-xxx` 顺序覆盖全部 `Core == Yes` 章节，且填写 `role` 与非末节 `next`。
  2. **留得住**：`paper_card` 七大要素齐全，每条定量发现绑定 `preconditions`（成立前提）并明确区分 `machine_verified` / `needs_manual_check` / `not_reported`。
  3. **找得回**：只使用 `paper_skeleton.md` 中真实存在的 `P-xxxx`/`SEC-xxx`/`FIG-xxx`/`TAB-xxx` 锚点；**论断中出现的任何测量数值必须真实存在于其绑定锚点原文中**（切勿把来自 `P-0005` 的数字只绑到 `P-0003`）。
  4. **用得上**：`knowledge_units` 去重规范命名并保留别名与适用条件，避免同词同条件下自相矛盾。

### 步骤 3：一键编译、四维严格审计、导出全套复用产物与 Harbor `result.json`
执行单条原子命令（自动调用内部审计器、渲染器及 `build_result_json.py`，保留 `/input/case.json` 全部 `output_contract` 字段与 `case_id`）：
```bash
python -B "<SKILL_DIR>/scripts/apply_notes_pack.py" \
  --skeleton /app/work/paper_skeleton.json \
  --pack /app/work/notes_pack.json \
  --out-notes /app/output/literature_notes.json \
  --finalize-dir /app/output \
  --case-json /input/case.json \
  --strict
```
- 若 stdout 返回 `"error_count": 0` 且退出码为 `0`：**立即停机**，向用户简明汇报覆盖章节数、锚点数值核验率、前提绑定率、知识点数量及未报告边界。
- 若存在阻断性错误（`blocking_errors` 直接打印在 stdout 中，如 `MISSING_CORE_SECTIONS`、`SECTION_ORDER_VIOLATION`、`NONEXISTENT_ANCHOR`、`UNGROUNDED_NUMERIC_CLAIM`），仅修正 `/app/work/notes_pack.json` 对应条目并重跑步骤 3 至 `exit 0` 后立即停机。

## 4. 产出清单（`/app/output/`）

1. **`literature_notes.json`**：含 `paper_metadata`、`paper_card`、`claim_precondition_matrix`、`section_summaries`、`knowledge_units` 的完整结构化数据。
2. **`literature_notes.md`**：五段式可读复用笔记（横向可比论文卡片 + **结论—成立前提—失效边界对照矩阵** + 原序章节论证承接链 + 可检索知识点与分类倒排索引 + 未报告/待确认清单）。
3. **`knowledge_units.jsonl`**：扁平可检索 JSONL 知识点库（含来源、DOI、页码/行号定位、别名与适用条件）。
4. **`comparable_card.csv`**：UTF-8-SIG 单行标准化论文卡片 CSV，可直接与多篇论文拼接作横向对比。
5. **`notes_audit.json` & `notes_audit.md`**：四维核验报告。
6. **`result.json`**：Harbor 契约合规结果（含 `case_id`、全部 `output_contract` 字段、诚实 `status`、`evidence_and_boundaries`、`uncertainty`、`artifacts`）。

## 5. 异常处理与边界策略

| 异常情形 | 处理方式 |
|---|---|
| **扫描无文字层 / 加密 PDF** | `parse_paper_structure.py` 在 `skeleton_warnings` 写入高风险告警，诚实标记不可读页码，`result.json` 状态自动降级为 `partial` 或 `failed`。 |
| **矢量转曲 / 图片型表格** | 保留题注 `TAB-xxx` 与抽取状态警告，把未读出数值记入 `paper_card.unreported_items`（`not_reported` 或 `needs_manual_check`），严禁猜填数值。 |
| **双栏错序 / 多格式输入** | PDF 引擎自动修复 `pypdf 6.x` 同栏 `tm[5]` 坐标回跳碰撞与 PUA 符号；同时原生兼容 JATS XML（含 `.xml.txt`）、LaTeX、JSON 与 Markdown。 |

## 6. 最小调用示例（Example Only）

详见 `<SKILL_DIR>/examples/minimal_notes_example/README.md`（独立脚本 `audit_notes.py`、`render_notes.py`、`build_result_json.py` 亦可分步单独调用）。
