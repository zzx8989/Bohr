# 科研论文 Nanopublication 构建 Skill（`nanopublication-builder`）

面向科研文献结论抽取、原子断言拆解、最小充分证据绑定与 W3C JSON-LD / TriG 导出的标准化 Skill（适用于玻尔产品赛“阅读14｜微型出版物（Nanopublication）”）。

## 目录结构

```text
.
├── SKILL.md                                     # Skill 核心指令、四子图规范与闭环流程
├── SUBMISSION.md                                # 参赛提交说明（好任务 / 好作品 / 好效果）
├── README.md                                    # 使用说明与本地自检命令
├── scripts/
│   ├── prepare_source_passages.py               # 原文切分与精准页码/JATS 锚点索引
│   ├── validate_nanopubs.py                     # 原子粒度/引文原文/四子图/冲突四维审计
│   ├── export_nanopubs.py                       # 确定性导出 JSON-LD、RDF TriG 与 Markdown 报告
│   └── build_result_json.py                     # 组装 Harbor 合规的 /app/output/result.json
├── references/
│   ├── predicate_vocabulary.json                # 科研关系受控词表（含 URI、方向、反义关系）
│   ├── nanopub_field_dictionary.md              # W3C 四子图完整字段字典与定位规范
│   └── harbor_contract.md                       # Harbor 运行契约说明
├── templates/
│   └── nanopub_template.json                    # 标准 Nanopublication JSON 模板
└── examples/
    └── nanopub_20_assertions_showcase/          # 20 条原子断言样例 + 负向反例测试（Example Only）
```

## 依赖说明

- **Python**：Python 3.9+（核心切分、审计与 RDF/JSON-LD 导出**仅依赖 Python 标准库**，无需安装 `rdflib` 等第三方包）。
- 处理真实 `.pdf` 时优先调用环境预装的 `fitz`（PyMuPDF）或 `pypdf`。

## 快速自检命令（20 条原子断言样例闭环）

```bash
python -B scripts/prepare_source_passages.py \
  --input examples/nanopub_20_assertions_showcase/source_paper_excerpt.md \
  --out /tmp/np_ex_passages.json \
  --out-md /tmp/np_ex_passages.md

python -B scripts/validate_nanopubs.py \
  --nanopubs examples/nanopub_20_assertions_showcase/nanopubs_20_example.json \
  --passages /tmp/np_ex_passages.json \
  --out-json /tmp/np_ex_audit.json \
  --out-md /tmp/np_ex_audit.md \
  --strict

python -B scripts/export_nanopubs.py \
  --nanopubs examples/nanopub_20_assertions_showcase/nanopubs_20_example.json \
  --out-jsonld /tmp/np_ex.jsonld \
  --out-trig /tmp/np_ex.trig \
  --out-md /tmp/np_ex_report.md

python -B scripts/build_result_json.py \
  --passages /tmp/np_ex_passages.json \
  --nanopubs examples/nanopub_20_assertions_showcase/nanopubs_20_example.json \
  --audit /tmp/np_ex_audit.json \
  --jsonld /tmp/np_ex.jsonld \
  --trig /tmp/np_ex.trig \
  --report-md /tmp/np_ex_report.md \
  --out /tmp/np_ex_result.json
```
