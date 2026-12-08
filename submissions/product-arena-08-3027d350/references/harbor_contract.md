# Harbor 评测运行契约与交付自检规范（阅读01｜文献文档解析）

1. **目录与文件限制**
   - 评测时 Skill 安装于 `/skills/weekly-skill/`，所有脚本、模板与参考文档路径必须以 `<SKILL_DIR>`（`SKILL.md` 所在目录）为基准动态拼接，严禁硬编码个人本地路径。
   - 提交包最多 **50 个 UTF-8 文本文件**，单文件 **≤ 500 KB**，总计 **≤ 2 MB**，禁止符号链接，严禁包含 `.pdf`、`.docx`、`.pptx`、`.png` 等二进制文件。
   - 提交目录下所有文件均不得写入 API Key、Token 或账号凭证。

2. **运行时输入输出约定**
   - 输入：`/input/case.json`、`task.md` 以及 `/input/`（或 `/app/work/`）下的真实科研 PDF（无预提取答案层）。
   - 工作目录：`/app/work/`（存放 `env_capabilities.json`、`parsed_document.json`、`audit_report.json` 等中间文件）。
   - 最终产物目录：`/app/output/`，必须包含：
     - `result.json`（保留 `case.json` 中全部 `output_contract` 字段和 `case_id`，诚实填写 `status`、`reading_result`、`evidence_and_boundaries`、`run_status`）
     - 结构化可读解析稿件（如 `/app/output/parsed_document.md` 与 `parsed_document.json`）
     - 基线对比审计报告（`/app/output/audit_report.md`）

3. **诚实性与预算保护**
   - 执行预算：64 次模型请求、900 秒、单次响应最多 16384 tokens。优先尽早保存中间结果，再执行审计与局部纠偏。
   - 遇到加密 PDF、无文字层扫描件、矢量曲线/图片型表格、未映射 PUA 乱码字体或页码偏移时，必须在 `boundaries_and_uncertainty` 中以页码/区域坐标如实标注，严禁脑补或编造无法提取的表格与公式内容。
