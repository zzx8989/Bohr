# 学术语言润色 Skill（`academic-language-polisher`）

面向科研论文、基金申请书、学位论文与审稿回复的最小编辑、硬事实守恒、限定强度保护与逐句可核验润色 Skill（适用于玻尔产品赛“写作02｜学术语言润色”）。

## 目录结构

```text
.
├── SKILL.md                                     # Skill 核心指令、触发边界与四步闭环流程
├── SUBMISSION.md                                # 参赛提交说明（好任务 / 好作品 / 好效果）
├── README.md                                    # 使用说明与本地自检指南
├── scripts/
│   ├── pre_scan_manuscript.py                   # 无损切句、保护锚点冻结、情态分级与语域诊断
│   ├── audit_polish_fidelity.py                 # 事实守恒、防断言升级、术语与理由完备审计
│   ├── render_polished_outputs.py               # 无损重构润色成稿与逐句对照/确认清单
│   └── build_result_json.py                     # 组装 Harbor 合规的 /app/output/result.json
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
python -B scripts/pre_scan_manuscript.py \
  --input examples/minimal_polish_example/draft_paper.tex \
  --register journal_paper \
  --out /tmp/pol_ex_prof.json

python -B scripts/audit_polish_fidelity.py \
  --profile /tmp/pol_ex_prof.json \
  --ledger examples/minimal_polish_example/polish_ledger_pass.json \
  --glossary examples/minimal_polish_example/glossary.json \
  --out-json /tmp/pol_ex_audit.json \
  --out-md /tmp/pol_ex_audit.md \
  --strict
```
