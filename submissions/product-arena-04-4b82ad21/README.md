# 引言与相关工作写作 Skill（`intro-and-related-work-writer`）

面向学术论文《引言》与《相关工作》章节的材料编目、紧凑语义包编译、二维路线对比矩阵自动生成、研究空白推导、贡献 1:1 对齐及反幻觉引用审计 Skill（适用于玻尔产品赛“写作08｜引言与相关工作写作”）。

## 目录结构

```text
.
├── SKILL.md                                        # Skill 核心指令、紧凑 Pack 规范与三步极速闭环流程
├── SUBMISSION.md                                   # 参赛提交说明（好任务 / 好作品 / 好效果 + dsh 真机实测）
├── README.md                                       # 使用说明与本地自检指南
├── scripts/
│   ├── catalog_research_materials.py               # 隔离编目本文事实 (OWN-xxx) 与多格式文献库 (LIT-xxx) + 可读摘要
│   ├── apply_intro_pack.py                         # 紧凑 intro_pack.json 编译器 + 二维矩阵/参考文献/溯源表渲染 + 原子审计组装
│   ├── verify_intro_and_related_work.py            # 立得住/分得清/说得实/对得上四维自动化审计
│   └── build_result_json.py                        # 组装 Harbor 合规的 /app/output/result.json
├── references/
│   ├── taxonomy_gap_contribution_rubric.md         # 四维核验规则与防流水账/防夸大口径
│   └── harbor_contract.md                          # Harbor 运行契约说明
├── templates/
│   ├── argument_blueprint_template.json            # 路线分组-空白-贡献结构化蓝图模板
│   ├── intro_related_work_template.md              # Markdown 章节模板
│   └── intro_related_work_template.tex             # LaTeX 章节模板
└── examples/
    └── minimal_intro_example/                      # 最小静电吸附紧凑包、正例稿件与反例拦截示例（Example Only）
```

## 快速自检命令

> **运行前提**：请从本 Skill 根目录运行以下相对命令；PDF 编目仅提取内嵌文本层（不内置 OCR，无文本层扫描件会诚实标记 `scanned_pdf_without_text_layer` 缺口）。

```bash
# 1. 隔离编目本文事实与文献库（含精简摘要）
python -B scripts/catalog_research_materials.py \
  --input-dir examples/minimal_intro_example/inputs \
  --out /tmp/intro_ex_cat.json \
  --out-md /tmp/intro_ex_cat.md

# 2. 一键编译紧凑包 + 渲染 Markdown/LaTeX + 四维严格审计 + Harbor result.json
# （注：本地示例不含 /input/case.json，不校验真实案例 output_contract；在 Harbor 评测环境中请追加 --case-json /input/case.json，如需自定义契约字段可再追加 --overrides-json /app/work/overrides.json）
python -B scripts/apply_intro_pack.py \
  --catalog /tmp/intro_ex_cat.json \
  --pack examples/minimal_intro_example/intro_pack_pass.json \
  --finalize-dir /tmp/intro_ex_out \
  --strict

# 3. 独立核验手写正例 / 反例陷阱稿件
python -B scripts/verify_intro_and_related_work.py \
  --catalog /tmp/intro_ex_cat.json \
  --draft examples/minimal_intro_example/draft_trap.md \
  --blueprint examples/minimal_intro_example/blueprint_pass.json \
  --out-json /tmp/intro_trap_audit.json \
  --out-md /tmp/intro_trap_audit.md
```
