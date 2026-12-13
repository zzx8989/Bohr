# 最小参考文献去重、重排与对齐核验示例（Example Only）

> **重要声明**：本目录所有示例与结果仅用于接口演示与闭环自检（**Example Only / 非平台正式测评案例结果**）。

- `bib_inputs/sources.bib` & `bib_inputs/cnki_extra.ris.txt`：混合了 BibTeX 与 RIS 导出条目（`.ris.txt` 满足平台文本资源后缀要求，脚本自动按 `TY  -` 识别为 RIS），故意包含：
  1) 预印本（arXiv）与正式期刊版（`Gu2018`）重复条目；
  2) 同第一作者同年份不同两篇论文（`Chen 2021 Part I` vs `Chen 2021 Part II`）用于测试防误合并；
  3) 中文知网学位论文条目（`牛晨旭 2022`）用于测试中英文混排 `GB/T 7714—2015` 格式化。
- `draft_messy.md`：包含乱序编号 `[4]`、`[5]`、`[3]`、合并重复引用 `[1, 2]`（其中一条为预印本重复项）、图注引用以及未被引用的冗余条目（`Chen 2021 Part II`）。
- `example_case.json`：仅作自检演示用的模拟 `case.json`（含 `output_contract` 示例结构，非正式题面）。
- `claim_links_pass.json` & `claim_links_trap.json`：分别演示全覆盖论断对齐通过与错配拦截（注：`claim_links_trap.json` 用于验证审计器对已标定 `topic_mismatch` 判定的确定性阻断，而非替代无标注语义判别）。
