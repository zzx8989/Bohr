# 学术语言润色 Skill（`academic-language-polisher`）

面向科研论文、基金申请书、学位论文与审稿回复的最小编辑、硬事实守恒、限定强度保护与逐句可核验润色 Skill（适用于玻尔产品赛“写作02｜学术语言润色”）。

## 目录结构

```text
.
├── SKILL.md                                     # Skill 核心指令、触发边界与极速三步稀疏补丁闭环
├── SUBMISSION.md                                # 参赛提交说明（好任务 / 好作品 / 好效果与 dsh 对照）
├── README.md                                    # 使用说明与本地自检指南
├── scripts/
│   ├── pre_scan_manuscript.py                   # 无损切句、保护锚点冻结、情态分级、语域诊断与精简摘要视图
│   ├── apply_polish_pack.py                     # 稀疏 edit_pack 编译、词级编辑率计算与一键闭环流水线
│   ├── audit_polish_fidelity.py                 # 事实守恒/防编造、防断言升级、最小编辑率门控与改后全篇术语回扫
│   ├── render_polished_outputs.py               # 无损重构润色成稿、词级差异对照表与改后术语核查表
│   ├── build_result_json.py                     # 递归校验 output_contract 并组装 Harbor 合规 /app/output/result.json
│   └── self_test.py                             # 24 项对抗边界与闭环回归自检脚本（Red->Green）
├── references/
│   ├── register_and_hedging_guide.md            # 五种语域与认识论限定三级守恒指南
│   └── harbor_contract.md                       # Harbor 运行契约说明
├── templates/
│   ├── polish_ledger_template.json              # 逐句润色账本模板
│   └── edit_report_template.md                  # 逐句修改对照报告模板
└── examples/
    └── minimal_polish_example/                  # 最小润色与断言升级拦截示例（Example Only）
```

## 快速自检命令

```bash
# 1. 运行全套 24 项对抗边界与闭环回归测试（零工作区污染）
python -B scripts/self_test.py

# 2. 最小稀疏补丁一键闭环示例（Example Only）
python -B scripts/pre_scan_manuscript.py \
  --input examples/minimal_polish_example/draft_paper.tex \
  --register journal_paper \
  --out /tmp/pol_ex_prof.json \
  --out-md /tmp/pol_ex_prof.md

python -B scripts/apply_polish_pack.py \
  --profile /tmp/pol_ex_prof.json \
  --pack examples/minimal_polish_example/edit_pack_pass.json \
  --glossary examples/minimal_polish_example/glossary.json \
  --out-ledger /tmp/pol_ex_ledger.json \
  --finalize-dir /tmp/pol_ex_out \
  --strict
```
