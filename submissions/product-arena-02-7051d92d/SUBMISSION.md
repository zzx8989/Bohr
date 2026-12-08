# 作品提交说明（写作02｜学术语言润色）

## 一、好任务：解决什么真实科研痛点

普通大模型做学术润色时最危险的不是“改得不够好”，而是“改坏了原作者的事实与认识论边界”：
1. **擅自升级断言强度（Claim Inflation）**：删掉 `may / suggest / preliminary / 在干态条件下`，把试探性发现或条件结论改成 `proves / demonstrates / 彻底消除`；
2. **顺手改错硬事实**：整段重写导致 `3.0 kV`、`< 55% RH`、`$F_n$`、`\cite{...}`、`Fig. \ref{...}` 丢失或变形；
3. **跨章节术语漂移**：同一稿件里混用 `electro-adhesion` 与 `Electroadhesion`，或缩写未在首次出现时规范定义；
4. **整段重写不可核对**：只给最终润色文本，不说明每句改了哪里、属于哪类修改、为什么改。

本作品构建 `academic-language-polisher` Skill，紧扣“改得对、说得像、没改坏、讲得清”，提供**无损切句与锚点冻结 → 最小编辑与五语域适配 → 限定强度与事实守恒审计 → 逐句对照渲染**闭环工具链。

---

## 二、好作品：核心方法与使用方式

1. **无损块分解与保护锚点冻结（`scripts/pre_scan_manuscript.py`）**：支持 Markdown、LaTeX `.tex` 与纯文本，100% 透传保留代码块、`\begin{equation}` 等结构，抽取每句的 `numbers_and_units`、`formulas`、`citations`、`cross_refs`、认识论情态三级基线（Level 1 弱或然 / Level 2 条件相关 / Level 3 强因果）及五语域（`journal_paper` / `grant_proposal` / `thesis` / `rebuttal` / `abstract`）风格诊断。
2. **保真度与防断言升级审计（`scripts/audit_polish_fidelity.py`）**：逐句核验保护锚点 100% 守恒、禁止 Level 1/2 升格为 Level 3、禁止丢失否定词、核查锁定术语与禁用变体，并强制每条改句填写规范 `edit_types` 与 `rationale`。
3. **无损重构与双通道交付（`scripts/render_polished_outputs.py` + `scripts/build_result_json.py`）**：仅替换被修订句子重构完整可编辑稿件，同步生成逐句对照表 `sentence_edit_ledger.md`、术语核查表 `terminology_sheet.md`、作者确认清单 `author_confirmation_list.md` 与 Harbor `result.json`。

---

## 三、好效果：最小示例、陷阱拦截与真实立项底稿实测结果

以下均为本地脚本真实运行结果（非平台白板分）：

| 验证样本 | 测试内容 | 实测结果 |
|---|---|---|
| **LaTeX 最小润色示例**（`examples/minimal_polish_example/draft_paper.tex`） | 修正主谓一致、`huge/obviously/revolutionary` 宣传化用词及 `electro-adhesion` 漂移，保留 `\cite`、`\ref`、`$F_n$`、`may` 与 `< 55% RH` | `--strict` 审计通过（`0` errors, `0` warnings）；`3/3` 句修订，`6/6`（`100.0%`）硬事实锚点守恒、术语一致率 `100.0%`、理由完备率 `100.0%`，`honest_status="completed"` |
| **断言升级与改坏反例测试**（`polish_ledger_trap.json`） | 故意将 `may` 删改升级为 `proves`、篡改 `3.0 kV` 为 `3.5 kV`、使用禁用变体 `electro-adhesion` 并删去否定词 `does not` | `audit_polish_fidelity.py` 精准捕获 `4` 条阻断错误（`CLAIM_INFLATION_L1_TO_L3`、`DROPPED_OR_ALTERED_NUMBERS_AND_UNITS`、`TERMINOLOGY_DRIFT`、`NEGATION_DROPPED`），锚点守恒降至 `83.3%`、术语一致降至 `50.0%` |
| **真实 SRTP 立项技术底稿**（`../srtp_pad/antigravity.md`，`grant_proposal` 语域） | 全文 `47` 句预扫描与最小编辑修订 | 冻结并 `94/94`（`100.0%`）完整守恒 `56` 处数值单位、`35` 处公式与 `3` 处引用；保留 `45` 句原样不动，仅最小修订 `2` 处问题句，审计通过（`0` errors, `honest_status="completed"`） |
