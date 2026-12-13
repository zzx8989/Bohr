# 最小学术润色与断言升级拦截示例（Example Only）

> **重要声明**：本目录所有示例与结果仅作接口及保真度审计演示（**Example Only / 非平台正式测评案例结果**）。

- `draft_paper.tex`：包含 LaTeX 公式、`\cite{guo2020}`、`\ref{fig:pad}`、主谓一致语法错误、口语/宣传化用词（`obviously`、`revolutionary`）、术语大小写/连字符漂移（`electro-adhesion` vs `Electroadhesion`）以及关键限定条件（`may under dry conditions (< 55% RH)` 与 `3.0 kV`）的示例草稿。
- `glossary.json`：锁定术语表。
- `edit_pack_pass.json`：主流程 `apply_polish_pack.py --finalize-dir --strict` 使用的最小稀疏补丁合规示例（平均词级编辑率 `12.7%`，`0` errors / `0` warnings）。
- `edit_pack_trap.json`：主流程反例陷阱包，故意删除 `may` 升级为 `proves`、篡改 `3.0 kV → 3.5 kV`、编造 `98.5%` 与 `\cite{fake2025}`、混用 `electro-adhesion` 并删去 `do not`，用于验证 `--strict` 拦截全部 `6` 类阻断错误。
- `polish_ledger_pass.json` / `polish_ledger_trap.json`：由上述 `edit_pack_pass.json` / `edit_pack_trap.json` 编译派生的完整账本正/反例（与稀疏补丁 100% 同源互证，供独立调用 `audit_polish_fidelity.py` 时使用）。
