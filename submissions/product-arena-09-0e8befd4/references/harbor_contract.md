# Harbor 评测运行契约与交付自检规范（阅读14｜Nanopublication）

1. **目录与文件限制**
   - 评测时 Skill 安装于 `/skills/weekly-skill/`，所有脚本、词表、模板与参考文档路径必须以 `<SKILL_DIR>`（`SKILL.md` 所在目录）为基准动态拼接，**严禁硬编码任何个人本机路径**。
   - 提交包最多 **50 个 UTF-8 文本文件**，单文件 **≤ 500 KB**，总计 **≤ 2 MB**，禁止符号链接，严禁包含 `.pdf`、`.docx`、`.pptx`、`.png`、`.pyc` 等任何二进制文件。
   - 提交目录下所有文件均不得写入 API Key、Token 或账号凭证，也不得包含正式测试案例的预制答案。

2. **运行时输入输出约定**
   - 原始输入：`/input/case.json`、`task.md` 以及 `/input/`（或 `/app/work/`）下的真实科研文献材料（PDF、JATS XML、JSON、Markdown 或 TXT；PDF 无预提取答案层）。
   - 中间工作目录：`/app/work/`（存放 `source_passages.json`、`source_passages.md`、`nanopubs_draft.json`、`nanopub_audit.json` 等工作文件）。
   - 最终交付目录：`/app/output/`，必须包含：
     - `result.json`：完整保留 `/input/case.json` 中所有 `output_contract` 字段及 `case_id`，并写入诚实的 `status`（`completed` / `partial` / `failed`）、`reading_result`、`sources`、`evidence_and_boundaries`、`uncertainty`、`change_records`、`artifacts`、`summary`；
     - `nanopubs.json`：通过 `validate_nanopubs.py` 校验的结构化 Nanopublication 集合；
     - `nanopubs.jsonld`、`nanopubs.trig` 与 `nanopubs.nq`：基于同一规范四元组数据集导出的标准 W3C JSON-LD、RDF TriG 与 N-Quads 机器可读文件；
     - `nanopubs_report.md` 与 `nanopub_audit.md`：供人工复核逐条回到原文核对的证据追踪表与质量审计报告。

3. **诚实性、边界标注与预算保护**
   - 执行预算：64 次模型请求、900 秒、单次响应最多 16384 tokens（含推理）。务必**先用脚本确定性索引原文并尽早落盘可解析的中间结果**，再增量校订修正。
   - 遇到无文本层扫描件、加密受限 PDF、矢量转曲/图片型表格、原文未报告指标、无法判断因果方向或跨段落结论冲突时：
     - 严禁靠领域常识补造数值、页码或引文；
     - 在 `unresolved_or_rejected_claims` 或 `epistemic_status: "insufficient_evidence" / "conflicting_evidence"` 中如实记录原因、已检索的段落范围与建议人工接管位置，必要时将 `result.json` 的 `status` 设为 `"partial"` 或 `"failed"`。
