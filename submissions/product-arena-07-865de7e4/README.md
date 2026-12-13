# LaTeX 写作与可重复编译 Skill（`latex-writing-and-compilation`）

面向科研论文 LaTeX 源码诊断、安全确定性自动修复、稿件模板迁移、多轮确定性编译收敛与可重复构建清单生成的 Skill（适用于玻尔产品赛“写作13｜LaTeX 写作与编译”）。

## 目录结构

```text
.
├── SKILL.md                                     # Skill 核心指令、双模式策略与三步极速闭环流程
├── SUBMISSION.md                                # 参赛提交说明（好任务 / 好作品 / 好效果 + dsh 真机实测）
├── README.md                                    # 使用说明与本地自检指南
├── scripts/
│   ├── probe_tex_env.py                         # 探测 TeX 引擎、Bib 工具、字体与 PDF 预览能力
│   ├── diagnose_latex_project.py                # 一体化环境探测 + 跨文件 AST + 自定义列型/宏包/日志根因分析 + 底稿编目
│   ├── autofix_latex_project.py                 # 确定性安全自动修复（宏包顺序/缺包/\label顺序/裸转义/.bib逗号）+ Unified Diff
│   ├── compile_and_verify.py                    # 隔离清理 + Pass1->bib->Pass2->Pass3 多轮收敛 + 包版本抓取 + PDF ??/[?] 检测 + 保真审计 + Harbor 组装
│   ├── build_result_json.py                     # 组装 Harbor 合规的 /app/output/result.json
│   └── self_test.py                             # 零依赖离线自检回归套件（契约映射/编码/脏JSON/坏PDF/保真/资产复制）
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
# 1. 一体化环境探测 + 报错工程与日志根因诊断
python -B scripts/diagnose_latex_project.py \
  --project-dir examples/minimal_latex_project_example/broken_project \
  --log-file examples/minimal_latex_project_example/broken_project/sample_error.log.txt \
  --out-json /tmp/tex_broken_diag.json \
  --out-md /tmp/tex_broken_diag.md

# 2. 确定性安全自动修复 + Unified Diff + 剩余语义项清单
python -B scripts/autofix_latex_project.py \
  --project-dir examples/minimal_latex_project_example/broken_project \
  --out-dir /tmp/tex_autofixed \
  --out-changelog /tmp/autofix_changelog.json \
  --out-diff /tmp/autofix.diff \
  --out-remaining-md /tmp/remaining_issues.md

# 3. 隔离编译 / 静态验证 + 保真核验 + Harbor result.json 原子组装
python -B scripts/compile_and_verify.py \
  --project-dir examples/minimal_latex_project_example/fixed_project \
  --orig-dir examples/minimal_latex_project_example/broken_project \
  --out-diff /tmp/final_changes.diff \
  --out-manifest /tmp/tex_fixed_manifest.json \
  --out-report /tmp/tex_fixed_report.md \
  --finalize-result /tmp/result.json \
  --strict

# 4. 一键运行包内自带的零依赖回归自检（在临时目录执行，不污染当前目录）
python -B scripts/self_test.py
```
