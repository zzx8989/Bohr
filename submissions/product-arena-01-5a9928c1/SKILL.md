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

本 Skill 用于将真实科研文献（单双栏 PDF、JATS XML、LaTeX、JSON 或 Markdown）翻译为**术语稳、段落全、关系准、可核验**的双语对照译文与可编辑中文稿件；通过确定性抽取不可篡改锚点、锁定领域术语表并对译文执行四维审计，有效拦截基础大模型直译常见的术语前后漂移、漏段错位、数字单位改错、以及或然/否定限定被绝对化改写的问题。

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
> 1. **禁止通读 `.py` 脚本源码与示例**：所有输入输出契约均已完整列于下方，收到输入后直接执行步骤 1。
> 2. **增量早存盘 vs 全篇终审**：长文（`> 30` 段）每次最多翻译 `20` 段；续译批次同时附加 `--user-glossary /app/output/glossary.json --merge-existing /app/output/bilingual_segments.json`（保留前批锁定术语与已译段落，并强校验源文档与段原文一致性）；增量阶段运行**不带 `--strict-exit`** 的步骤 3 与步骤 4（诚实落盘 `partial`），待全篇译完后再执行带 `--strict-exit` 的终审。
> 3. **有限重试与诚实停机**：全篇终审最多修补 **3 轮**；步骤 4 契约校验失败最多修补 **2 轮**；若步骤 1 返回 `empty_or_blocked`（`exit 2`，如扫描版无文字层/缺 PDF 解析库），直接运行下方“早停失败命令”落盘 `failed` 级 `/app/output/result.json` 并停机，严禁空转。
> 4. **严禁传入题面/元文件**：`--input` 仅限真实源论文，切勿传入 `task.md`、`case.json`、`SKILL.md` 或已有产物 JSON（脚本会以 `exit 2` 拦截）。

### 步骤 1：分段切分、锚点冻结与术语候选抽取
读取 `/input/case.json`、`task.md` 后直接运行（含中文/空格路径请加引号）：
```bash
python -B "<SKILL_DIR>/scripts/segment_and_extract_terms.py" \
  --input /input/<target_paper> \
  --out-segments /app/output/segments.json \
  --out-glossary /app/work/glossary_candidates.json \
  --init-bilingual-skeleton /app/work/bilingual_skeleton.json
```
若题面提供用户术语表，增加 `--user-glossary /input/<glossary>.json`。若步骤 1 返回 `exit 2`（如 `empty_or_blocked`、损坏 PDF 或无法解析格式），**立即执行早停失败命令并结束任务**（`--segments` 在存在时传入，不存在时亦可省略）：
```bash
python -B "<SKILL_DIR>/scripts/build_result_json.py" \
  --case-json /input/case.json \
  --segments /app/output/segments.json \
  --failed-early \
  --failure-reason "Source paper yielded 0 extractable segments or failed to parse." \
  --out /app/output/result.json
```

### 步骤 2：编写精简 `translation_pack.json` 并一键生成锁定术语表与双语骨架
查看 `/app/output/segments.json` 与 `/app/work/glossary_candidates.json`，仅编写**一份精简 JSON** `/app/work/translation_pack.json`（无需手写 `build_glossary.py` 或重复填写锚点元数据，字段规范如下）：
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
随后运行打包脚本自动计算词频/段落归属、锁定术语、并无损合并 `invariants` 与 `locator`（分批续译时同时附加 `--user-glossary /app/output/glossary.json --merge-existing /app/output/bilingual_segments.json` 以保留前批锁定术语与已译段落）：
```bash
python -B "<SKILL_DIR>/scripts/apply_translation_pack.py" \
  --segments /app/output/segments.json \
  --pack /app/work/translation_pack.json \
  --out-glossary /app/output/glossary.json \
  --out-bilingual /app/output/bilingual_segments.json
```
若题面提供了强制用户术语表，附加 `--user-glossary /input/<glossary>.json`（脚本会校验全部用户强制术语无遗漏、无冲突）。
编写 `translations` 时严格遵守：
- **首次缩写**：同句同时保留锁定中文全称与英文缩写（建议 `锁定中文全称（ABBR）`）；
- **不变锚点**：原样保留所有 `invariants`（数值+单位、负号、科学计数法、`$...$` / `Eq. (1)`、`Fig. 2a`、`[1, 2]`）；
- **逻辑守恒**：严禁删改 `not/never/only/may/might/suggest/whereas/although` 等否定与或然限定强度；
- **参考文献**：`unit_type == "reference"` 可不填，脚本自动保持 `keep_original` 原样输出。

### 步骤 3：四维确定性质量核验与迭代修正
运行 `<SKILL_DIR>/scripts/verify_translation.py`（全篇译完终审时加 `--strict-exit`；增量批次早存盘时可不加 `--strict-exit`）：
```bash
python -B "<SKILL_DIR>/scripts/verify_translation.py" \
  --segments /app/output/segments.json \
  --glossary /app/output/glossary.json \
  --bilingual /app/output/bilingual_segments.json \
  --out-json /app/output/translation_audit.json \
  --out-md /app/output/translation_audit.md \
  --strict-exit
```
若终审返回非零退出码（存在漏段、额外段、术语漂移、数值-单位错配、负号丢失、定位缺失/篡改或否定/限定强度丢失），根据 `/app/output/translation_audit.md` 定位到具体 `SEG-xxxx` 修改 `translation_pack.json` 后重跑步骤 2–3，最多迭代 **3 轮**；通过后立即进入步骤 4 并停机；若第 3 轮仍存在未清零问题，同样立即执行步骤 4 以最新审计结果诚实落盘 `partial` 级 `/app/output/result.json` 并停机。

### 步骤 4：渲染双语稿件并组装 Harbor `result.json`
```bash
python -B "<SKILL_DIR>/scripts/render_bilingual.py" \
  --bilingual /app/output/bilingual_segments.json \
  --glossary /app/output/glossary.json \
  --segments /app/output/segments.json \
  --audit /app/output/translation_audit.json \
  --out-bilingual-md /app/output/bilingual_translation.md \
  --out-clean-md /app/output/translated_manuscript.md

python -B "<SKILL_DIR>/scripts/build_result_json.py" \
  --case-json /input/case.json \
  --segments /app/output/segments.json \
  --glossary /app/output/glossary.json \
  --bilingual /app/output/bilingual_segments.json \
  --audit /app/output/translation_audit.json \
  --bilingual-md /app/output/bilingual_translation.md \
  --clean-md /app/output/translated_manuscript.md \
  --out /app/output/result.json
```
`build_result_json.py` 内置 SHA-256 审计内容绑定、递归契约校验与单调状态守卫（不可抬高失败状态、不可篡改 `case_id` 或受保护派生字段）；若 `contract_valid: false` 返回 `exit 2`，最多对照 `contract_errors` 补充非受保护契约字段（`--overrides-json`）并重跑 **2 轮**，仍无法满足则保留诚实 `failed` 结果停机。

## 5. 异常处理与边界策略

| 异常情形 | 处理方式 |
|---|---|
| **无文字层扫描页 / 加密 PDF** | `segment_and_extract_terms.py` 在 `source_boundaries` 记明高风险限制，`result.json` 诚实标 `partial` 或 `failed`。 |
| **图片型公式或图片表格** | 在 `translation_notes` 与 `uncertainties` 标注“原文为图像/无文本层”，绝不靠猜测编造译文数值。 |
| **一词多义或原文残缺句子** | 给出首选译法并将备选含义与依据填入 `uncertainties`，自动汇总入核验清单交作者确认。 |
| **用户锁定术语与译文漂移** | `verify_translation.py` 跨标题、摘要、正文、图注与结论自动捕获漂移变体并阻断通过。 |

## 6. 最小调用示例（Example Only）

详见 `<SKILL_DIR>/examples/minimal_translation_example/README.md`。
