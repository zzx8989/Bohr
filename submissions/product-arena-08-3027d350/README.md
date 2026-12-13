# 科研 PDF 文献文档解析 Skill（`research-pdf-parser`）

面向科研文献阅读与知识抽取场景的版面感知、可溯源 PDF 解析 Skill（适用于玻尔产品赛“阅读01｜文献文档解析”及日常双栏/公式/表格论文解析）。

## 目录结构

```text
.
├── SKILL.md                                  # Skill 核心指令与 Harbor 执行工作流
├── SUBMISSION.md                             # 赛事提交说明（好任务 / 好作品 / 好效果）
├── README.md                                 # 使用说明、依赖矩阵与本地自检指南
├── scripts/
│   ├── contract_guard.py                     # SSOT 契约校验、严格 JSON I/O、SHA-256 摘要绑定与单调状态守卫
│   ├── probe_env.py                          # 探测 Python PDF 库、渲染与 OCR 运行能力
│   ├── text_clean.py                         # 连字归一化、PUA Symbol 恢复、受控 kerning 修复与复合词去连字符
│   ├── parse_pdf.py                          # 版面感知双栏重构、表格/公式抽取与边界诊断主引擎
│   ├── audit_parse.py                        # 与原始 pypdf 朴素抽取基线的量化对比审计（全块残留扫描）
│   ├── build_result_json.py                  # 组装并校验 Harbor 合规的 /app/output/result.json（支持多 PDF 聚合）
│   └── self_test.py                          # 对抗边界回归自测套件（临时目录运行，零污染）
├── references/
│   ├── parsing_quality_rubric.md             # 提得全/排得对/拆得清/核得回 质量核查规范
│   └── harbor_contract.md                    # Harbor 评测运行契约与自检清单
├── templates/
│   └── parsed_output_template.md             # 结构化解析输出 Markdown 模板
└── examples/
    └── minimal_pdf_parsing_example/          # 最小合成双栏 PDF 示例（Example Only）
```

## 依赖说明

- **核心依赖**：Python 3.9+，`pypdf`（纯 Python 回退后端仅需 `pypdf`；若环境已预装 PyMuPDF `fitz`，`parse_pdf.py` 会自动优先切换至 `fitz`）。
- **可选增强**：`cryptography`（AES 加密 PDF 空密码解锁）、`pdftoppm` + `tesseract` + `Pillow`（开启 `--ocr` 或 `--ocr-auto` 时对扫描页或矢量/图片表格执行局部 OCR）。

## 快速自检命令

运行全量对抗边界自测（仅使用系统临时目录，不写入工作区）：

```bash
python -B scripts/self_test.py
```

以自带最小合成双栏 PDF 示例（纯文本脚本生成，不附带二进制 PDF）运行完整闭环：

```bash
python examples/minimal_pdf_parsing_example/make_demo_pdf.py --out /tmp/demo_paper.pdf
python scripts/probe_env.py --out /tmp/env_capabilities.json
python scripts/parse_pdf.py --pdf /tmp/demo_paper.pdf --out-json /tmp/parsed_document.json --out-md /tmp/parsed_document.md
python scripts/audit_parse.py --pdf /tmp/demo_paper.pdf --parsed /tmp/parsed_document.json --out-json /tmp/audit_report.json --out-md /tmp/audit_report.md
python scripts/build_result_json.py --parsed /tmp/parsed_document.json --parsed-md /tmp/parsed_document.md --audit /tmp/audit_report.json --out /tmp/result.json
```
