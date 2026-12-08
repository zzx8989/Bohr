---
name: scientific-paper-translator
description: >-
  Terminology-locked, provenance-preserving scientific literature translator.
  Segments PDF, JATS XML, LaTeX, JSON, and Markdown papers into traceable
  SEG-xxxx units, extracts invariant anchors (numbers+units, equations,
  citations, figure/table labels) and domain terminology candidates, enforces
  full-document glossary consistency and modality/negation/scope conservation,
  renders editable bilingual Markdown manuscripts, and builds Harbor result.json.
---

# 科研文献精准翻译与术语核验 Skill（`scientific-paper-translator`）

本 Skill 用于将真实科研文献（单双栏 PDF、JATS XML、LaTeX、JSON 或 Markdown）翻译为**术语稳、段落全、关系准、可核验**的双语对照译文与可编辑中文稿件；通过确定性抽取不可篡改锚点、锁定领域术语表并对译文执行四维审计，彻底消除基础大模型直译常见的术语前后漂移、漏段错位、数字单位改错、以及或然/否定限定被绝对化改写的问题。

## 1. 适用范围与触发条件

当遇到以下任意任务时启用本 Skill：
- 在 Harbor 评测环境中运行 `阅读03｜文献翻译`（读取 `/input/case.json`、`task.md` 及论文原文，输出至 `/app/output/`）；
- 需要对英文科研论文（全文或指定章节）生成段落级双语对照译文，要求术语全篇统一、首次缩写规范、数学公式/引用标记/数值单位零失真；
- 需要对已有译文执行术语漂移、否定/或然限定词丢失、数值单位篡改及漏段检查，并生成待人工确认清单。

## 2. 输入与输出规范

### 输入
- **Harbor 环境**：`/input/case.json`、`task.md` 及 `/input/` 下的论文（支持 `.pdf`、`.xml`、`.tex`、`.json`、`.md`、`.txt`）及可选用户术语表。
- **本地模式**：用户指定的科研文献路径及可选术语表 JSON。

### 输出（Harbor 环境写入 `/app/output/`；本地模式写入指定输出目录）
1. **`glossary.json`**：全篇锁定术语表（含 `en`、`abbr`、`zh_locked`、`forbidden_zh`、`locked: true`）。
2. **`bilingual_segments.json`**：与源段落 `SEG-xxxx` 1:1 对齐的结构化双语数据（含 `locator`、`translation_notes`、`uncertainties`）。
3. **`bilingual_translation.md` & `translated_manuscript.md`**：可编辑的双语对照稿件（含锁定术语表、段落锚点与译法依据）与连续纯译文稿。
4. **`translation_audit.json` & `translation_audit.md`**：四维核验量化报告与待人工确认清单。
5. **`result.json`**（Harbor 契约必需）：保留 `/input/case.json` 全部 `output_contract` 字段和 `case_id`，写入诚实状态与全套审计指标。

## 3. 依赖与路径约定

- **Python 环境**：Python 3.9+（核心切分、术语抽取、批量填充、四维审计与渲染脚本**仅使用 Python 标准库**；读取真实 `.pdf` 时优先调用环境预装 `fitz` 或 `pypdf`，无 PDF 解析库或扫描加密时诚实写入 `source_boundaries`）。
- **路径规则**：设 `<SKILL_DIR>` 为当前读取到本 `SKILL.md` 所在的真实目录（可能位于 `/skills/weekly-skill`、`/app/submission` 或 `.dsh/skills/scientific-paper-translator`），**严禁猜路径或通读 `.py` 脚本实现源码**——直接按下方 4 条命令与内联 JSON 格式执行即可（可显著节省请求轮数与 Token 预算）。

## 4. 标准执行流程（4-Step Fast Closed-Loop Workflow）

> **预算保护铁律（Harbor 64 请求 / 900 秒限制）**：
> 1. **禁止先读所有 `.py` 脚本源码与示例再开工**：所有输入输出契约均已完整列于下方，收到输入后直接执行步骤 1。
> 2. **早存盘策略**：长文（`> 30` 段）先翻译标题、摘要、章节标题与核心正文，每完成一批即运行步骤 3–4 生成 `/app/output/bilingual_translation.md`、`/app/output/translated_manuscript.md` 与 `/app/output/result.json`，严禁拖到最后一步才写 `/app/output/`。

### 步骤 1：分段切分、锚点冻结与术语候选抽取
读取 `/input/case.json`、`task.md` 后直接运行（含中文/空格路径请加引号）：
```bash
python -B "<SKILL_DIR>/scripts/segment_and_extract_terms.py" \
  --input /input/<target_paper> \
  --out-segments /app/work/segments.json \
  --out-glossary /app/work/glossary_candidates.json \
  --init-bilingual-skeleton /app/work/bilingual_segments.json
```
若题面提供用户术语表，增加 `--user-glossary /input/<glossary>.json`。若题目仅要求翻译特定章节，可加 `--section-filter`（仍保留全篇溯源定位）。

### 步骤 2：编写精简 `translation_pack.json` 并一键生成锁定术语表与双语骨架
查看 `/app/work/segments.json` 与 `/app/work/glossary_candidates.json`，仅编写**一份精简 JSON** `/app/work/translation_pack.json`（无需手写 `build_glossary.py` 或重复填写锚点元数据，字段规范如下）：
```json
{
  "terms": [
    {"en": "electroadhesion", "abbr": "EA", "zh_locked": "静电吸附", "forbidden_zh": ["电粘附"]}
  ],
  "translations": {
    "SEG-0001": {"target_text": "中文标题", "translation_notes": "标题术语锁定"},
    "SEG-0002": "摘要"
  }
}
```
随后运行打包脚本自动计算词频/段落归属、锁定术语、并无损合并 `invariants` 与 `locator`：
```bash
python -B "<SKILL_DIR>/scripts/apply_translation_pack.py" \
  --segments /app/work/segments.json \
  --pack /app/work/translation_pack.json \
  --out-glossary /app/output/glossary.json \
  --out-bilingual /app/work/bilingual_segments.json
```
编写 `translations` 时严格遵守：
- **首次缩写**：同句同时保留锁定中文全称与英文缩写（建议 `锁定中文全称（ABBR）`）；
- **不变锚点**：原样保留所有 `invariants`（数值+单位、`$...$` / `Eq. (1)`、`Fig. 2a`、`[1, 2]`）；
- **逻辑守恒**：严禁删改 `not/never/only/may/might/suggest/whereas/although` 等否定与或然限定强度；
- **参考文献**：`unit_type == "reference"` 可不填，脚本自动保持 `keep_original` 原样输出。

### 步骤 3：四维确定性质量核验与迭代修正
运行 `<SKILL_DIR>/scripts/verify_translation.py`：
```bash
python -B "<SKILL_DIR>/scripts/verify_translation.py" \
  --segments /app/work/segments.json \
  --glossary /app/output/glossary.json \
  --bilingual /app/work/bilingual_segments.json \
  --out-json /app/work/translation_audit.json \
  --out-md /app/output/translation_audit.md \
  --strict-exit
```
若返回非零退出码（存在漏段、术语漂移、数值/引用/公式失配或否定/限定强度丢失），根据 `/app/output/translation_audit.md` 定位到具体 `SEG-xxxx` 修改 `translation_pack.json` 后重跑 `apply_translation_pack.py` 与 `verify_translation.py`，直至 `critical_or_high_issue_count == 0`。

### 步骤 4：渲染双语稿件并组装 Harbor `result.json`
```bash
python -B "<SKILL_DIR>/scripts/render_bilingual.py" \
  --bilingual /app/work/bilingual_segments.json \
  --glossary /app/output/glossary.json \
  --audit /app/work/translation_audit.json \
  --out-bilingual-md /app/output/bilingual_translation.md \
  --out-clean-md /app/output/translated_manuscript.md

python -B "<SKILL_DIR>/scripts/build_result_json.py" \
  --case-json /input/case.json \
  --segments /app/work/segments.json \
  --glossary /app/output/glossary.json \
  --bilingual /app/work/bilingual_segments.json \
  --audit /app/work/translation_audit.json \
  --bilingual-md /app/output/bilingual_translation.md \
  --clean-md /app/output/translated_manuscript.md \
  --out /app/output/result.json
```

## 5. 异常处理与边界策略

| 异常情形 | 处理方式 |
|---|---|
| **无文字层扫描页 / 加密 PDF** | `segment_and_extract_terms.py` 在 `source_boundaries` 记明高风险限制，`result.json` 诚实标 `partial` 或 `failed`。 |
| **图片型公式或图片表格** | 在 `translation_notes` 与 `uncertainties` 标注“原文为图像/无文本层”，绝不靠猜测编造译文数值。 |
| **一词多义或原文残缺句子** | 给出首选译法并将备选含义与依据填入 `uncertainties`，自动汇总入核验清单交作者确认。 |
| **用户锁定术语与译文漂移** | `verify_translation.py` 跨标题、摘要、正文、图注与结论自动捕获漂移变体并阻断通过。 |

## 6. 最小调用示例（Example Only）

详见 `<SKILL_DIR>/examples/minimal_translation_example/README.md`。
