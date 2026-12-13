# 方法与实验章节写作 Skill（`method-and-experiments-writer`）

面向科研论文与技术报告的《方法与实验》章节写作、对齐核验与缺口追问 Skill（适用于玻尔产品赛“写作09｜方法与实验章节写作”及日常科研写作）。

## 目录结构

```text
.
├── SKILL.md                               # Skill 核心指令与运行工作流
├── README.md                              # 使用说明与本地测试指南
├── scripts/
│   ├── text_norm.py                       # LaTeX 公式清洗、物理单位与 SI 等价换算公共模块
│   ├── extract_evidence.py                # 从配置/代码/日志/CSV/草稿中抽取证据、冲突与缺口
│   ├── verify_alignment.py                # 核验草稿六大要素覆盖、数值单位溯源与参数表一致性
│   ├── build_result_json.py               # 组装合规的 /app/output/result.json
│   └── self_test.py                       # 零依赖离线黑盒与对抗自检脚本
├── templates/
│   ├── method_experiments_template.md     # Markdown 六要素可编辑稿件模板
│   ├── method_experiments_template.tex    # LaTeX 六要素稿件模板
│   └── clarification_checklist.md         # 作者追问与冲突确认清单模板
├── references/
│   ├── six_elements_rubric.md             # 六大要素核查细则与冲突/失效场景规则
│   └── harbor_contract.md                 # Harbor 评测运行契约与自检规范
└── examples/
    └── electrostatic_footpad_srtp/        # 最小示意示例（Example Only）
```

## 依赖说明

- **Python**：Python 3.9+（仅使用 Python 标准库，无需安装任何第三方 `pip` 依赖）。
- 全部脚本通过命令行运行，相对 Skill 根目录调用，不依赖个人环境或外部网络。

## 快速自检命令

以自带最小示例运行完整流程：

```bash
python -B scripts/self_test.py
python -B scripts/extract_evidence.py --input-dir examples/electrostatic_footpad_srtp/inputs --out /tmp/ev.json
python -B scripts/verify_alignment.py --draft examples/electrostatic_footpad_srtp/sample_output_example.md --evidence /tmp/ev.json --out-json /tmp/audit.json --out-md /tmp/audit.md
python -B scripts/build_result_json.py --evidence /tmp/ev.json --audit /tmp/audit.json --draft examples/electrostatic_footpad_srtp/sample_output_example.md --audit-md /tmp/audit.md --out /tmp/result.json
```
