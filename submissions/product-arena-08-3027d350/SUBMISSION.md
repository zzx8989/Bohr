# 作品提交说明（阅读01｜文献文档解析）

## 一、好任务：解决什么真实科研痛点

在科研文献阅读与后续翻译、问答、知识图谱抽取中，直接使用传统纯文本提取工具处理真实科研 PDF 会稳定触发五类高频失效：
1. **双栏串读与题注截断**：双栏论文左右两栏同一水平线被横向拼成一句，跨栏/浮动的 `Fig.` 与 `TABLE` 题注插进正在阅读的句子中间；
2. **页眉页脚与旋转水印混入**：期刊页眉（如 `IEEE TRANSACTIONS...`）、页脚与侧边竖排下载水印（如 `Downloaded from https://...`）打断正文流；
3. **页码错乱**：出版商封面页或条款页导致 PDF 物理页码与论文实际印刷页码发生偏移；
4. **数学符号与表格失真**：老旧 PDF 的 Private Use Area（`U+F000–U+F0FF`）Symbol 字体输出乱码方块，行内上下标被拆行，或 IEEE 论文将表格正文转为矢量曲线/图片导致文本层完全缺失；
5. **加密与异常静默失败**：遇到 AES 加密学位论文或无文字层扫描页时程序崩溃，或以静默空输出掩盖缺失。

本作品围绕上述真实痛点打造 `research-pdf-parser` Skill，目标是在无预提取答案层的前提下，输出“提得全、排得对、拆得清、核得回”的结构化 JSON 与 Markdown，并在缺失处诚实标注可核验边界。

---

## 二、好作品：核心方法与使用方式

### 1. 架构与关键流程
- **环境探测与自适应后端（`scripts/probe_env.py` + `scripts/parse_pdf.py`）**：优先探测容器/本机中的 `fitz`（PyMuPDF），无 `fitz` 时自动无缝降级为纯 `pypdf` 几何坐标引擎（`cm @ tm` `visitor_text` + 内容流 `/ImX Do` 图像 placement 解析）；可选联动 `pdftoppm` + `tesseract`（`--ocr`）处理扫描页与非文本表格区域。
- **版面重构与页码隔离**：按页识别封面/条款页与印刷页码形成 `page_map`；过滤高频页眉页脚与旋转水印；基于跨度 `x0` 列簇估计栏间留白 `gutter_x` 与跨栏带（XY-Cut），按栏序重建段落并处理跨栏/跨页断词合并。
- **科学符号与表格双路处理（`scripts/text_clean.py`）**：恢复 PUA Symbol 数学/希腊字母、归一化连字与 `\xa0`、利用字号与基线偏移重建行内上下标、保守标注显式 kerning 断字；同时支持多列/紧凑键值文本表格提取，并在检测到“有 `TABLE` 题注但无文本行且下方存在大留白/重叠图像”时诚实标记 `unparsed_non_text_table`。
- **基线审计与 Harbor 组装（`scripts/audit_parse.py` + `scripts/build_result_json.py`）**：自动运行与同文档原生 `pypdf` 朴素抽取的量化对照，并生成保留 `/input/case.json` 全部 `output_contract` 字段的 `/app/output/result.json`。

### 2. 调用方式与最小示例
完整 CLI 调用步骤与纯文本合成双栏示例见 `README.md` 与 `examples/minimal_pdf_parsing_example/`。

---

## 三、好效果：真实科研论文迭代与基线对照结果

我们在本地 4 篇真实静电吸附领域科研文献（涵盖 IEEE 期刊综述、Science Robotics 论文、IJARS 论文与加密中文学位论文）及 1 份合成双栏示例上进行了多轮迭代测试与 `audit_parse.py` 量化对照（均为本地真实运行结果，非平台评测白板分）：

| 文献样本 | 朴素 `pypdf` 基线问题（实测） | 加载本 Skill 解析效果（实测） |
|---|---|---|
| `Guo2020_EA_Review.pdf`（16 页 IEEE 双栏综述） | 含 `180` 处连字/空格异常、`146` 处断词、`15` 次题注句中打断；封面页导致印刷页码偏移；`TABLE I` 为矢量转曲表无文本行 | 输出 `25` 节、`86` 段、`176` 条参考文献；隔离 `18` 条页眉页脚；重连 `149` 处断词、重建 `77` 处上下标；`0` 次题注句中打断；诚实标注 `TAB-001` 为 `unparsed_non_text_table`（`status="partial"`） |
| `Liu2013_EC_WallClimbing.pdf`（10 页 IJARS 双栏论文） | 含 `214` 个 PUA 乱码符号、`5492` 处 `\xa0`/连字、`12` 次题注打断；`pypdf layout` 模式第 2 页返回空 | 恢复 `180` 个 PUA 数学符号（正文残余 `0`）、清除 `5492` 处字符异常；抽取 `29` 节、`18` 个编号公式、`21` 条参考文献，完整抽取 `Table 1` 全部 `8` 行参数（`status="completed"`） |
| `Gu2018_SoftWallClimbing.pdf`（13 页 Science Robotics） | 含 `73` 处断词、`10` 次题注打断、`T*` 导致坐标跳变、侧边竖排下载水印与 kerning 断字 | 隔离 `83` 条页眉/页脚/旋转水印；重连 `66` 处断词、重建 `37` 处上下标；提取 `18` 节、`20` 图注、`25` 条参考文献；对 kerning 断字行显式加 `[KERNING_CHECK]` 提示（`status="completed"`） |
| `J-R型氮化铝陶瓷静电吸盘的设计与制造_牛晨旭.pdf`（69 页加密学位论文） | 直接调用 `extract_text()` 抛出 `DependencyError` 崩溃 | 在缺少 `cryptography` 时优雅捕获加密特征并返回结构化边界 `encrypted_pdf_missing_crypto_dep`（`status="failed"`），无崩溃、无编造 |
| `demo_paper.pdf`（最小合成双栏示例） | `1` 处断词、`1` 次题注打断、未分离表与公式 | 完整提取 `3` 节、`1` 表、`1` 公式、`1` 页眉隔离（`audit_status="pass"`） |
