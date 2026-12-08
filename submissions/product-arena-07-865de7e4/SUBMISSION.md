# 作品提交说明（写作13｜LaTeX 写作与编译）

## 一、好任务：解决什么真实科研痛点

科研人员在使用 LaTeX 撰写论文或向期刊/学位模板迁移稿件时，常面临四类棘手工程故障：
1. **报错级联停在表面**：编译器在第一处 `Missing $` 或宏包错误后引发几十条衍生报错，基础 Agent 往往只盯住表面衍生行盲改，越改越乱；
2. **隐蔽宏包顺序与表格结构崩溃**：`cleveref` 早于 `hyperref` 加载、宽表列数与 `&` 数量失配（`Extra alignment tab`）、或使用 `\resizebox` 暴力缩表掩盖溢出；
3. **跨文件引用未收敛**：多遍编译轮次不足或 `.bib` 缺失逗号，导致成品出现 `??` / `[?]` 未定义引用；
4. **环境不可复现或虚假汇报**：缺少记录 TeX 引擎、Bib 工具与构建命令；更不能把不可编辑截图或无编译器下伪造的“编译成功”当作交付。

本作品构建 `latex-writing-and-compilation` Skill，紧扣“编译得通、改得对、交得可用、复现得了”，实现**环境探测 → 跨文件 AST 与 `.log`/`.blg` 根因分析 → 多轮确定性收敛/无编译器诚实降级 → Harbor 组装**闭环。

---

## 二、好作品：核心方法与使用方式

1. **环境能力探测（`scripts/probe_tex_env.py`）**：自动探测 `pdflatex`/`xelatex`/`lualatex`/`latexmk`/`bibtex`/`biber`/`fc-list`/`pdftoppm`/`fitz`/`pypdf` 版本与可用性，写入 `tex_env.json`。
2. **跨文件 AST 与编译日志根因定位（`scripts/diagnose_latex_project.py`）**：
   - 自动追踪 `\input`/`\include`/`\bibliography`/`\includegraphics` 多文件拓扑；
   - 无需编译器即可静态检出：环境/括号错配、文本模式下裸 `_`/`^`、表格列数越界、`hyperref`/`cleveref` 加载顺序冲突、中文与 `pdflatex` 引擎错配、悬空 `\ref`/`\cite`、`.bib` 语法缺逗号及滥用 `\resizebox`；
   - 深度解析 `.log`/`.blg` 全部错误与 `Overfull \hbox`/`Rerun` 警告，按非衍生根因排序。
3. **多轮确定性编译与诚实降级（`scripts/compile_and_verify.py` + `scripts/build_result_json.py`）**：
   - 容器内有编译器时执行 `Pass 1 -> bibtex/biber -> Pass 2 -> Pass 3 (+Pass 4)` 收敛验证、PDF 页数检查与 PNG 预览渲染；
   - 本地无编译器时绝不伪造 PDF，切换为 `static_verified_compiler_unavailable` 并输出精确可复现构建命令与 Harbor `result.json`。

---

## 三、好效果：最小报错工程、修复收敛与模板实测结果

以下均为本地脚本实测结果（非平台白板分）：

| 测试对象 | 测试内容 | 实测结果 |
|---|---|---|
| **环境探测**（`probe_tex_env.py`） | 探测本机 TeX 与 PDF 模块 | 如实探测 `compiler_available=false`、`pypdf=6.13.2`，无伪造环境状态 |
| **报错工程 + 日志根因分析**（`examples/minimal_latex_project_example/broken_project/`） | 含 `cleveref`/`hyperref` 倒置、裸 `_`、`tabular` 列越界、`\resizebox`、悬空 `\ref`、缺失 `\cite` 及 `.bib` 缺逗号 + `sample_error.log.txt` | 精准诊断全部 `9` 条错误（`7` 条静态 AST + `2` 条日志错误）与 `5` 条警告，覆盖 `package`/`math`/`table`/`bibliography`/`reference`/`template` 全 6 类问题 |
| **修复后工程验证**（`fixed_project/`） | 使用 `booktabs` + `tabularx`、`hyperref` 后置 `cleveref`、补全 `.bib` 与 `\label` | 错误归零（`error_count=0`、`undefined_ref=0`、`undefined_cite=0`）；本机无 TeX 时诚实输出 `compilation_mode="static_verified_compiler_unavailable"` 与完整 `pdflatex -> bibtex -> pdflatex -> pdflatex` 复现序列 |
| **写作09 实测模板验证**（`../product-arena-05-64faa4a2/templates/method_experiments_template.tex`） | 跨题复用检查 | 静态诊断 `status="clean"`（`0` errors, `0` warnings） |
