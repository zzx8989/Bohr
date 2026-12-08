# 科研 LaTeX 高频错误根因图谱与修复规范

| 错误类别 | 典型报错 / 症状 | 根因定位 | 修复策略 |
|---|---|---|---|
| **表格列越界** | `Extra alignment tab has been changed to \cr` | `tabular` 列声明数少于行内 `&` 分隔列数，或跨列文本含未转义 `&` | 核对 `{l c r ...}` 列数，文本中 `&` 改写为 `\&`，宽表改用 `tabularx` + `booktabs` 三线表（禁滥用 `\resizebox`）。 |
| **裸下划线/数学外符号** | `Missing $ inserted` / `Extra }, or forgotten $` | 正文出现未转义 `_`、`^` 或在文本模式下直用 `\alpha` | 变量表达式包进 `$...$`，文件名/标识符中下划线改写为 `\_` 或 `\texttt{...}`。 |
| **宏包加载顺序冲突** | `hyperref` 跳转失效或 `cleveref` 报错 | `hyperref` 加载早于其他宏包，或 `cleveref` 早于 `hyperref` | 除 `cleveref`/`algorithm` 等少数特例外，`hyperref` 放导言区末尾，`cleveref` 置于 `hyperref` 之后。 |
| **中文编码与引擎错配** | `pdflatex` 编译中文报错或乱码 | 使用 `pdflatex` 却含中文且无 `ctex`/`CJKutf8` | 切换 `xelatex`/`lualatex` 并使用 `ctex` 宏包或 `ctexart` 文档类。 |
| **引用未收敛 (`??`/`[?]`)** | `Reference ... undefined` / `There were undefined citations` | 缺少 `\label`、`.bib` 缺逗号语法错或只编译了 1 遍 | 先静态核对 `\label` 与 `.bib` 键，再严格执行 `Pass 1 -> bibtex/biber -> Pass 2 -> Pass 3`。 |
