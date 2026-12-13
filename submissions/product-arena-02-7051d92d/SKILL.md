---
name: academic-language-polisher
description: >-
  Minimal-edit, fidelity-preserving academic language polisher for Markdown,
  LaTeX, and plain-text manuscripts across five registers (journal_paper,
  grant_proposal, thesis, rebuttal, abstract). Freezes numeric+unit, formula,
  citation, and cross-reference anchors, compiles compact sparse edit packs
  into lossless manuscripts, enforces edit-ratio gates, anti-fabrication checks,
  epistemic hedging conservation, and post-polish terminology/acronym rescan,
  and builds Harbor result.json in a fast 3-step closed loop.
---

# 学术语言润色与保真审计 Skill（`academic-language-polisher`）

本 Skill 用于对中英文学术稿件（纯文本、Markdown、LaTeX `.tex`）执行**改得对、说得像、没改坏、讲得清**的最小编辑润色：先冻结事实锚点与认识论限定基准，再以**稀疏句级补丁（`edit_pack.json`）**仅修改真正存在问题的句子，最后由脚本确定性执行**事实守恒 + 防编造新增 + 限定强度守恒 + 最小编辑率门控 + 改后全篇术语与缩写回扫**，并无损渲染原位格式成稿、词级差异对照表与 Harbor `result.json`。

## 1. 适用范围、Task-First 优先级与触发边界

- **应触发**：用户明确要求对摘要、论文正文、基金申请书、学位论文或审稿回复执行学术语言润色、去中式英语、统一术语缩写或检查学术语气。
- **不应触发**：用户仅作科研内容问答、文献信息抽取或事实核对时，**不得擅自改写原稿**。
- **Task-First 优先级**：若 `/input/case.json` 或 `/input/task.md` 明确指定了目标语域、术语表、必须交付的特定文件名/路径或 `output_contract` 字段，一律优先满足题面要求（可通过 `--out-manuscript` 指定目标稿件路径）。

## 2. 依赖与执行纪律（严禁空转）

- **Python 环境**：Python 3.9+（**全部脚本仅使用 Python 标准库**，零第三方依赖）。
- **路径与防空转铁律**：
  1. 设 `<SKILL_DIR>` 为本 `SKILL.md` 所在的真实目录（可能位于 `/skills/weekly-skill`、`/app/submission` 或 `.dsh/skills/academic-language-polisher`）。
  2. **禁止通读 `.py` 源码实现**——本文件已内联全部命令行、稀疏 `edit_pack.json` 结构与合法枚举值，直接运行脚本即可节省 60%+ 轮次与 Token。若脚本在 stderr 返回结构化 JSON 报错（如 `INVALID_INPUT_JSON`、`UNKNOWN_SENTENCE_IDS_IN_EDIT_PACK`、`OUTPUT_PATH_COLLISION`），直接按报错字段修正参数或 `/app/work/edit_pack.json`，切勿去读脚本源码。
  3. **通过即停机**：当步骤 3 返回 `exit_code == 0`、`error_count == 0`、`contract_valid == true` 且 `/app/output/result.json` 已落盘后，**立即结束执行并输出简明中文/英文交付总结**，严禁再写临时复核脚本或重复重读已生成产物。

## 3. 标准执行流程（Fast 3-Step Sparse Pack Workflow）

> **预算保护策略（64 请求 / 900 秒限制）**：无需手写完整的 `polish_ledger.json`！只需编写极简稀疏补丁 `/app/work/edit_pack.json`（只列入**需要修改或需作者确认**的句子，未列入的句子由 `apply_polish_pack.py` 自动保持字节级 `unchanged`）。若稿件超长（`> 80` 句），可按章节分批追加进 `edit_pack.json` 并尽早执行步骤 3 落盘全部产物。

### 步骤 1：预扫描冻结锚点并生成精简审校视图
读取 `/input/case.json` 与 `/input/task.md`（若 `/input/` 下存在术语表如 `glossary.json` 一并记下路径），定位**真实待润色手稿文件**（禁止把 `task.md`/`case.json`/`SKILL.md` 当手稿传给 `--input`；若核实为真实手稿却被 `META_CONTENT_BLOCKED` 误拦，可加 `--allow-meta-file` 重跑；若题面把手稿正文内嵌在 `case.json` 字段而非独立文件，先提取保存为 `/app/work/source_manuscript.md`），直接运行：
```bash
python -B "<SKILL_DIR>/scripts/pre_scan_manuscript.py" \
  --input /input/<manuscript> \
  --register auto \
  --out /app/work/manuscript_profile.json \
  --out-md /app/work/pre_scan_summary.md
```
（若题面明确指定了目标语域，将 `--register` 设为 `journal_paper` / `grant_proposal` / `thesis` / `rebuttal` / `abstract`。）

读取 `/app/work/pre_scan_summary.md`（包含全部 `P01-S01` 句号、冻结的 `FROZEN[...]` 数值/公式/引用/图表锚点、`HEDGES[...]` 情态基线、`ISSUES[...]` 预检问题及全篇缩写/拼写漂移簇）。

### 步骤 2：编写稀疏句级补丁 `/app/work/edit_pack.json`
**只为需要修改或需作者确认的句子**写入 `/app/work/edit_pack.json`（格式已完整内联如下，禁止复写无需改动的原句）：
```json
{
  "target_register": "journal_paper",
  "global_notes": "Minimal-edit polishing preserving all numbers, formulas, citations, and hedging strength.",
  "locked_terms": [
    {
      "source": "electroadhesion",
      "abbr": "EA",
      "locked_term": "electroadhesion",
      "forbidden_variants": ["electro-adhesion"]
    }
  ],
  "edits": [
    {
      "sentence_id": "P01-S01",
      "polished": "In recent years, electroadhesion (EA) technology has attracted considerable attention in wall-climbing robotics \\cite{guo2020}.",
      "edit_types": ["grammar_syntax", "terminology_consistency", "academic_register"],
      "rationale": "Fix subject-verb agreement ('have'->'has'), standardize 'electro-adhesion' to 'electroadhesion', introduce acronym 'EA' at first use, and replace promotional 'huge' with academic 'considerable'.",
      "requires_author_confirmation": false,
      "author_confirmation_note": ""
    }
  ]
}
```

- **合法 `edit_types` 枚举（仅限此 6 项）**：
  - `grammar_syntax`（主谓一致、时态语态、冠词介词、单复数与句法错误）
  - `terminology_consistency`（锁定术语统一、拼写/连字符漂移修复、缩写首次定义规范）
  - `academic_register`（消除口语化/宣传化/绝对化表述、贴合五语域语气与人称）
  - `minimal_edit_clarity`（最小编辑前提下消除歧义与冗余、优化学术清晰度）
  - `chinglish_idiomaticity`（消除中式直译腔、重排主语与信息重心）
  - `punctuation_formatting`（标点、全半角、异常 `\u00a0` 空格与格式细节修正）
- **最小编辑与保真红线**：
  1. **硬事实零损毁、零编造**：原句中 `numbers_and_units`、`$...$` 公式、`[1]`/`\cite{...}` 引用与 `Fig.`/`\ref{...}` 图表指向必须 100% 守恒，且严禁新增原句中不存在的新数值、新公式或新引用，严禁将非空原句清空为空串。
  2. **限定强度与极性守恒**：严禁删去 `may/might/could/suggest/preliminary/可能/初步表明` 等弱限定词，严禁将条件/相关结论升级为 `prove/guarantee/彻底消除`，严禁删去或擅自新增否定词导致极性反转。
  3. **最小编辑率约束**：能局部微调绝不整句重写（脚本自动计算词级 `edit_ratio` 与 `inline_diff`，非中式英语重构且编辑率 `> 68%` 会触发 `EXCESSIVE_REWRITE_RISK` 提示）。
  4. **遇事实模糊或逻辑矛盾**：不擅自替作者猜改，设 `"requires_author_confirmation": true` 并填写 `author_confirmation_note`。

### 步骤 3：一键编译、严格审计、无损渲染与组装 Harbor `result.json`
执行单条原子命令（自动调用内部审计引擎、渲染器及 `build_result_json.py`，保留 `/input/case.json` 全部 `output_contract` 字段与 `case_id`）：
```bash
python -B "<SKILL_DIR>/scripts/apply_polish_pack.py" \
  --profile /app/work/manuscript_profile.json \
  --pack /app/work/edit_pack.json \
  --out-ledger /app/work/polish_ledger.json \
  --finalize-dir /app/output \
  --case-json /input/case.json \
  --strict
```
（若输入含外部术语表，加 `--glossary /input/<glossary.json>`；若 `task.md` 要求特定稿件输出路径，加 `--out-manuscript /app/output/<custom_name>`；若 `case.json` 包含非预设的自定义必填 `output_contract` 字段，可传 `--overrides-json /app/work/contract_overrides.json` 显式补齐。）

- 若 stdout 返回 `"error_count": 0`、`"contract_valid": true` 且退出码为 `0`：**立即停机**，向用户汇报产出路径、修改句数、改前/改后问题消除统计与关键确认项。
- 若存在阻断性审计错误（`blocking_errors` 直接打印在 stdout 中，如 `CLAIM_INFLATION_L1_TO_L3`、`QUALIFIER_DROPPED`、`CLAUSE_HEDGING_SCOPE_SHIFT`、`CLAUSE_NEGATION_SCOPE_SHIFT`、`DROPPED_OR_ALTERED_*`、`FABRICATED_*`、`TERMINOLOGY_DRIFT`、`NEGATION_DROPPED`、`NEGATION_ADDED`、`EMPTY_POLISHED_SENTENCE`），仅修订 `/app/work/edit_pack.json` 中对应句子并重跑步骤 3 至 `exit 0` 后立即停机。
- 若 `error_count == 0` 但 `contract_valid == false`（查看 stdout 中的 `unmapped_required` / `invalid_fields`）：**切勿反复修改 `edit_pack.json`**；对非不可变键（不可变键包含 `case_id`、`status`、`audit_summary`、`contract_valid`、`unmapped_required`、`invalid_fields` 以及证据核心键 `artifacts`、`fact_source_mapping`、`version_and_boundaries`、`change_records`、`author_confirmations`、`uncertainty`）可编写 `/app/work/contract_overrides.json` 并带 `--overrides-json` 重跑步骤 3（最多重试 2 次；若因材料缺失或不可变键契约冲突仍无法满足，保留诚实的 `status: "partial"` 并立即停机汇报缺口）。

## 4. 产出清单（`/app/output/`）

1. **`polished_manuscript.{tex|md|txt}`**：原位格式无损重构的完整可编辑润色稿（100% 透传代码块、`\begin{equation}`、表格与 LaTeX 结构）。
2. **`sentence_edit_ledger.md`**：逐句对照表（含原文、改文、词级编辑率与 `[-old-][+new+]` 差异、修改类型、理由及作者确认标记）。
3. **`terminology_sheet.md`**：锁定术语表、改前漂移诊断及**改后全篇一致性回扫结果**。
4. **`author_confirmation_list.md`**：待作者核对的语义歧义、术语冲突与边界项清单。
5. **`polish_audit.json` & `polish_audit.md`**：四维量化审计与改前/改后对比报告。
6. **`result.json`**：Harbor 契约合规结构化结果（含 `case_id`、全部 `output_contract` 字段、`status`、`change_records`、`artifacts`、`uncertainty`）。

## 5. 异常处理与边界策略

| 异常情形 | 处理方式 |
|---|---|
| **中英混排或 `\u00a0` 编码污染** | `pre_scan_manuscript.py` 自动诊断 `nbsp_pollution` 与混排语言统计，仅清洗异常空白不改语义。 |
| **术语表内部冲突或缩写未先定义** | 在 `edit_pack.json` 中锁定统一写法并于首次出现处补全全称；若无法确定全称则标 `requires_author_confirmation: true` 交作者确认。 |
| **多稿件或目标语域不明** | 依据正文体裁信号自动推断五语域之一，并在 `global_notes` 与 `author_confirmation_list.md` 说明推断依据；如题面另有要求，以题面为准。 |

## 6. 最小调用示例（Example Only）

详见 `<SKILL_DIR>/examples/minimal_polish_example/README.md`（独立脚本 `audit_polish_fidelity.py`、`render_polished_outputs.py`、`build_result_json.py` 亦可分步单独调用）。
