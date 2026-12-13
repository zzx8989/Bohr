# 文献总结与结构化笔记 Skill（`structured-literature-notes`）

面向科研文献阅读的知识卡片构建、原序章节论证梳理、锚点/单位/前提核验与可检索知识点导出 Skill（适用于玻尔产品赛“阅读10｜文献总结与结构化笔记”）。

## 目录结构

```text
.
├── SKILL.md                                     # Skill 核心指令与极速三步紧凑 Pack 闭环
├── SUBMISSION.md                                # 参赛提交说明（好任务 / 好作品 / 好效果与回归说明）
├── README.md                                    # 使用说明与本地自检指南
├── GITHUB_URL.txt                               # 公开 GitHub 仓库与目录链接
├── scripts/
│   ├── notes_common.py                          # 共享 SSOT（严格 JSON/禁 NaN、原子写、单位/比较符核验、多文档索引）
│   ├── parse_paper_structure.py                 # 论文骨架、双栏重组（含 pypdf tm[5] 修复）、有效锚点与前提候选取样
│   ├── apply_notes_pack.py                      # 紧凑 notes_pack 编译、结论前提矩阵组装与一键原子闭环流水线
│   ├── audit_notes.py                           # 章节顺序/卡片要素/锚点+单位+极性/前提绑定与冲突审计
│   ├── render_notes.py                          # 渲染 Markdown 笔记/前提矩阵/倒排索引、JSONL 与横向对比 CSV
│   ├── build_result_json.py                     # 组装 Harbor 合规的 /app/output/result.json（支持失败直出）
│   └── self_test.py                             # 独立 Red->Green 对抗自测套件（零外部路径依赖）
├── references/
│   ├── note_schema_and_anchor_spec.md           # 字段字典与锚点定位规范
│   └── harbor_contract.md                       # Harbor 运行契约说明
├── templates/
│   ├── literature_notes_template.json           # 结构化笔记 v1.1 JSON 模板
│   └── paper_card_template.md                   # 横向对比论文卡片模板
└── examples/
    └── minimal_notes_example/                   # 最小闭环、反例与示意输出（Example Only）
```

## 快速自检命令（基于内置最小示例与对抗测试）

### 1. 运行完整对抗回归套件（推荐）

```bash
python -B scripts/self_test.py
```

### 2. 端到端闭环与反例验证（使用内置 `notes_pack_pass.json` + `sample_case.json`）

```bash
python -B scripts/parse_paper_structure.py \
  --input examples/minimal_notes_example/sample_paper.md \
  --out /tmp/notes_ex_skel.json \
  --out-md /tmp/notes_ex_skel.md

python -B scripts/apply_notes_pack.py \
  --skeleton /tmp/notes_ex_skel.json \
  --pack examples/minimal_notes_example/notes_pack_pass.json \
  --out-notes /tmp/notes_ex_out/literature_notes.json \
  --finalize-dir /tmp/notes_ex_out \
  --case-json examples/minimal_notes_example/sample_case.json \
  --strict

python -B scripts/audit_notes.py \
  --skeleton /tmp/notes_ex_skel.json \
  --notes examples/minimal_notes_example/literature_notes_trap.json \
  --out-json /tmp/notes_ex_trap_audit.json \
  --out-md /tmp/notes_ex_trap_audit.md \
  --strict

python -B scripts/render_notes.py \
  --notes examples/minimal_notes_example/literature_notes_pass.json \
  --skeleton /tmp/notes_ex_skel.json \
  --out-md /tmp/notes_ex_standalone.md \
  --out-jsonl /tmp/notes_ex_standalone.jsonl \
  --out-csv /tmp/notes_ex_standalone.csv
```
