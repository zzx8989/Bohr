# 文献知识图谱构建 Skill（`literature-knowledge-graph`）

面向科研文献阅读与多篇交叉对比的证据绑定知识图谱构建、对齐审计与结构化查询 Skill（适用于玻尔产品赛“阅读15｜文献知识图谱构建”及日常多篇文献综述/研究脉络梳理）。

## 目录结构

```text
.
├── SKILL.md                                    # Skill 核心指令、防坑铁律与 4 步工作流
├── SUBMISSION.md                               # 参赛提交说明（好任务 / 好作品 / 好效果）
├── README.md                                   # 使用说明与本地自检指南
├── scripts/
│   ├── ingest_corpus.py                        # 双论文/多论文摄取、元数据隔离与同篇多视图去重
│   ├── validate_and_align_kg.py                # 原文短引/JATS 锚点核验、防误合并双账本与增量审计
│   ├── query_and_export_kg.py                  # >=3 结构化图查询执行与 GraphML / Markdown 导出
│   └── build_result_json.py                    # 组装 Harbor 合规的 /app/output/result.json
├── references/
│   ├── kg_schema_and_alignment_rules.md        # 受控实体/关系本体、跨篇合并与不合并判据规范
│   └── harbor_contract.md                      # Harbor 运行契约与“输入修订”6 条铁律核查清单
├── templates/
│   ├── queries_template.json                   # 标准 4 类结构化科研图查询模板
│   └── kg_report_template.md                   # 可复核图谱与查询结果报告模板
└── examples/
    └── two_paper_jats_kg_example/              # 双论文 JATS/JSON/XML 最小闭环示例（Example Only）
```

## 依赖说明

- **Python**：Python 3.9+（**全部核心脚本仅依赖 Python 标准库**，零第三方 `pip` 依赖，可完全离线运行）。
- 当输入目录包含 `.pdf` 论文时，优先使用环境预装的 `fitz`（PyMuPDF）或 `pypdf`；在标准 JATS/JSON/XML/Markdown 场景下不依赖任何 PDF 第三方库。

## 快速自检命令（基于内置最小双论文 JATS 示例）

```bash
python -B scripts/ingest_corpus.py \
  --input-dir examples/two_paper_jats_kg_example/inputs \
  --case-json examples/two_paper_jats_kg_example/inputs/case.json \
  --out /tmp/kg_ex_corpus.json \
  --out-md /tmp/kg_ex_corpus.md

python -B scripts/validate_and_align_kg.py \
  --corpus /tmp/kg_ex_corpus.json \
  --kg-draft examples/two_paper_jats_kg_example/kg_draft_example.json \
  --out-kg /tmp/kg_ex_validated.json \
  --out-report /tmp/kg_ex_report.json

python -B scripts/query_and_export_kg.py \
  --kg /tmp/kg_ex_validated.json \
  --out-queries /tmp/kg_ex_queries.json \
  --out-graphml /tmp/kg_ex.graphml \
  --out-md /tmp/kg_ex_report.md

python -B scripts/build_result_json.py \
  --case-json examples/two_paper_jats_kg_example/inputs/case.json \
  --corpus /tmp/kg_ex_corpus.json \
  --kg /tmp/kg_ex_validated.json \
  --validation /tmp/kg_ex_report.json \
  --queries /tmp/kg_ex_queries.json \
  --graphml /tmp/kg_ex.graphml \
  --report-md /tmp/kg_ex_report.md \
  --out /tmp/kg_ex_result.json
```
