# 作品提交说明（阅读10｜文献总结与结构化笔记）

## 一、好任务：解决什么真实科研痛点

普通大模型做文献总结时常常输出“好看但不可用”的通篇摘要，存在四类实际障碍：
1. **脱离原论文论证结构**：强行套用通用八股模板，打乱了原论文章节先后顺序，丢失节间论证承接关系；
2. **丢失成立前提条件**：记了结论数值（如“吸附压强 15.8 kPa”），却丢掉了让结论成立的条件（如“40% RH、3.2 kV DC、光滑玻璃”），导致跨篇横向比较失效；
3. **无细粒度锚点、数字易脑补**：只写“本文提出了…”，没有精确页码、节号与段落锚点；
4. **不可检索复用**：输出一段纯文本而非结构化卡片与可检索知识点库。

本作品开发 `structured-literature-notes` Skill，紧扣“对得上、留得住、找得回、用得上”，打通骨架提取—结构化卡片与原序笔记—锚点数值审计—Markdown/JSONL 导出闭环。

---

## 二、好作品：核心方法与使用方式

1. **论文骨架与有效锚点提取（`scripts/parse_paper_structure.py`）**：支持 PDF（`fitz`/`pypdf` 双栏与 PUA 修复）、JATS XML、LaTeX、JSON 与 Markdown，原样提取 `sections` 论证顺序、带页码/行号的 `P-xxxx` 段落锚点、`FIG-xxx`/`TAB-xxx` 别名表，以及定量与前提边界候选句。
2. **四维确定性审计（`scripts/audit_notes.py`）**：
   - **对得上**：核查 `section_summaries` 是否按原论文 `sections` 顺序覆盖核心章节并说明 `argument_role` 与 `transition_to_next`；
   - **留得住**：核查 `paper_card` 七大要素（含 `validity_preconditions` 与 `unreported_items`）及机审/未报告属性；
   - **找得回**：校验每条记录的锚点均真实存在于 `valid_anchor_index`，且定量数值均存在于绑定锚点原文中；
   - **用得上**：校验 `knowledge_units` 的检索字段与规范术语去重。
3. **复用渲染与 Harbor 组装（`scripts/render_notes.py` + `scripts/build_result_json.py`）**：输出横向对比卡片与原序笔记 `literature_notes.md`、扁平可检索 `knowledge_units.jsonl` 及 Harbor 合规 `result.json`。

---

## 三、好效果：最小示例、反例拦截与真实论文实测结果

以下均为本地脚本实测输出（非平台白板分）：

| 测试对象 | 验证动作 | 实测结果 |
|---|---|---|
| **最小结构化笔记示例**（`examples/minimal_notes_example/literature_notes_pass.json`） | `parse_paper_structure.py` + `audit_notes.py --strict` + `render_notes.py` + `build_result_json.py` | 核心章节覆盖 `100.0%`、锚点及数值核验 `14/14`（`100.0%`）、导出 `4` 条可检索 JSONL 知识点与 `1` 条未报告边界（`honest_status="completed"`） |
| **反例拦截测试**（`literature_notes_trap.json`） | 故意打乱章节顺序、删除核心章节、塞入伪造锚点 `P-9999` 与脑补数值 `99.9` | `audit_notes.py` 精准捕获 `3` 条严重错误（`SECTION_ORDER_VIOLATION`、`MISSING_CORE_SECTIONS`、`NONEXISTENT_ANCHOR`） |
| **真实论文 `Gu2018_SoftWallClimbing.pdf`（13 页）** | 全文骨架抽取 + 13 核心节原序总结 + 卡片/知识点 `--strict` 审计 | 抽取 `18` 节（`15` 核心节）、`149` 段、`17` 图注、`1` 表、`47` 定量候选与 `7` 前提边界候选；笔记审计 `21/21`（`100.0%`、`0` errors），核心章节原序覆盖 `100.0%`，导出 `13` 节摘要与 JSONL 知识点（`honest_status="completed"`） |
| **真实论文 `Liu2013_EC_WallClimbing.pdf`（10 页）** | 全文骨架与有效锚点抽取 | 抽取 `24` 节（`21` 核心节）、`79` 段、`15` 图注、`1` 表（含 8 行数据）、`17` 定量候选与 `6` 前提边界候选 |
