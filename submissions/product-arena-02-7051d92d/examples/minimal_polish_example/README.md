# 最小学术润色与断言升级拦截示例（Example Only）

> **重要声明**：本目录所有示例与结果仅作接口及保真度审计演示（**Example Only / 非平台正式测评案例结果**）。

- `draft_paper.tex`：包含 LaTeX 公式、`\cite{guo2020}`、`\ref{fig:pad}`、主谓一致语法错误、口语/宣传化用词（`obviously`、`revolutionary`）、术语大小写/连字符漂移（`electro-adhesion` vs `Electroadhesion`）以及关键限定条件（`may under dry conditions (< 55% RH)` 与 `3.0 kV`）的示例草稿。
- `glossary.json`：锁定术语表。
- `polish_ledger_pass.json`：保留全部锚点与限定强度、消除语法与宣传腔、附带逐句理由的合规润色账本。
- `polish_ledger_trap.json`：故意删除 `may` 并升级为 `proves`、且把 `3.0 kV` 改成 `3.5 kV` 的反例，用于验证 `audit_polish_fidelity.py` 的拦截能力。
