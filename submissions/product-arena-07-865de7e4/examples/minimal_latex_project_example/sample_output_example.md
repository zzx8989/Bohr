# 最小 LaTeX 报错诊断与修复示意输出（Example Only）

> 本文件仅演示 `latex-writing-and-compilation` 的诊断与可重复验证结果，**非平台正式测评案例结果**。

1. **`broken_project/` 诊断**：`diagnose_latex_project.py` 在无本地 TeX 编译器下，精准定位全部静态语法错误与日志报错（`cleveref` 早于 `hyperref` 加载、未转义 `_`、`tabular` 列越界 `\cr` 报错、`missing2024` 缺失 BibTeX 键、`.bib` 缺逗号、`fig:missing` 悬空标签与 `\resizebox` 缩放警告）。
2. **`fixed_project/` 验证**：修复后 `diagnose_latex_project.py` 报告 `status: "clean"`（`0` errors、`0` warnings）；`compile_and_verify.py` 在无本地编译器时诚实输出 `compilation_mode: "static_verified_compiler_unavailable"` 与精确 `Pass1 -> bibtex -> Pass2 -> Pass3` 容器复现命令序列。
