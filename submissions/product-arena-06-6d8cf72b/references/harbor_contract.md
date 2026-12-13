# Harbor 评测运行契约（阅读10｜文献总结与结构化笔记）

- **Skill 安装路径**：`/skills/weekly-skill/`，所有脚本、模板与规范均通过 `<SKILL_DIR>` 相对路径或脚本自身的 `__file__` 定位引用。
- **资源红线**：最多 **50 个 UTF-8 文本文件**（统一 LF 换行），单文件 **≤ 500 KB**，总计 **≤ 2 MB**，禁止符号链接、二进制文件与 `__pycache__`。
- **预算限制**：单案例最多 **64 次模型请求**、**900 秒**、单次输出上限 **16,384 tokens**（含推理）。
- **输入与输出**：
  - 读取 `/input/case.json`、`/input/task.md` 及真实原论文文件（禁止将 `task.md` / `case.json` 误作论文本体）。
  - 最终产出写入 `/app/output/`，核心为 `/app/output/result.json`（保留原 `case_id` 与全部 `output_contract` 字段，不填伪造占位值），并输出 `status`、`summary`、`sources`、`reading_result`、`evidence_and_boundaries`、`uncertainty`、`change_records`、`artifacts`、`run_status`，配套交付 `literature_notes.json`、`literature_notes.md`、`knowledge_units.jsonl`、`comparable_card.csv`、`notes_audit.json` 与 `notes_audit.md`。
- **诚实降级与边界**：遇到扫描无文字层、加密 PDF、图片/矢量表格缺失数值、缺解析后端或无法满足的 `output_contract` 字段时，写入 `unreported_items` / `skeleton_warnings` / `unfulfilled_contract_fields` 与 `manual_confirmation_needed`，并单调降级为 `partial` 或 `failed`，绝不脑补。
