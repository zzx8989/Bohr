# 最小结构化文献笔记示例（Example Only）

> **重要声明**：本目录所有样本仅用于演示接口、紧凑语义包闭环与四维核验流程（**Example Only / 仅作示例参考，非平台正式测评案例结果**）。

- `sample_paper.md`：含引言、材料制备、实验结果与局限讨论的科研论文片段。
- `sample_case.json`：最小模拟 Harbor `case.json`（含 `case_id` 与标准 `output_contract`，仅作演示）。
- `notes_pack_pass.json`：精简紧凑语义包输入，用于配合 `apply_notes_pack.py --finalize-dir --strict` 一键生成全套产物与 `result.json`。
- `literature_notes_pass.json`：编译后的 `v1.1` 完整结构化笔记（含单条发现的 `preconditions`、`precondition_anchors`、`counterexample_or_limit`、`limit_anchors` 及 `claim_precondition_matrix`）。
- `literature_notes_trap.json`：故意植入 `5` 类独立阻断缺陷的反例（章节逆序、漏节、伪造锚点 `P-9999`、编造数字 `99.9 kPa`、单位错配 `15.8 MPa`），用于验证 `audit_notes.py --strict` 的拦截能力。
- `sample_output_example.md`：基于 `sample_paper.md` 运行闭环后的最小示意输出摘录（标明为 Example Only）。
