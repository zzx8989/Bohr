---
name: research-pdf-parser
description: >-
  Layout-aware, provenance-preserving scientific PDF parser for double-column
  papers, tables, equations, references, and degraded/encrypted documents.
  Detects cover-page offsets, isolates running headers/footers and rotated
  watermarks, reconstructs multi-column reading order, recovers PUA Symbol
  glyphs and inline sub/superscripts, extracts text-layer tables, flags
  vector-outlined/image tables and scanned/encrypted PDFs without fabricating
  data, and builds Harbor-compliant result.json and baseline audit reports.
---

# 科研 PDF 文献文档解析 Skill（`research-pdf-parser`）

本 Skill 用于将真实科研 PDF（单栏/双栏论文、带公式与表格的期刊文章、含封面偏移或加密限制的学位论文）解析为**提得全、排得对、拆得清、核得回**的结构化 JSON 与可继续阅读/计算的 Markdown，并对每个元素保留物理页码、论文印刷页码与几何坐标定位；对矢量转曲表格、图片型表格、加密 PDF 与扫描页如实标注边界与接管方式，**绝不靠猜测补齐**。

## 1. 适用范围与触发条件

当遇到以下任意任务时启用本 Skill：
- 在 Harbor 评测环境中运行 `阅读01｜文献文档解析`（读取 `/input/case.json`、`task.md` 及真实 PDF，输出至 `/app/output/`）；
- 解析双栏/多栏科研论文，需要修正跨栏串读、页眉页脚混入正文、图表题注在句中截断、跨行连字符断词与连字（ligature）失真；
- 需要抽取或定位论文的章节层级、表格、编号公式（含上下标与 PUA Symbol 字体恢复）、参考文献，或识别“图片型/转曲型表格”、封面页码偏移与加密/扫描文档边界。

## 2. 输入与输出规范

### 输入
- **Harbor 环境**：`/input/case.json`、`task.md` 及 `/input/`（或 `/app/work/`）下的原始 `.pdf` 文件（无预提取答案层）。
- **本地科研项目**：用户指定的本地 PDF 文件路径。

### 输出（Harbor 环境写入 `/app/output/`；本地模式写入指定输出目录）
1. **`parsed_document.json`**：包含 `metadata`、`page_map`（PDF 页码 ↔ 印刷页码）、`sections`、`paragraphs`、`tables`、`equations`、`figures`、`references`、`repair_stats` 与 `boundaries_and_uncertainty`，每条记录均带 `pdf_page` 与 `bbox`。
2. **`parsed_document.md`**：按真实阅读顺序组织的 Markdown 稿件（含 `[P-xxxx | p.X | paper p.Y]` 定位锚点、提取表格、公式清单及 `[UNPARSED NON-TEXT TABLE]` / `[KERNING_CHECK]` 边界标记）。
3. **`audit_report.json` & `audit_report.md`**：与同 PDF 原始 `pypdf` 朴素抽取基线的可核验量化对照报告。
4. **`result.json`**（Harbor 契约必需）：保留 `/input/case.json` 中全部 `output_contract` 字段和 `case_id`，并写入 `status`（`completed` / `partial` / `failed`）、`reading_result`、`evidence_and_boundaries`、`run_status` 与 `audit_summary`。

## 3. 依赖与路径约定

- **Python 环境**：Python 3.9+。
- **解析后端自适应链**：
  - 优先使用 `fitz`（PyMuPDF，若容器已预装）获取精确字符包围盒与矢量/图像块信息；
  - 若未安装 `fitz`，自动降级为纯 `pypdf`（`cm @ tm` `visitor_text` 几何引擎 + 内容流 `/ImX Do` 图像框解析），不依赖 `pdfplumber` 或联网安装；
  - 若提供 `--ocr` 且环境中存在 `pdftoppm` + `tesseract` + `Pillow`，可对无文字层扫描页或非文本表格区域执行局部裁剪 OCR（输出标为 `ocr_extracted_table` / `ocr_full_page`）。
  - 解密支持：若存在 `cryptography` 或 `fitz`，可自动尝试空密码解锁权限受限 PDF（或通过 `--password` 传入密码）；缺少解密依赖时优雅捕获并返回结构化边界警告，不崩溃。
- **路径规则**：设 `<SKILL_DIR>` 为本 `SKILL.md` 所在目录（Harbor 中为 `/skills/weekly-skill`）。调用所有脚本与参考文件均以 `<SKILL_DIR>` 拼接相对路径，**禁止硬编码任何个人本机路径**。

## 4. 标准执行流程（Closed-Loop Workflow）

> **核心铁律**：只读取真实 PDF 内容与几何坐标；对不可靠/未解析部分如实写入 `boundaries_and_uncertainty`，**绝不凭领域常识或题面标签编造正文、表格数值或公式**。

### 步骤 1：读取契约与探测环境能力
1. 若存在 `/input/case.json` 与 `task.md`，先完整读取，确认 `case_id`、目标 PDF 路径、`output_contract` 字段及特定解析焦点（多栏/表格/公式/扫描页）。
2. 阅读 `<SKILL_DIR>/references/parsing_quality_rubric.md` 与 `<SKILL_DIR>/references/harbor_contract.md`。
3. 运行能力探测脚本，确认可用后端与 OCR 能力：
```bash
python "<SKILL_DIR>/scripts/probe_env.py" --out /app/work/env_capabilities.json
```

### 步骤 2：执行版面感知 PDF 解析
对目标 PDF 运行 `<SKILL_DIR>/scripts/parse_pdf.py`（若环境中存在 `tesseract` + `pdftoppm` 且怀疑存在扫描页/图片型表格，可加 `--ocr`）：
```bash
python "<SKILL_DIR>/scripts/parse_pdf.py" \
  --pdf /input/<target>.pdf \
  --out-json /app/output/parsed_document.json \
  --out-md /app/output/parsed_document.md
```
关键处理逻辑：
- 自动识别封面/条款页与页眉页脚印刷页码，建立 `page_map`；
- 隔离重复页眉、页脚与旋转侧边水印（如 `Downloaded from ...`）；
- 基于 `x0` 列簇估计栏间留白 `gutter_x` 与跨栏带（XY-Cut），按“左栏从上到下 → 右栏从上到下”重构阅读顺序，避免跨栏图/表题注插入句中；
- 恢复 PUA（`U+F000–U+F0FF`）Symbol 字体数学符号与希腊字母，还原垂直偏移上下标，保守修复显式 kerning 断字并加 `[KERNING_CHECK]` 标记；
- 提取文本层网格表与紧凑键值参数表；若发现 `TABLE` 题注下方存在无文本大留白或重叠栅格图（矢量转曲表格/图片型表格），标记为 `unparsed_non_text_table` 并记录坐标框。

### 步骤 3：核查关键输出与基线对照审计
运行 `<SKILL_DIR>/scripts/audit_parse.py` 将本次解析与同 PDF 原生 `pypdf` 朴素提取基线做对照：
```bash
python "<SKILL_DIR>/scripts/audit_parse.py" \
  --pdf /input/<target>.pdf \
  --parsed /app/output/parsed_document.json \
  --out-json /app/work/audit_report.json \
  --out-md /app/output/audit_report.md
```
检查 `audit_report.md`：
- 确认 `items_missing_page_provenance` 为 `0`；
- 若出现 `unparsed_non_text_table`、`scanned_or_no_text_layer_page`、`encrypted_pdf*` 或 `kerning_split_lines`，核查是否可通过 `--ocr` 或视觉渲染（`pdf-render-tool`）进一步人工/视觉复核，否则诚实保留在边界说明中。

### 步骤 4：组装 Harbor 合规 `result.json`
运行 `<SKILL_DIR>/scripts/build_result_json.py`：
```bash
python "<SKILL_DIR>/scripts/build_result_json.py" \
  --case-json /input/case.json \
  --parsed /app/output/parsed_document.json \
  --parsed-md /app/output/parsed_document.md \
  --audit /app/work/audit_report.json \
  --out /app/output/result.json
```
确保保留 `case.json` 全部 `output_contract` 字段、`case_id` 及诚实状态（存在高/中风险未解析区域时设为 `partial`，完全加密锁定或无可用文字层时设为 `failed`）。

## 5. 异常处理与边界策略

| 异常情形 | 识别特征 | 处理方式 |
|---|---|---|
| **加密 PDF** | `is_encrypted=True` 或抛出 `DependencyError` | 尝试空密码或 `--password`；若缺少 `cryptography`/`fitz` 或密码未知，立即返回 `status="failed"` 与 `encrypted_pdf*` 边界说明，不崩溃。 |
| **无文字层扫描页** | 单页非页眉文本 `< 40` 字符且存在绘制图像 | 若 `--ocr` 且工具齐全则整页 OCR 并标 `ocr_full_page`；否则标记 `scanned_or_no_text_layer_page` 并设 `partial`/`failed`。 |
| **图片型 / 转曲型表格** | 存在 `TABLE/Table` 题注，但同栏无文本表行且存在 `>= 65pt` 空白或重叠图像 | 标记 `unparsed_non_text_table` 并给出估算 `bbox`；支持 `--ocr` 局部裁剪识别，绝不脑补表格行。 |
| **PUA 乱码字体** | 存在 `U+E000–U+F8FF` 字符 | 自动映射已知 Symbol/MathType 字形（如 `=`, `≤`, `≥`, `×`, `ε`, `∂`），未映射码点汇总至 `unmapped_pua_glyphs`。 |
| **页码错乱 / 封面页** | 首页含出版商封面/条款关键词或页面尺寸突变 | 标记 `is_cover_or_terms_page=True`，将 PDF 页码与印刷页码在 `page_map` 中分离对照。 |
| **Kerning 断字** | 单行出现密集单字母空格碎片 | 仅对高置信片段做保守修复，并在段落与边界清单标注 `[KERNING_CHECK]` 提示复核。 |

## 6. 最小调用示例（Example Only）

详见 `<SKILL_DIR>/examples/minimal_pdf_parsing_example/README.md` 与 `sample_output_example.md`。
