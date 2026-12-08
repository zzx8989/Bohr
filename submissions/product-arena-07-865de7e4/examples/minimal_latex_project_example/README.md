# 最小 LaTeX 报错诊断与可重复构建示例（Example Only）

> **重要声明**：本目录所有示例与示意输出仅作功能演示与自检使用（**Example Only / 非平台正式测评案例结果**），且全部为纯文本源码/日志（不含任何 `.pdf`/`.png` 二进制文件）。

- `broken_project/`：故意植入 6 类高频科研 LaTeX 错误的工程（`broken_main.tex` + 残缺 `refs.bib` + 典型报错日志 `sample_error.log.txt`）：
  1) `cleveref` 早于 `hyperref` 加载；
  2) 正文出现未转义下划线 `rig_config.yaml`；
  3) `tabular` 声明 3 列 `{l c r}` 但数据行写了 4 列（`&` 越界）；
  4) 宽表滥用 `\resizebox{\textwidth}{!}`；
  5) 悬空引用 `\ref{fig:missing}`；
  6) 缺失的 `.bib` 引用键 `\cite{missing2024}` 及 `.bib` 缺逗号语法错。
- `fixed_project/`：逐项修复后的干净合规工程（`fixed_main.tex` + `refs.bib`），含 `align` 多行公式、`booktabs` + `tabularx` 三线表与完整 `\cref` / `\cite` 闭环。
- `sample_output_example.md`：示意输出说明。
