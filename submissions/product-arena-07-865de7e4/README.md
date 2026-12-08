# LaTeX 写作与可重复编译 Skill（`latex-writing-and-compilation`）

面向科研论文 LaTeX 源码诊断、多文件工程修复、多轮确定性编译收敛与可重复构建清单生成的 Skill（适用于玻尔产品赛“写作13｜LaTeX 写作与编译”）。

## 目录结构

```text
.
├── SKILL.md                                     # Skill 核心指令、双模降级与四步闭环流程
├── SUBMISSION.md                                # 参赛提交说明（好任务 / 好作品 / 好效果）
├── README.md                                    # 使用说明与本地自检指南
├── scripts/
│   ├── probe_tex_env.py                         # 探测 TeX 引擎、Bib 工具、字体与 PDF 预览能力
│   ├── diagnose_latex_project.py                # 跨文件 AST + 表格列数 + 宏包顺序 + .log/.blg 根因分析
│   ├── compile_and_verify.py                    # Pass1->bib->Pass2->Pass3 多轮收敛与无编译器降级核验
│   └── build_result_json.py                     # 组装 Harbor 合规的 /app/output/result.json
├── references/
│   ├── latex_error_catalog_and_fixes.md         # 高频 LaTeX 编译错误根因与修复速查
│   └── harbor_contract.md                       # Harbor 运行契约（提交包禁含二进制 PDF/PNG）
├── templates/
│   ├── scientific_article_template.tex          # 三线表/公式/交叉引用合规 LaTeX 模板
│   └── build_report_template.md                 # 构建与可重复性报告模板
└── examples/
    └── minimal_latex_project_example/           # 含 6 类典型错误工程+真实报错日志+修复版示例（Example Only）
```

## 快速自检命令

```bash
python -B scripts/probe_tex_env.py --out /tmp/tex_env.json

python -B scripts/diagnose_latex_project.py \
  --main-tex examples/minimal_latex_project_example/broken_project/broken_main.tex \
  --log-file examples/minimal_latex_project_example/broken_project/sample_error.log.txt \
  --out-json /tmp/tex_broken_diag.json \
  --out-md /tmp/tex_broken_diag.md

python -B scripts/compile_and_verify.py \
  --project-dir examples/minimal_latex_project_example/fixed_project \
  --main-tex examples/minimal_latex_project_example/fixed_project/fixed_main.tex \
  --out-manifest /tmp/tex_fixed_manifest.json \
  --out-report /tmp/tex_fixed_report.md
```
