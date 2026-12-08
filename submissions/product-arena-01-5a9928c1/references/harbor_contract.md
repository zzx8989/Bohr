# Harbor 评测运行契约（阅读03｜文献翻译）

- Skill 安装路径：`/skills/weekly-skill/`，所有脚本、模板与参考文件均须基于 `<SKILL_DIR>` 拼接相对路径。
- 资源限制：最多 **50 个 UTF-8 文本文件**，单文件 **≤ 500 KB**，总计 **≤ 2 MB**，禁止符号链接与任何二进制文件（含 `.pdf`/`.pyc`）。
- 执行预算：单案例至多 64 次模型请求 / 900 秒；先早存完整段落切分与首批译文，再分批续译并执行确定性校验。
- 输出位置：`/app/output/result.json`（保留 `/input/case.json` 全部 `output_contract` 字段与 `case_id`）、`bilingual_translation.md`、`translated_manuscript.md`、`translation_audit.md`、`glossary.json`。
- 诚实边界：遇到扫描无文字层、加密 PDF、图片型表格或模糊多义术语时，绝不靠猜补齐，须写入 `source_boundaries` / `uncertain_terms_and_sentences`。
