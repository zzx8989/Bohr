---
name: structured-literature-notes
description: >-
  Generate section-aligned, provenance-anchored, comparable literature notes
  from research papers (PDF, JATS XML, LaTeX, JSON, Markdown). Extracts native
  section hierarchy and valid anchors (P-xxxx, SEC-xxx, FIG-xxx, TAB-xxx),
  enforces original argumentative order and validity preconditions, verifies
  every quantitative claim against bound source anchors, renders reusable
  Markdown paper cards and JSONL knowledge units, and builds Harbor result.json.
---

# 文献总结与结构化笔记 Skill（`structured-literature-notes`）

本 Skill 用于将真实科研论文转化为**对得上、留得住、找得回、用得上**的结构化阅读笔记：严格遵循原论文自身章节骨架与论证顺序，保留让结论成立的前提条件与未报告边界，为每条摘要、卡片结论和知识点绑定可回查的段落/页码/图表锚点，并导出可直接用于多篇对比与知识检索的 Markdown 卡片与 JSONL 知识点库。

## 1. 适用范围与触发条件

当遇到以下任意任务时启用本 Skill：
- 在 Harbor 评测环境中运行 `阅读10｜文献总结与结构化笔记`（读取 `/input/case.json`、`task.md` 及真实论文，输出至 `/app/output/`）；
- 需要把科研论文整理为“研究问题—数据/试样—方法—前提条件—发现—局限—未报告项”可横向比较的论文卡片；
- 需要按原论文真实章节顺序提炼要点与节间承接关系，或抽取带规范术语别名、适用条件与原文锚点的可检索知识点库。

## 2. 输入与输出规范

### 输入
- **Harbor 环境**：`/input/case.json`、`task.md` 及 `/input/` 下的论文文件（支持 `.pdf`、JATS `.xml`、`.tex`、`.json`、`.md`、`.txt`）。
- **本地模式**：用户指定的科研论文路径。

### 输出（Harbor 环境写入 `/app/output/`；本地模式写入指定输出目录）
1. **`literature_notes.json`**：结构化笔记核心数据（含 `paper_metadata`、`paper_card`、`section_summaries`、`knowledge_units`）。
2. **`literature_notes.md` & `knowledge_units.jsonl`**：人类易读的横向对比卡片+原序章节论证流+可检索知识点索引表，以及可直接导入检索/分析脚本的扁平 JSONL 知识点库。
3. **`notes_audit.json` & `notes_audit.md`**：四维可核验审计报告（检查核心章节覆盖、顺序一致性、锚点存在性及数值原文匹配）。
4. **`result.json`**（Harbor 契约必需）：保留 `/input/case.json` 全部 `output_contract` 字段和 `case_id`，写入诚实状态（`completed` / `partial` / `failed`）及全套证据边界。

## 3. 依赖与路径约定

- **Python 环境**：Python 3.9+（`audit_notes.py`、`render_notes.py`、`build_result_json.py` **仅依赖 Python 标准库**；`parse_paper_structure.py` 处理 `.pdf` 时优先调用预装 `fitz` 或纯 `pypdf` 几何坐标引擎，也可联动 `pdftotext`）。
- **路径规则**：设 `<SKILL_DIR>` 为当前读取到本 `SKILL.md` 所在的真实目录（可能位于 `/skills/weekly-skill`、`/app/submission` 或 `.dsh/skills/structured-literature-notes`），**无需先通读 `.py` 源码实现**——直接按以下 4 步命令行执行即可节约请求轮数。

## 4. 标准执行流程（4-Step Fast Closed-Loop Workflow）

> **预算保护策略（64 请求 / 900 秒限制）**：步骤 2 编写 `/app/output/literature_notes.json` 时，面对长篇 PDF 请先按一级大纲节（`sections`）分批写入卡片与核心章节笔记，并在完成主要章节后尽早运行步骤 3–4 生成 `literature_notes.md`、`knowledge_units.jsonl` 与 `result.json`（保留 `output_contract` 与 `case_id`）。

### 步骤 1：抽取原论文骨架与有效锚点索引
读取 `/input/case.json` 与 `task.md` 后直接运行：
```bash
python "<SKILL_DIR>/scripts/parse_paper_structure.py" \
  --input /input/<target_paper> \
  --out /app/work/paper_skeleton.json \
  --out-md /app/work/paper_skeleton.md
```
查看 `paper_skeleton.json` 中的 `sections`（原生顺序）、`paragraphs`（`P-xxxx` 及页码/行号）、`figures_and_tables`、`quantitative_candidates`、`condition_and_limit_candidates` 及 `skeleton_warnings`。

### 步骤 2：按原论文骨架编写结构化笔记 `literature_notes.json`
参照 `<SKILL_DIR>/templates/literature_notes_template.json` 填写 `/app/output/literature_notes.json`：
- **对得上**：`section_summaries` 严格按 `paper_skeleton.json` 中 `sections` 的先后顺序覆盖所有核心章节，写明 `argument_role` 与 `transition_to_next`；
- **留得住**：填全 `paper_card` 七大要素（含 `validity_preconditions` 成立前提与 `unreported_items`），明确标注 `machine_verified` 与 `not_reported`/`needs_manual_check`；
- **找得回**：每条笔记仅引用 `valid_anchor_index` 中真实存在的 `P-xxxx`/`SEC-xxx`/`FIG-xxx`/`TAB-xxx` 锚点，严禁在无依据处编造数值；
- **用得上**：将重要概念、变量、方法、定量结论拆成带 `aliases` 与 `conditions` 的 `knowledge_units`。

### 步骤 3：四维审计与迭代修正
运行 `<SKILL_DIR>/scripts/audit_notes.py`：
```bash
python "<SKILL_DIR>/scripts/audit_notes.py" \
  --skeleton /app/work/paper_skeleton.json \
  --notes /app/output/literature_notes.json \
  --out-json /app/work/notes_audit.json \
  --out-md /app/output/notes_audit.md \
  --strict
```
若存在章节顺序错位、遗漏核心章节、锚点不存在或定量数值在绑定锚点原文中找不到，根据 `notes_audit.md` 回查原文修正直至 `error_count == 0`。

### 步骤 4：渲染复用产物并组装 Harbor `result.json`
```bash
python "<SKILL_DIR>/scripts/render_notes.py" \
  --notes /app/output/literature_notes.json \
  --skeleton /app/work/paper_skeleton.json \
  --audit /app/work/notes_audit.json \
  --out-md /app/output/literature_notes.md \
  --out-jsonl /app/output/knowledge_units.jsonl

python "<SKILL_DIR>/scripts/build_result_json.py" \
  --case-json /input/case.json \
  --skeleton /app/work/paper_skeleton.json \
  --notes /app/output/literature_notes.json \
  --audit /app/work/notes_audit.json \
  --notes-md /app/output/literature_notes.md \
  --jsonl /app/output/knowledge_units.jsonl \
  --out /app/output/result.json
```

## 5. 异常处理与边界策略

| 异常情形 | 处理方式 |
|---|---|
| **扫描无文字层 / 加密 PDF** | `parse_paper_structure.py` 在 `skeleton_warnings` 写入高风险警告，诚实标记不可读页码，`result.json` 状态设为 `partial` 或 `failed`。 |
| **矢量转曲 / 图片型表格** | 保留题注 `TAB-xxx` 与抽取状态警告，把未读出数值记入 `paper_card.unreported_items`（`not_reported`），绝不猜填数值。 |
| **超长文 / 多语言混排** | 按 `sections` 骨架分节归纳，保留跨栏重组后的精确 `P-xxxx` 定位。 |

## 6. 最小调用示例（Example Only）

详见 `<SKILL_DIR>/examples/minimal_notes_example/README.md`。
