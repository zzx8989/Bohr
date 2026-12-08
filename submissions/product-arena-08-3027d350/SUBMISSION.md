# 作品提交说明（阅读01｜文献文档解析）

## 一、好任务：解决什么真实科研痛点

在科研文献阅读与后续翻译、问答、知识图谱抽取中，基础 Agent 使用常规纯文本抽取处理真实科研 PDF 时会稳定触发六类高频失效：
1. **双栏串读与 `pypdf` 同栏坐标回跳碰撞**：双栏论文左右栏横向串读，或遇到 InTech/Word 导出的 PDF 时 `pypdf 6.x` 的 `tm[5]` 纵坐标在同栏内发生向上回跳导致前后两段逐词交错；
2. **页眉页脚、旋转水印与题注截断**：期刊页眉、页脚、竖排下载水印与浮动 `Fig.`/`TABLE` 题注打断正文流；
3. **封面页码偏移与奇偶页缺印页码**：出版商封面/条款页导致 PDF 物理页码与论文印刷页码错位，且奇偶交替页眉导致偶数页印刷页码缺失；
4. **复杂表格与跨页续表失真**：含合并单元格（`colspan`）、中间空单元格或跨页续表（`Table X (continued)`）时，朴素提取发生列左移、表头重复与结构丢失；或 IEEE 论文将表格转为矢量曲线/图片导致文本层缺失；
5. **数学符号失真与参考文献断裂**：PUA（`U+F000–U+F0FF`）Symbol 字体输出乱码方块、行内上下标拆行，以及跨行/跨栏参考文献被切碎成孤立片段；
6. **加密与扫描页静默崩溃**：遇到 AES 加密学位论文或无文字层扫描页时程序崩溃或静默空输出。

本作品升级打造 `research-pdf-parser` Skill，实现无预提取答案层前提下“提得全、排得对、拆得清、核得回”的端到端版面感知解析与诚实边界标注。

---

## 二、好作品：核心方法与使用方式

1. **自适应双引擎与底层坐标碰撞修复（`scripts/parse_pdf.py`）**：
   - 优先调用 `fitz`（PyMuPDF，启用原生 `page.find_tables()` 表格网格与高清区域裁剪），无 `fitz` 时无缝降级至纯 `pypdf` 几何坐标引擎（`cm @ tm` `visitor_text` + `/ImX Do` 图像框解析）；
   - **新增 `pypdf 6.x` 同栏 `tm[5]` 坐标回跳碰撞修复器**：检测同栏内纵坐标向上跳回已占用行带时的偏移量并恢复单调阅读流，彻底消除双栏内段落逐词交错；
   - **新增印刷页码单调插值与续行参考文献拼接**：分离封面/条款页并自动补全奇偶页缺失的印刷页码；将无 `[N]` 前缀的跨行/跨栏参考文献自动拼接回前一条完整文献。
2. **复杂表格还原与视觉/OCR 闭环（`scripts/parse_pdf.py` + `scripts/text_clean.py`）**：
   - 支持 PyMuPDF 原生表格网格与纯 `pypdf` 几何列区间聚类对齐（准确保留空单元格与跨列 `colspan` 表头），同步输出 **Markdown 与保留 `colspan` 的结构化 HTML 表格**；
   - 自动拼接跨页续表（去重续页重复表头并保留 `row_pages` 逐行页码溯源）；
   - 对矢量转曲/图片型表格与无文字层扫描页，自动保存高清视觉裁剪 PNG（`--crop-dir`）并在存在 `tesseract` 时自动执行局部 OCR 与后处理（`--ocr-auto`），无法解析处诚实标注 `unparsed_non_text_table`，绝不编造。
3. **原子化极速闭环与基线审计（`scripts/audit_parse.py` + `scripts/build_result_json.py`）**：
   - `parse_pdf.py` + `audit_parse.py` + `build_result_json.py` 一步串联产出全量结构化 JSON/Markdown、与朴素 `pypdf` 的量化对照报告及兼容全格式 `output_contract` 的 Harbor `result.json`。

---

## 三、好效果：本地 DeepSeek Harness 真机 Bare vs Skill 对照与多论文实测

以下均为本地真实科研 PDF 与官方 DeepSeek Harness（`@deepseek-ai/dsh`）同输入对照实测结果（明确标明为本地实测，非平台正式白板分）：

### 1. 同输入真机 Bare DeepSeek vs 本 Skill 量化对照（10 页真实双栏论文 `Liu2013_EC_WallClimbing.pdf`）

| 评估维度 | Bare DeepSeek（无 Skill 基线） | 加载 `research-pdf-parser`（本 Skill） | 实测增益 |
|---|---|---|---|
| **完成状态与耗时** | `260.09s` **超时终止**（`exit=124`，**0 份输出文件**） | **`42.42s` 零错完结**（`exit=0`，`status=completed`） | 提速 **6.1 倍**，彻底消除超时 |
| **执行步数与 Token 成本** | `11` 步半途超时且无任何产物 | **`11` 步 / `167,697` tokens** 全量完结（较优化前 39 步/243.7 万 tokens 步数降 **72%**、Token 降 **93.1%**） | 极低资源开销一次达标 |
| **版面、符号与结构还原** | 未产出结构化正文、表格、公式或 `result.json` | 29 节、106 段零串栏正文（修复第 3 页 `tm[5]` 同栏碰撞）、**8 行 `Table 1`**、18 个编号公式、16 个图注、**14/14 完整续行拼接参考文献**、50 条页眉页脚隔离、PUA 乱码 `214→0`、连字/NBSP `5492→0`、题注截断 `12→0` | `audit_status=pass`，`items_missing_page_provenance=0` |
| **页码映射与契约交付** | 无 `page_map`、无 `result.json` | 隔离封面页并完整还原印刷页 `1–9` 映射；交付 `parsed_document.json/md`、`audit_report.md` 与合规 `result.json` | 100% 可回溯页码与坐标框 |

### 2. 多篇真实科研论文与复杂表格单元测试回归结果

| 文献 / 测试样本 | 朴素 `pypdf` 基线问题（实测） | 加载本 Skill 解析效果（实测） |
|---|---|---|
| **合并单元格 & 跨页续表单元测试** | 空单元格左移串列、跨页续表重复表头断裂 | 几何列对齐精准保空位并生成 `colspan="2"` HTML + Markdown；跨页续表自动合并去重表头并保留 `continued_pages=[4, 5]` |
| `Guo2020_EA_Review.pdf`（16 页 IEEE 双栏综述） | 含 `180` 处连字/空格异常、`146` 处断词、`15` 次题注打断；封面偏移；`TABLE I` 为矢量转曲表 | 输出 `25` 节、`84` 段、`176` 条参考文献；隔离页眉页脚与题注打断归零；诚实标注 `TAB-001` 为 `unparsed_non_text_table`（`status="partial"`） |
| `Gu2018_SoftWallClimbing.pdf`（13 页 Science Robotics） | 含 `73` 处断词、`10` 次题注打断、`T*` 纵坐标跳变、竖排下载水印与 kerning 断字 | 隔离 `83` 条页眉/页脚/旋转水印；重连断词、重建上下标；提取 `20` 节、`25` 条参考文献；kerning 断字显式加 `[KERNING_CHECK]`（`status="completed"`） |
| `J-R型氮化铝陶瓷静电吸盘的设计与制造_牛晨旭.pdf`（69 页加密论文） | 调用 `extract_text()` 直接抛出 `DependencyError` 崩溃 | 缺少解密库时优雅返回 `encrypted_pdf_missing_crypto_dep`（`status="failed"`），无崩溃、无编造 |
