# 最小参考文献去重、重排与对齐核验示例（Example Only）

> **重要声明**：本目录所有示例与结果仅用于接口演示与闭环自检（**Example Only / 非平台正式测评案例结果**）。

- `bib_inputs/sources.bib` & `bib_inputs/cnki_extra.ris.txt`：混合了 BibTeX 与 RIS 导出条目（`.ris.txt` 满足平台文本资源后缀要求，脚本自动按 `TY  -` 识别为 RIS），故意包含：
  1) 预印本（arXiv）与正式期刊版（`Gu2018`）重复条目；
  2) 同第一作者同年份不同两篇论文（`Chen 2021 Part I` vs `Chen 2021 Part II`）用于测试防误合并；
  3) 中文知网学位论文条目（`牛晨旭 2022`）用于测试中英文混排 `GB/T 7714—2015` 格式化。
- `draft_messy.md`：包含乱序编号 `[3]`、`[1]`、合并重复引用 `[2, 4]`（其中一条为预印本重复项）、图注引用以及未被引用的冗余条目。
- `claim_links_pass.json` & `claim_links_trap.json`：分别演示论断匹配通过与张冠李戴错配拦截。
