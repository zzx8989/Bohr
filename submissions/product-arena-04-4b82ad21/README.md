# 引言与相关工作写作 Skill（`intro-and-related-work-writer`）

面向学术论文《引言》与《相关工作》章节的材料编目、技术路线分组比较、研究空白推导、贡献 1:1 对齐及反幻觉引用审计 Skill（适用于玻尔产品赛“写作08｜引言与相关工作写作”）。

## 目录结构

```text
.
├── SKILL.md                                        # Skill 核心指令与四步闭环流程
├── SUBMISSION.md                                   # 参赛提交说明（好任务 / 好作品 / 好效果）
├── README.md                                       # 使用说明与本地自检指南
├── scripts/
│   ├── catalog_research_materials.py               # 分离编目本文事实 (OWN-xxx) 与文献库 (LIT-xxx)
│   ├── verify_intro_and_related_work.py            # 立得住/分得清/说得实/对得上四维审计
│   └── build_result_json.py                        # 组装 Harbor 合规的 /app/output/result.json
├── references/
│   ├── taxonomy_gap_contribution_rubric.md         # 四维核验规则与防流水账/防夸大口径
│   └── harbor_contract.md                          # Harbor 运行契约说明
├── templates/
│   ├── argument_blueprint_template.json            # 路线分组-空白-贡献结构化蓝图模板
│   ├── intro_related_work_template.md              # Markdown 章节模板
│   └── intro_related_work_template.tex             # LaTeX 章节模板
└── examples/
    └── minimal_intro_example/                      # 最小静电吸附引言与反例拦截示例（Example Only）
```

## 快速自检命令

```bash
python -B scripts/catalog_research_materials.py \
  --input-dir examples/minimal_intro_example/inputs \
  --out /tmp/intro_ex_cat.json

python -B scripts/verify_intro_and_related_work.py \
  --catalog /tmp/intro_ex_cat.json \
  --draft examples/minimal_intro_example/draft_pass.md \
  --blueprint examples/minimal_intro_example/blueprint_pass.json \
  --out-json /tmp/intro_ex_audit.json \
  --out-md /tmp/intro_ex_audit.md
```
