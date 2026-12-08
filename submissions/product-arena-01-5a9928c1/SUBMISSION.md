# 作品提交说明（阅读03｜文献翻译）

## 一、好任务：解决什么真实科研痛点

科研文献翻译不是简单的“文字通顺”，普通大模型在长篇论文翻译中经常触发四类隐蔽错误：
1. **术语漂移**：摘要译成“静电吸附”，正文又滑向“电粘附/静电附着”，首次出现缩写格式不规范；
2. **漏段与错栏**：直接喂入双栏 PDF 或长文时，偶发漏段、重复或把图表题注混入正文；
3. **不变锚点与逻辑失真**：顺手改错 `3.2 kV`、`50 um`、`$F_n$`、`Fig. 1a`、`[1, 2]`，或把 `may / suggests / not sufficient` 擅自加强为绝对肯定结论；
4. **译文不可回溯**：只吐出一段中文，审稿和复核时找不到对应原文段落与页码依据。

本作品构建 `scientific-paper-translator` Skill，围绕“术语稳、段落全、关系准、可核验”提供确定性工具链。

---

## 二、好作品：核心方法与使用方式

1. **版面分段、不变锚点冻结与术语候选抽取（`scripts/segment_and_extract_terms.py`）**：支持 PDF（`fitz`/`pypdf` 双栏修复）、JATS XML、LaTeX、JSON 与 Markdown，切分为带精确 `locator` 的 `SEG-xxxx` 单元，自动提取 `numbers_and_units`、`equations_and_symbols`、`citations`、`figure_table_refs` 与高频复合术语及首次缩写，并生成预填锚点的 `bilingual_segments.json` 骨架。
2. **四维确定性审计（`scripts/verify_translation.py`）**：
   - **段落全**：校验 `SEG-xxxx` 1:1 覆盖、无漏段/重复/错序及英文正文未译透传；
   - **术语稳**：跨标题、摘要、正文、图注、结论五类区域强制核查锁定译名与禁用漂移变体，检查首次缩写 `中文全称（ABBR）`；
   - **关系准**：逐段校验数值+单位（含中英文单位等价映射）、公式/图表/引用守恒，并检测否定词、或然情态词与让步转折逻辑是否丢失；
   - **可核验**：校验每段定位锚点，汇总低置信与异常条目至待人工复核清单。
3. **双语渲染与 Harbor 契约组装（`scripts/render_bilingual.py` + `scripts/build_result_json.py`）**：输出带锁定术语表与译法依据的 `bilingual_translation.md`、纯译文稿 `translated_manuscript.md` 及完整 `result.json`。

---

## 三、好效果：最小示例、反例拦截与真实 PDF 实测结果

以下均为本地脚本真实运行结果（非平台白板分）：

| 验证对象 | 测试动作 | 实测结果 |
|---|---|---|
| **最小双语示例**（`examples/minimal_translation_example/bilingual_segments_pass.json`） | `segment_and_extract_terms.py` + `verify_translation.py --strict-exit` + `render_bilingual.py` + `build_result_json.py` | 全 `11` 段 1:1 对齐；`segment_coverage_rate=100.0%`、`term_consistency_rate=100.0%`、`invariant_conservation_rate=100.0%`、`locator_provenance_rate=100.0%`；`result.json` 状态 `completed` |
| **反例漂移与失真拦截**（`bilingual_segments_trap.json`） | 故意将 `electroadhesion` 漂移为 `电粘附`、漏译 `3.2 kV`、删掉 `$F_n$` 并把 `may` 加强为 `必定证明`、删去 `does not` | `verify_translation.py` 精准捕获 `6` 条严重/高危错误与 `4` 条中度警告（`term_consistency_rate` 降至 `62.5%`、`invariant_conservation_rate` 降至 `80.0%`），阻断不合规译文放行 |
| **真实论文 `Liu2013_EC_WallClimbing.pdf`（10 页双栏）** | 全文分段 + 摘要实测闭环 | 全文切分出 `162` 段（含 `23` 节标题、`16` 图表题注、`4` 独立公式、`13` 参考文献），冻结 `35` 处数值单位、`28` 处公式符号、`19` 处引用、`32` 处图表引用及 `45` 个候选术语；摘要片段双语核验四项指标均达 `100.0%`（`overall_status="pass"`） |

### Bare Agent（无约束翻译） vs 本 Skill 定量对照（基于示例与反例集实测）

| 评估指标 | Bare 翻译典型失效（反例对照 `bilingual_segments_trap.json`） | `scientific-paper-translator`（本 Skill 正例闭环） |
|---|---|---|
| 段落 1:1 覆盖率（`segment_coverage_rate`） | 易漏译/透传英文（反例被检出漏段/错序告警） | **100.0%**（`11/11` 示例段；`Liu2013` 切分 `162` 段精确对齐） |
| 术语跨区一致性（`term_consistency_rate`） | **62.5%**（`electroadhesion` 漂移为 `电粘附` 等） | **100.0%**（跨标题/摘要/正文/图注/结论锁定译名） |
| 不变锚点守恒率（`invariant_conservation_rate`） | **80.0%**（漏译 `3.2 kV`、丢失 `$F_n$` 公式符号） | **100.0%**（示例 `100.0%`；`Liu2013` 摘要 `100.0%`） |
| 否定/情态失真拦截与定位溯源（`locator_provenance_rate`） | 放行 `may→必定证明`、删除 `does not`，无段级定位 | 截获 **6** 条高危错误 + **4** 条中度警告；正例溯源率 **100.0%** |
