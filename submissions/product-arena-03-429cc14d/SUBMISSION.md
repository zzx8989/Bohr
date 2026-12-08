# 作品提交说明（写作04｜参考文献与引用管理）

## 一、好任务：解决什么真实科研痛点

普通大模型（基础 Agent）处理科研引用与多格式文献库时常稳定触发四类痛点：
1. **重复条目失控与误合并**：同一项研究同时以 arXiv 预印本、期刊正式版、BibTeX、RIS 或 CNKI 条目出现，手动删重极易误删同作者同年的 `Part I / Part II` 系列论文；
2. **插删调序后编号错乱**：修改段落或调整图注引用后，正文 `[1]`、`[2-4]`、图注引用与文末文献表脱节、出现断号或漏删未引条目；
3. **格式转换细节失真**：手动将 BibTeX/RIS 转成 `GB/T 7714—2015`、`APA 7` 或 `IEEE`（含顺序编码、著者—出版年、脚注三制式）时，作者大小写、文献类型标识（`[J]`/`[D]`/`[C]`）与卷期页码极易出错；
4. **“挂得不对”与“张冠李戴”**：把一串 `[1-8]` 堆在段末、裸断言缺引用、仅在图注挂引，或正文论断与所引文献主题错配。

本作品升级打造 `reference-and-citation-manager` Skill，紧扣“挂得对、编得顺、收得净、对得上”实现多源去重—预扫描诊断—三制式连锁同步—论断级严格审计端到端确定性闭环。

---

## 二、好作品：核心方法与使用方式

1. **多源解析与可解释去重（`scripts/ingest_and_dedup_bib.py`）**：原生支持 BibTeX、RIS、EndNote Tagged、CNKI 导出及规范文献 JSON（内置非文献 JSON 过滤守卫，绝不被目录内配置文件污染），基于 DOI / arXiv ID / 归一化题名+首作者实现跨版本归并，并以 `near_miss_non_merged` 守卫拦截 `Part I/II` 或同作者同年不同文章的误合并。
2. **草稿引用预扫描与候选匹配（`scripts/pre_scan_draft_citations.py`）**：在编辑前一键定位漏引裸断言（附 Top-3 候选文献排序）、段末堆砌引用、标题挂引、同组重复合并引用与悬空未解析标记，并自动初始化 `claim_citation_links.json` 逐句核验骨架（含词汇重叠度与疑似错配提示）。
3. **正文—图表—文末三制式连锁重排（`scripts/sync_and_format_citations.py`）**：支持 **`numeric`（顺序编码制）、`author-year`（著者—出版年制，自动 `2020a`/`2020b` 消歧）与 `footnote`（脚注制）**，精准输出 `GB/T 7714—2015`、`APA 7`、`IEEE` 标准格式并自动折叠跨版本重复引用。
4. **论断级严格审计与契约组装（`scripts/audit_citation_alignment.py` + `scripts/build_result_json.py`）**：校验编号连续性、正文与文末条目数 1:1 一致性（`BIBLIOGRAPHY_PARITY_MISMATCH`）、可疑/占位 DOI 守卫及论断—文献语义对齐，生成保留全部 `output_contract` 字段的 Harbor `result.json`。

---

## 三、好效果：本地 DeepSeek Harness 真机 Bare vs Skill 对照与回归实测

以下均为本地真实脚本与官方 DeepSeek Harness（`@deepseek-ai/dsh`）同输入对照实测结果（明确标明为本地模拟验证，非平台正式白板分）：

### 1. 同输入真机 Bare DeepSeek vs 本 Skill 量化对照（`dsh-citation-03-sim`）

| 评估维度 | Bare DeepSeek（无 Skill 基线） | 加载 `reference-and-citation-manager`（本 Skill） | 实测增益 |
|---|---|---|---|
| **完成状态与耗时** | `260.09s` **超时终止**（`exit=124`，未生成 `result.json`） | **`186.74s` 零错完结**（`exit=0`，`status=completed`） | 耗时降低 **28.2%**，彻底消除超时 |
| **去重与防误合并审计** | 无去重报告、无合并判据、无 `Part I/II` 防护记录 | 6→5 规范归并：合并 `Gu 2018` 正式版+arXiv 预印本，拦截 `Chen & Liu 2021 Part I/II` 防误合并（`dedup_report.md` + `clean_library.bib`） | 去重决策 100% 可解释 |
| **挂位修正与连锁同步** | 仅输出 2 份半成品草稿，无新旧编号映射 | 拆分双论断句精准挂引、将仅在 Fig.1 题注的 `[3]` 移入正文、折叠 `[1,2]` 重复组并连续重排为 `[1]–[4]`（`GB/T 7714—2015`） | 正文与文末 1:1 严格对齐 |
| **论断一致性与交付完整性** | **无**审计报告、无逐句对齐依据、**无 `result.json`** | `--strict` 审计通过（**0 errors / 0 warnings**，4/4 论断 `supported`），交付全套可追溯产物与合规 `result.json` | 完整闭环可独立复核 |

### 2. 三制式转换、预扫描诊断与错配陷阱回归测试

| 测试项目 | 测试设计 | 实测结果 |
|---|---|---|
| **非文献 JSON 防污染 + 跨格式去重** | 目录混入 `sources.bib`、`cnki_extra.ris` 与 2 份非文献 JSON | 准确忽略非文献 JSON，6 条原始文献归并为 `5` 条规范记录，合并 `1` 簇重复、拦截 `1` 组 `Part I/II` |
| **草稿预扫描诊断**（`pre_scan_draft_citations.py`） | 含标题挂引、漏引裸断言、段末 `[1-4]` 堆砌、重复 `[1,2]` 及悬空 `[99]` | 精准检出 `1` 条漏引裸断言（附候选文献）、`2` 处挂位缺陷、`2` 组重复合并引用、`1` 处悬空 `[99]` 并自动生成 `5` 条论断骨架 |
| **三制式同步格式化**（`sync_and_format_citations.py`） | `numeric / GB/T 7714—2015`、`author-year / APA 7`、`footnote / IEEE` | 三种制式全部折叠重复组并同步输出连续编号 / 著者年消歧 / `[^1]` 脚注 |
| **张冠李戴错配拦截**（`audit_citation_alignment.py`） | 故意将软体爬壁速度论断挂到氮化铝陶瓷静电吸盘文献 | 精准截获 `CLAIM_CITATION_MISMATCH`（`claim_links_mismatched=1`） |
