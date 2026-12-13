---
name: research-pdf-parser
description: >-
  Layout-aware, provenance-preserving scientific PDF parser for double-column
  papers, complex tables (PyMuPDF native table grids, column-aligned colspan
  HTML/Markdown, cross-page continued table stitching), equations, references,
  and degraded/encrypted documents. Detects cover-page offsets and interpolates
  printed page maps, isolates running headers/footers and rotated watermarks,
  repairs pypdf 6.x same-column y-reset collisions, stitches wrapped references,
  recovers PUA Symbol glyphs and inline sub/superscripts, saves high-DPI visual
  crops and auto-OCRs non-text tables/scanned pages when available without
  fabricating data, and builds Harbor-compliant result.json.
---

# 科研 PDF 文献文档解析 Skill（`research-pdf-parser`）

本 Skill 用于将真实科研 PDF（单栏/双栏论文、含合并单元格/跨页续表与编号公式的期刊文章、含封面偏移或加密限制的学位论文）解析为**提得全、排得对、拆得清、核得回**的结构化 JSON 与可继续阅读/计算的 Markdown（附带保留合并单元格的 HTML 表格与非文本区域高清视觉裁剪），并对每个元素保留物理页码、论文印刷页码与几何坐标定位；对矢量转曲表格、图片型表格、加密 PDF 与扫描页如实标注边界，**绝不靠猜测补齐**。

## 1. 适用范围与触发条件

当遇到以下任意任务时启用本 Skill：
- 在 Harbor 评测环境中运行 `阅读01｜文献文档解析`（读取 `/input/case.json`、`task.md` 及真实 PDF，输出至 `/app/output/`）；
- 解析双栏/多栏科研论文，修正跨栏串读、`pypdf` 同栏坐标碰撞、页眉页脚/旋转水印混入正文、图表题注在句中截断、跨行连字符断词与连字（ligature）失真；
- 提取复杂表格（PyMuPDF 原生表格网格 / 几何列聚类对齐 + `colspan` HTML/Markdown + 跨页续表自动拼接）、多级章节、编号公式（PUA Symbol 字体与上下标恢复）与续行拼接的完整参考文献，或诚实处理加密/扫描 PDF 边界。

## 2. 依赖与极速预算铁律（Harbor 64 请求 / 900 秒限制）

- **解析后端自适应链**：Python 3.9+；`parse_pdf.py` 启动时自动探测环境，优先调用 `fitz`（PyMuPDF，启用原生 `find_tables()` 与高清裁剪）并自动降级至纯 `pypdf` 几何坐标引擎（内置 `pypdf 6.x` origin-call 坐标回填、同栏 `tm[5]` 坐标回跳修复与 `/ImX Do` 图像框解析）；若缺失所有 PDF 后端或输入空/损坏文件，则输出结构化 `status="failed"` JSON 而非崩溃；加 `--ocr-auto` 时在容器装有 `tesseract` 时自动执行局部裁剪 OCR 与后处理。
- **路径与极速执行纪律**：
  - 设 `<SKILL_DIR>` 为当前读取到本 `SKILL.md` 所在的真实目录（可能位于 `/skills/weekly-skill`、`/app/submission` 或 `.dsh/skills/research-pdf-parser`）。
  - **严禁探索 Skill 目录、探环境或装包**：禁止列举 `<SKILL_DIR>`、禁止先跑 `probe_env.py` 或手写 `import fitz/pypdf` 探测、禁止读取 `README.md`/`references/`/`templates/`/`examples/`/`.py` 源码、**严禁运行 `pip install`**。
  - **严禁逐页重抽 PDF 或手写重构脚本**：**严禁自行运行 `pypdf.PdfReader().pages[i].extract_text()` 逐页核对全篇，严禁编写 `rebuild.py`、`content.py`、`patch.py` 等脚本覆盖 `parse_pdf.py` 产物**！
  - **一步早存盘 + 契约门禁后停机（STOP ONLY AFTER `result.json` VALIDATED）**：在步骤 1 用一条连续命令顺序生成 `parsed_document.json`、`parsed_document.md`、`audit_report.md` 与 `/app/output/result.json`（不得仅运行 `parse_pdf.py`/`audit_parse.py` 后提前结束）；步骤 2 确认 `build_result_json.py` 输出 `"contract_validated": true`，并核验 `/app/output/audit_report.md` 与 `/app/output/result.json`（含 `case_id` 及全部原 `output_contract` 必填字段）均已新鲜落盘后，**立即输出精简总结并结束任务**（仅当 `/input/task.md` 明确提出具体科研问答题目时，才从 `parsed_document.json` 提取答案追加 `--overrides-json` 重跑 `build_result_json.py` 并复验新 `result.json`）。

## 3. 标准执行流程（2-Step Atomic Fast Closed-Loop Workflow）

### 步骤 1：原子化运行解析 + 基线审计 + Harbor `result.json` 组装
读取 `/input/case.json` 与 `/input/task.md` 确认目标 `.pdf` 文件名后，**直接一次性顺序执行以下三条命令**（含中文/空格路径加引号；PowerShell 用 `;` 分隔，Bash 用 `&&` 分隔）：
```bash
python -B "<SKILL_DIR>/scripts/parse_pdf.py" \
  --pdf /input/<target>.pdf \
  --out-json /app/output/parsed_document.json \
  --out-md /app/output/parsed_document.md \
  --crop-dir /app/output/visual_crops \
  --ocr-auto

python -B "<SKILL_DIR>/scripts/audit_parse.py" \
  --pdf /input/<target>.pdf \
  --parsed /app/output/parsed_document.json \
  --out-json /app/work/audit_report.json \
  --out-md /app/output/audit_report.md

python -B "<SKILL_DIR>/scripts/build_result_json.py" \
  --case-json /input/case.json \
  --parsed /app/output/parsed_document.json \
  --parsed-md /app/output/parsed_document.md \
  --audit /app/work/audit_report.json \
  --out /app/output/result.json
```
（若输入含多个 `.pdf`，按文件名分别指定独立 `--out-json /app/output/parsed_<stem>.json`、`--out-md /app/output/parsed_<stem>.md`、`--crop-dir /app/output/visual_crops_<stem>` 与 `--out-json /app/work/audit_<stem>.json`；再以 `build_result_json.py --case-json /input/case.json --parsed /app/output/parsed_<s1>.json /app/output/parsed_<s2>.json --parsed-md ... --audit /app/work/audit_<s1>.json /app/work/audit_<s2>.json --out /app/output/result.json` 汇总，避免覆盖与漏审；若为密码加密 PDF，追加 `--password <pwd>`。）

### 步骤 2：核验 `audit_report.md` 与 `/app/output/result.json` 契约后停机
1. 必须确认步骤 1 三条命令全部执行（不可跳过 `build_result_json.py`）：
   - 正常/部分成功路径：`build_result_json.py` 返回退出码 `0` 且输出 `"contract_validated": true`；
   - 合法终态失败路径（如加密无密码、损坏/缺失 PDF 或 `output_contract` 显式禁止失败状态）：确认 `audit_report.md` 显示 `source_pdf_verified == true`（当源文件存在时），且若已写入 `/app/output/result.json` 其 `status="failed"` 与边界原因诚实清晰（或记录 `build_result_json.py` 报出的契约冲突原因），**严禁死循环重试或手写覆盖脚本**，直接汇报真实失败边界并停机；
2. 读取 `/app/output/audit_report.md` 与 `/app/output/result.json`（大文件可只核验前 40 行与顶层键），确认 `source_pdf_verified == true`、`items_missing_page_provenance == 0`，且 `/app/output/result.json` 包含真实 `case_id` 与全部原 `output_contract` 字段；
3. 若 `/input/task.md` 明确要求回答文档解析之外的**特定科研问答或定制字段**，基于 `/app/output/parsed_document.json` 写一份精简 `/app/work/task_overrides.json` 重跑 `build_result_json.py --overrides-json /app/work/task_overrides.json` 并再次确认 `contract_validated: true`；
4. 满足以上条件后，**立即输出简明验收摘要并停止调用工具**！

## 4. 异常处理与边界策略

| 异常情形 | 识别特征 | 处理方式 |
|---|---|---|
| **加密 PDF** | `is_encrypted=True` 或抛出 `DependencyError` | 尝试空密码或 `--password`；若缺少解密库或密码未知，返回 `status="failed"` 与 `encrypted_pdf*` 边界说明，绝不崩溃。 |
| **无文字层扫描页** | 单页非页眉文本 `< 40` 字符且存在绘制图像 | 有 `tesseract` 时自动 OCR 并标 `ocr_full_page`；否则保存视觉裁剪并诚实标 `scanned_or_no_text_layer_page` 与 `partial`/`failed`。 |
| **图片型 / 转曲型表格** | 存在 `TABLE/Table` 题注但无文本表行且有大留白/图像 | 标记 `unparsed_non_text_table`、保存高清裁剪 PNG、有 `tesseract` 时自动裁剪 OCR，绝不脑补表格行。 |
| **复杂合并单元格 / 跨页续表** | 多列宽跨列单元格或连续页 `Table X (continued)` | 几何列对齐生成保留 `colspan` 的 HTML + Markdown，并自动跨页拼接去重表头且保留 `row_pages` 溯源。 |
| **PUA 乱码字体 / Kerning 断字** | 存在 `U+E000–U+F8FF` 或密集单字母碎片 | 自动映射已知 Symbol/MathType 符号，未映射码点汇总至 `unmapped_pua_glyphs`；kerning 行保守修复并标 `[KERNING_CHECK]`。 |

## 5. 最小调用示例（Example Only）

详见 `<SKILL_DIR>/examples/minimal_pdf_parsing_example/README.md` 与 `sample_output_example.md`。
