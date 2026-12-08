# 文献总结与结构化笔记 Skill（`structured-literature-notes`）

面向科研文献阅读的知识卡片构建、原序章节论证梳理、锚点回链与可检索知识点导出 Skill（适用于玻尔产品赛“阅读10｜文献总结与结构化笔记”）。

## 目录结构

```text
.
├── SKILL.md                                     # Skill 核心指令与四步闭环流程
├── SUBMISSION.md                                # 参赛提交说明（好任务 / 好作品 / 好效果）
├── README.md                                    # 使用说明与本地自检指南
├── scripts/
│   ├── parse_paper_structure.py                 # 论文骨架、双栏重组、有效锚点与前提候选取样
│   ├── audit_notes.py                           # 章节顺序/卡片要素/锚点数值/知识点去重审计
│   ├── render_notes.py                          # 渲染 Markdown 卡片笔记与 JSONL 知识点库
│   └── build_result_json.py                     # 组装 Harbor 合规的 /app/output/result.json
├── references/
│   ├── note_schema_and_anchor_spec.md           # 字段字典与锚点定位规范
│   └── harbor_contract.md                       # Harbor 运行契约说明
├── templates/
│   ├── literature_notes_template.json           # 结构化笔记 JSON 模板
│   └── paper_card_template.md                   # 横向对比论文卡片模板
└── examples/
    └── minimal_notes_example/                   # 最小结构化笔记与反例核验示例（Example Only）
```

## 快速自检命令（基于内置最小示例）

```bash
python -B scripts/parse_paper_structure.py \
  --input examples/minimal_notes_example/sample_paper.md \
  --out /tmp/notes_ex_skel.json \
  --out-md /tmp/notes_ex_skel.md

python -B scripts/audit_notes.py \
  --skeleton /tmp/notes_ex_skel.json \
  --notes examples/minimal_notes_example/literature_notes_pass.json \
  --out-json /tmp/notes_ex_audit.json \
  --out-md /tmp/notes_ex_audit.md \
  --strict

python -B scripts/render_notes.py \
  --notes examples/minimal_notes_example/literature_notes_pass.json \
  --skeleton /tmp/notes_ex_skel.json \
  --audit /tmp/notes_ex_audit.json \
  --out-md /tmp/notes_ex.md \
  --out-jsonl /tmp/notes_ex_ku.jsonl
```
