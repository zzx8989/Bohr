# Harbor 评测运行契约（阅读10｜文献总结与结构化笔记）

- Skill 安装路径：`/skills/weekly-skill/`，所有脚本、模板与规范均通过 `<SKILL_DIR>` 相对路径引用。
- 资源限制：最多 **50 个 UTF-8 文本文件**，单文件 **≤ 500 KB**，总计 **≤ 2 MB**，禁止符号链接与二进制文件。
- 输入与输出：读取 `/input/case.json`、`task.md` 及真实原文；输出 `/app/output/result.json`（保留全部 `output_contract` 字段与 `case_id`）、`literature_notes.json`、`literature_notes.md`、`knowledge_units.jsonl` 与 `notes_audit.md`。
- 诚实边界：遇到扫描无文字层、加密 PDF、图片型表格缺失数值或原文未报告参数时，写入 `unreported_items` 与 `skeleton_warnings`，绝不脑补。
