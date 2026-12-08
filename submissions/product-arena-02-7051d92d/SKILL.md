---
name: academic-language-polisher
description: >-
  Minimal-edit, fidelity-preserving academic language polisher for Markdown,
  LaTeX, and plain-text manuscripts across five registers (journal_paper,
  grant_proposal, thesis, rebuttal, abstract). Freezes numeric+unit, formula,
  citation, and cross-reference anchors, prevents epistemic claim inflation or
  qualifier drops, enforces glossary/acronym consistency, renders lossless
  polished drafts with sentence-level edit rationales, and builds Harbor result.json.
---

# 学术语言润色与保真审计 Skill（`academic-language-polisher`）

本 Skill 用于对中英文学术稿件（纯文本、Markdown、LaTeX `.tex`）执行**改得对、说得像、没改坏、讲得清**的最小编辑润色：先冻结事实锚点与认识论限定基准，再逐句修订语法、中式直译腔、术语漂移与语域违例，最后用脚本确定性拦截任何断言升级（Claim Inflation）、限定词丢失或数字/引用损坏。

## 1. 适用范围与触发边界

- **应触发**：用户明确要求对摘要、论文正文、基金申请书、学位论文或审稿回复执行学术语言润色、去中式英语、统一术语缩写或检查学术语气。
- **不应触发**：用户仅作科研内容问答、文献信息抽取或事实核对时，**不得擅自改写原稿**。

## 2. 输入与输出规范

### 输入
- **Harbor 环境**：`/input/case.json`、`task.md` 及 `/input/` 下的稿件（`.md`/`.tex`/`.txt`）及可选术语表。
- **本地模式**：用户指定的学术草稿文件与目标语域。

### 输出（Harbor 环境写入 `/app/output/`；本地模式写入指定输出目录）
1. **完整润色成稿**：`polished_manuscript.md`（或 `.tex`，严格保持原有代码块、公式块与 LaTeX 结构）。
2. **逐句对照与术语核查**：`sentence_edit_ledger.md`（原文—改文—修改类型—修改理由—需作者确认）、`terminology_sheet.md`、`author_confirmation_list.md`。
3. **保真度审计与结构化结果**：`polish_audit.json`、`polish_audit.md` 与 Harbor 合规 `result.json`。

## 3. 依赖与路径约定

- **Python 环境**：Python 3.9+（**全部脚本仅使用 Python 标准库**，零第三方 `pip` 依赖）。
- **路径规则**：设 `<SKILL_DIR>` 为当前读取到本 `SKILL.md` 所在的真实目录（可能位于 `/skills/weekly-skill`、`/app/submission` 或 `.dsh/skills/academic-language-polisher`），**无需先通读 `.py` 源码实现**——直接按以下 4 步命令行执行并确保 `/app/output/result.json` 保留 `/input/case.json` 全部 `output_contract` 字段与 `case_id`。

## 4. 标准执行流程（4-Step Fast Closed-Loop Workflow）

> **预算保护策略（64 请求 / 900 秒限制）**：对于长稿件（`> 25` 句），建议在步骤 2 通过简短 Python 批处理脚本按句号/ID 填充 `/app/work/polish_ledger.json`（无需修改的句子自动保持 `action: "unchanged"`），并分批尽早运行步骤 3–4 早存 `/app/output/` 全部产物与 `result.json`。

### 步骤 1：预扫描冻结锚点与语域诊断
读取 `/input/case.json` 与 `task.md` 后直接运行：
```bash
python -B "<SKILL_DIR>/scripts/pre_scan_manuscript.py" \
  --input /input/<manuscript> \
  --register auto \
  --out /app/work/manuscript_profile.json \
  --skeleton-ledger /app/work/polish_ledger.json
```
（若题面指定了语域，将 `--register` 设为 `journal_paper`/`grant_proposal`/`thesis`/`rebuttal`/`abstract`）。

### 步骤 2：最小编辑原则逐句修订（写入 `polish_ledger.json`）
在 `/app/work/polish_ledger.json` 中逐句填写修改：
- **最小编辑**：语法与表达已规范的句子保持 `action: "unchanged"`，不做无意义的整段重写；
- **硬事实零损毁**：完整保留 `numbers_and_units`、`$...$`/`\begin{equation}` 公式、`[1]`/`\cite{...}` 引用与 `Fig.`/`\ref{...}` 图表指向；
- **限定强度守恒**：严禁删去 `may/might/suggest/可能/初步表明` 或条件从句，严禁升级为 `prove/guarantee/彻底消除`；
- **讲得清**：每条改句必须标注规范 `edit_types`（`grammar_syntax`、`terminology_consistency`、`academic_register`、`minimal_edit_clarity`、`chinglish_idiomaticity`、`punctuation_formatting`）与具体 `rationale`。

### 步骤 3：保真度与限定守恒审计
运行 `<SKILL_DIR>/scripts/audit_polish_fidelity.py`：
```bash
python -B "<SKILL_DIR>/scripts/audit_polish_fidelity.py" \
  --profile /app/work/manuscript_profile.json \
  --ledger /app/work/polish_ledger.json \
  --out-json /app/work/polish_audit.json \
  --out-md /app/output/polish_audit.md \
  --strict
```
若存在 `CLAIM_INFLATION`、`QUALIFIER_DROPPED`、`NEGATION_DROPPED`、`DROPPED_OR_ALTERED_*` 或 `TERMINOLOGY_DRIFT`，立即依据 `polish_audit.md` 修正并重跑直至通过。

### 步骤 4：无损重构稿件并组装 `result.json`
```bash
python -B "<SKILL_DIR>/scripts/render_polished_outputs.py" \
  --profile /app/work/manuscript_profile.json \
  --ledger /app/work/polish_ledger.json \
  --audit /app/work/polish_audit.json \
  --out-manuscript /app/output/polished_manuscript.md \
  --out-ledger-md /app/output/sentence_edit_ledger.md \
  --out-term-md /app/output/terminology_sheet.md \
  --out-confirm-md /app/output/author_confirmation_list.md

python -B "<SKILL_DIR>/scripts/build_result_json.py" \
  --case-json /input/case.json \
  --profile /app/work/manuscript_profile.json \
  --ledger /app/work/polish_ledger.json \
  --audit /app/work/polish_audit.json \
  --manuscript /app/output/polished_manuscript.md \
  --ledger-md /app/output/sentence_edit_ledger.md \
  --term-md /app/output/terminology_sheet.md \
  --confirm-md /app/output/author_confirmation_list.md \
  --out /app/output/result.json
```

## 5. 异常处理与边界策略

| 异常情形 | 处理方式 |
|---|---|
| **中英混排或 `\xa0` 编码污染** | `pre_scan_manuscript.py` 自动诊断 `nbsp_pollution` 与混排统计，仅清洗异常空白，不改语义。 |
| **术语表内部冲突或缩写未先定义** | 在 `terminology_sheet.md` 与 `author_confirmation_list.md` 显式列出，交作者确认唯一规范写法。 |
| **原句事实模糊或疑似逻辑矛盾** | 不擅自猜改数据或结论，置 `requires_author_confirmation: true` 并附追问说明。 |

## 6. 最小调用示例（Example Only）

详见 `<SKILL_DIR>/examples/minimal_polish_example/README.md`。
