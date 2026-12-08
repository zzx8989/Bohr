# 最小结构化文献笔记示例（Example Only）

> **重要声明**：本目录所有样本仅用于演示接口与四维核验流程（**Example Only / 仅作示例参考，非平台正式测评案例结果**）。

- `sample_paper.md`：含引言、材料制备、实验结果与局限讨论的科研论文片段。
- `literature_notes_pass.json`：按原论文章节顺序组织、保留成立前提、绑定真实锚点且通过 `--strict` 审计的规范结构化笔记。
- `literature_notes_trap.json`：故意植入章节逆序、伪造锚点 `P-9999` 与编造数字 `99.9` 的反例，用于验证 `audit_notes.py` 的拦截能力。
