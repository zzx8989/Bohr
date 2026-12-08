# 作品提交说明（写作04｜参考文献与引用管理）

## 一、好任务：解决什么真实科研痛点

普通大模型处理科研引用与多格式文献库时常触发四类痛点：
1. **重复条目失控与误合并**：同一个工作同时以 arXiv 预印本、期刊正式版、BibTeX、RIS 或 CNKI 中文条目出现，手动删重容易误删同作者同年的 `Part I / Part II` 系列文章；
2. **插删调序后编号错乱**：修改段落或增加图注引用后，正文 `[1]`、`[2-4]`、图注引用与文末文献表脱节或出现断号；
3. **格式转换细节失真**：手动把 BibTeX/RIS 转成 `GB/T 7714—2015` 时，经常出错作者大小写（`GU G, ZOU J, ZHAO R, et al.`）、文献类型标识（`[J]`/`[D]`/`[C]`）与卷期页码格式；
4. **“挂得不对”与“张冠李戴”**：把一串 `[1-8]` 堆在段末、裸断言缺引用，或所引文献主题与正文论断不匹配。

本作品打造 `reference-and-citation-manager` Skill，紧扣“挂得对、编得顺、收得净、对得上”实现全流程自动化。

---

## 二、好作品：核心方法与使用方式

1. **多源解析与可解释去重（`scripts/ingest_and_dedup_bib.py`）**：原生支持 BibTeX、RIS、EndNote Tagged、CNKI 导出及 JSON，基于 DOI / arXiv ID / 归一化题名+首作者实现跨版本自动归并（保留正式版卷期页并保留预印本溯源），同时内置 `near_miss_non_merged` 防误合并守卫（拦截同作者同年不同题或 `Part I/II`）。
2. **正文—图表—文末连锁重排与多规范格式化（`scripts/sync_and_format_citations.py`）**：自动识别正文、图注、表注、附录中的 Markdown `[1]`、`^[1]^` 与 LaTeX `\cite{}`，自动折叠已归并的重复引用并按首次出现顺序重排 `1..N`，或按 `author-year` 排序消歧（`2020a`/`2020b`）；精准渲染 `GB/T 7714—2015`、`APA 7`、`IEEE` 格式。
3. **引用位置与论断对齐审计（`scripts/audit_citation_alignment.py` + `scripts/build_result_json.py`）**：检测悬空引用、编号断号、段末堆砌引用、无文献支撑的既往研究断言及论断—文献主题错配，输出 `citation_audit.md` 与 Harbor `result.json`。

---

## 三、好效果：混排文献库、连锁重排与错配拦截实测结果

以下均为本地脚本实测结果（非平台白板分）：

| 测试项目 | 测试设计 | 实测结果 |
|---|---|---|
| **BibTeX + RIS 中英混排去重**（`ingest_and_dedup_bib.py`） | 6 条原始条目（含 `Gu2018` arXiv 预印本+期刊重复、`Chen 2021 Part I/II` 同作者同年系列论文、`Liu2013` RIS、`牛晨旭 2022` 中文学位论文） | 成功归并为 `5` 条规范记录：合并 `1` 对跨版本重复并保留 `arXiv:1805.00001` 溯源，通过 `near_miss_non_merged` 拦截 `1` 对 `Part I/II` 防误合并（`0` 条误合并） |
| **乱序草稿连锁重排与多格式输出**（`sync_and_format_citations.py`） | 草稿含乱序 `[4]`、`[1, 2]`（同篇正刊+预印本）、`[5]` 及图注 `[3]`，并含 1 条未引用条目 | 自动折叠 `[1, 2]` 重复组、重排正文 `3` 处与图注 `1` 处编号为连续 `[1]-[4]`、剔除未引条目 `Part II`，正确输出 `GB/T 7714—2015`（含 `[J]`/`[D]` 与 `GU G, ... et al.`）及 `APA 7` 著者-出版年版本 |
| **论断对齐审计与错配拦截**（`audit_citation_alignment.py`） | 正向 3 条论断对齐 + 反例故意把软体爬壁速度挂到陶瓷静电吸盘文献 | 正向 `--strict` `0` 错误通过（`honest_status="completed"`）；反例精准拦截 `CLAIM_CITATION_MISMATCH`（`claim_links_mismatched=1`） |
