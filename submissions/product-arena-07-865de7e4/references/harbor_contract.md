# Harbor 评测运行契约（写作13｜LaTeX 写作与编译）

- Skill 安装路径：`/skills/weekly-skill/`，所有脚本、模板与规范均以 `<SKILL_DIR>` 拼接相对路径。
- **提交包限制（极其重要）**：提交目录仅收 UTF-8 文本文件（最多 **50 个**，单文件 **≤ 500 KB**，总计 **≤ 2 MB**，无符号链接），**严禁在提交目录放置 `.pdf`、`.png` 等二进制文件**！
- **运行时交付**：在 Harbor `/app/output/` 下交付可继续编辑的 `.tex`/`.bib` 源码、编译后的 `.pdf` 及真实渲染预览 PNG（如 `pdf-render-tool` / `pdftoppm`）、`reproducibility_manifest.json`、`build_report.md` 与保留全部 `output_contract` 字段和 `case_id` 的 `result.json`。
- 诚实边界：当运行环境无 TeX 编译器或缺少宏包/字体/模板 `.cls` 时，**严禁伪造编译成功或假 PDF**，必须诚实记录 `compilation_mode` 与可复现命令清单。
