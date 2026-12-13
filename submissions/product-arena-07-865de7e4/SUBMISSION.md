# 作品提交说明（写作13｜LaTeX 写作与编译）

## 一、好任务：解决什么真实科研痛点

科研人员在撰写或向期刊/学位模板迁移 LaTeX 论文时，常面临五类棘手工程与可复现难题：
1. **报错级联停在表面与静默截断**：编译器在第一处 `Missing $` 或缺失宏包后触发几十条衍生报错；更隐蔽的是摘要/正文裸 `%`（如 `40% RH`）不会报错却静默吞掉后半句、浮动体 `\label` 写在 `\caption` 前导致 `\ref` 指向章节号；
2. **宏包顺序冲突与宽表结构崩溃**：`cleveref` 早于 `hyperref` 加载、缺失 `booktabs`/`tabularx`、`tabular` 列数与 `&` 数量失配（`Extra alignment tab`）、或滥用 `\resizebox{\textwidth}{!}` 强行缩放扭曲字体；
3. **跨文件多轮引用未收敛与旧 `.aux` 幽灵残留**：多文件 `\input` 与 `.bib` 缺失逗号导致 `??`/`[?]` 未定义引用；重复构建不清理旧 `.aux` 会残留幽灵错误；
4. **修改不可复核与数值暗中漂移**：手工修表/改公式缺少统一 `changes.diff` 与数值保真核验，容易误删数据列或编造不存在的文献条目；
5. **环境不可复现或虚假汇报**：缺少记录 TeX 发行版、加载 `.cls`/`.sty` 精确版本与编译命令；无编译器环境下更不能伪造 PDF 或陷入盲目联网下载编译器的死循环。

本作品重构 `latex-writing-and-compilation` Skill，紧扣“编译得通、改得对、交得可用、复现得了”，形成**一体化探测诊断（支持修复已有 `.tex` 与底稿模板迁移双模式）→ 确定性安全自动修复 → 隔离清理多轮编译/无编译器诚实降级 + Diff/数值保真 + Harbor 原子组装**三步闭环。

---

## 二、好作品：核心创新方法与使用方式

1. **一体化环境探测 + 零误报跨文件 AST / 日志根因引擎（`scripts/diagnose_latex_project.py` + `scripts/probe_tex_env.py`）**：
   - 自动识别 `repair_existing_tex`（多文件 `\input`/`\include`/`\bibliography`/`\includegraphics` 拓扑诊断）与 `author_or_migrate_to_tex`（无 `.tex` 时自动编目底稿数值锚点、`.cls`/`.sty` 依赖与 `.bib` 键）双模式；
   - 解析自定义 `\newcolumntype` 与 `dcolumn` `D{a}{b}{c}`、跟踪多行 `\newcommand`/`\newenvironment` 括号深度（消除 `#1` 误报）、兼容 `IEEEeqnarray`/`tikzpicture`/`\usepackage{underscore}`、读取本地 `.cls`/`.sty` 隐式 `\RequirePackage`；
   - 精准检出缺失标准宏包（`booktabs`/`tabularx`/`amsmath` 等）、`hyperref`/`cleveref` 倒置、浮动体 `\label` 早于 `\caption`、裸 `%` 截断句子（`40% RH`）、旧式 `eqnarray`/`$$`、表列越界与 `.bib`/Biber 语法错误，并从 `.log` 抓取实际加载的 `.cls`/`.sty` 精确版本号与缺失字体名。
2. **确定性安全自动修复器（`scripts/autofix_latex_project.py`）**：
   - 1 秒内无损完成全部可证明安全的机械修复（宏包顺序重排、缺失标准/CJK 宏包注入、`\label` 移至 `\caption` 后、正文/表格裸 `_`/`&`/`#` 安全转义、`.bib` 缺失逗号修复），自动过滤无关底稿与旧 `.aux`，并输出逐行 `autofix_changelog.json`、统一 `autofix.diff` 与精确剩余语义问题清单 `remaining_issues.md`，把 LLM 轮次 100% 聚焦在表格/公式/引用等高价值语义决策上。
3. **隔离清理多轮收敛编译 + PDF `??`/`[?]` 实扫 + 语义决策与保真原子收口（`scripts/compile_and_verify.py` + `scripts/build_result_json.py`）**：
   - 有 TeX 编译器时自动清空隔离 `work_dir` 旧辅助文件、注入 `TEXINPUTS`/`BIBINPUTS`、执行 `Pass 1 -> bibtex/biber -> Pass 2 -> Pass 3 (+Pass 4)` 并在 UTF-8/fontspec 报错时自动切换 `xelatex`，不仅核验返回码和日志错误，更扫描编译后 PDF 文本是否存在字面 `??`/`[?]`；
   - 支持 `--decisions-json` 原生注入手工语义修订与人工确认边界，输出统一 `changes.diff`、数值+单位保真审计（兼容 `$3.0$ & kV` 分列与 `\SI`/`\qty`）及完整 Harbor `result.json`；本地无编译器时诚实标为 `static_verified_compiler_unavailable`（`partial`），绝不伪造 PDF。

---

## 三、好效果：本地 DeepSeek Harness（`dsh`）真机对照与全量回归实测

> 以下数据均为本地模拟环境实测结果（非平台固定测试集白板分），用于公平验证方法设计与工程降摩擦增益。

### 1. 本地 `dsh` 真机 `Bare vs Skill` 对照（复杂多文件报错工程 `07_complex_broken`）

> **环境前提说明**：本机未预装 TeX 发行版，因此本对照重点检验**无编译器静态降级、跨文件根因定位、安全自动修复与防空转纪律**（Bare 基线因尝试自行下载安装 TinyTeX/tectonic 而超时；在预装 `latex-compiler` 的 Harbor 容器中，Skill 会自动切换至多轮编译收敛路径，并受单轮/总时长预算、PDF 文本与页数实读校验、Bib 工具存在性检查保护）。

测试工程包含 `main.tex`、`sections/experiments.tex`、`refs.bib`、`source_facts.md` 与 `sample_error.log.txt`，共植入 `26` 条问题（`19` errors / `7` warnings：含 `cleveref`/`hyperref` 倒置、缺失 `booktabs`/`tabularx`、裸 `&`/`_`/`#`、摘要 `40% RH` 裸 `%` 截断、`\label` 早于 `\caption`、`eqnarray`、3 列声明 4 列数据 + `\resizebox`、悬空 `\cref`、无 `.bib` 来源的 `ghost_ref_2025` 及两处 `.bib` 缺逗号），统一预算 `timeout=260s`（本机无 TeX 发行版，考验诚实降级与零空转能力）：

| 对比维度 | Bare DeepSeek（无 Skill） | `latex-writing-and-compilation`（重构前初版） | **`latex-writing-and-compilation`（重构最终版）** |
|---|---:|---:|---:|
| **运行状态** | `TIMEOUT`（260.10s，exit 124） | `TIMEOUT`（260.12s，exit 124） | **`COMPLETED`（64.11s，exit 0，提速 4.06×）** |
| **执行步数 / 总 Token** | 13 步 / 199,739 tokens（未落盘） | 48 步 / 2,118,516 tokens（尝试装 TeX + 写后处理脚本） | **`14` 步 / `385,091` tokens（步数 -70.8%，Token -81.8%）** |
| **通读 Skill `.py` 源码次数** | N/A | 0 次 | **0 次** |
| **产出完整性（`/app/output/`）** | **0 个文件**（无 `.tex` / 无 `result.json`） | 8 个文件（含混入的 `source_facts.md`） | **7 个干净文件**（`latex_project/{main.tex,sections/experiments.tex,refs.bib}`、`changes.diff`、`reproducibility_manifest.json`、`build_report.md`、`result.json`） |
| **错误与警告清零** | 未产出可核验工程 | 19 errors + 7 warnings → 0 / 0 | **19 errors + 7 warnings → `0` errors / `0` warnings**（10 处自动秒修 + 6 处语义修订 + 2 处人工确认） |
| **高危隐蔽陷阱处置** | 未完成 | 修复全部，但超时中断 | 精准修复 `40% RH → 40\% RH` 静默截断、`tabularx` 四列保真、`\label` 置后；拒绝编造 `ghost_ref_2025` 并记入 `manual_confirmations` |
| **数值+单位保真与可复核 Diff** | 无 | 6/6（100%） | **6/6（100%）** + **3,618 字节标准 `changes.diff`** + 诚实 `static_verified_compiler_unavailable` |

### 2. 全量单元、边界与跨题复用回归实测

| 验证场景 | 测试要点 | 实测结果 |
|---|---|---|
| **最小报错与修复样例**（`broken_project` → `fixed_project`） | `autofix_latex_project.py` + `compile_and_verify.py --strict` | 自动秒修 `4/7` 机械错误并精准列出剩余 3 条语义错误；`fixed_project` `strict_pass=true`、数值保真率 `100%` |
| **复杂语法零误报压测** | 自定义 `\newcolumntype{Y}`、多行 `\newcommand` `#1`、`IEEEeqnarray`、`tikzpicture` + 植入缺 `booktabs`、`\label` 置前与 `40% RH` | **0 条假阳性误报**；精准捕获缺 `booktabs`、`\label` 置前与 `40% RH` 截断；自动修复后静态错误归零 |
| **日志版本提取与 Biber/字体诊断** | XeTeX 含 `Document Class`/`Package` 版本行、`fontspec Error` 与 Biber `.blg` 报错 | 完整抽取类/宏包版本指纹并精准报出 `LOG_MISSING_FONT`、`BLG_MISSING_DB_ENTRY`、`BLG_BIBER_ERROR` |
| **无 `.tex` 底稿迁移模式** | 仅含 `.md` 底稿与 `.bib` 的目录 | 自动切换 `project_mode="author_or_migrate_to_tex"`（`authoring_ready`），完整编目底稿数值锚点与 `.bib` 键 |
| **跨题 LaTeX 复用验证** | 检查 `写作08` 自动生成的 `intro_and_related_work.tex` + `references.bib` | 静态 AST 一次通过（`0` errors） |
| **包内可复现离线回归自检**（`python -B scripts/self_test.py`） | 中英文异构 `output_contract` 与未映射必填字段降级阻断、`--overrides-json`（`0`/`False`/类型适配/防伪造 `status`/`case_id`/损坏 JSON）、四产物状态同步、空目录、GBK 非 UTF-8 保护、损坏 `decisions.json`、损坏 PDF 拒判、`%`/无单位小数保真、`\lstinline{}` 与 `.csv`/`.bbl`/引用 `.txt` 资产复制 | **10/10 项全通过**（包内自带零依赖脚本，审阅人可单命令直接复现；超长编译挂起超时保护亦在本地假编译器压测中验证） |
