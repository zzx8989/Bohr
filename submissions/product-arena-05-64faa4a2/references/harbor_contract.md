# Harbor 评测运行契约与交付自检规范

1. **目录与文件限制**
   - 评测时 Skill 安装于 `/skills/weekly-skill/`，因此所有脚本与模板路径必须使用**相对 Skill 根目录的动态路径**，禁止硬编码本地用户路径。
   - 资源包最多 **50 个 UTF-8 文本文件**，单文件 **≤ 500 KB**，总计 **≤ 2 MB**，禁止符号链接。

2. **运行时输入输出约定**
   - 输入：`/input/case.json`、`task.md` 以及随题提供的代码/配置/日志/论文材料（可能位于 `/input/` 或 `/app/work/`）。
   - 工作目录：`/app/work/`（中间文件如 `evidence_inventory.json`、`audit_report.json` 放于此）。
   - 最终产物目录：`/app/output/`，必须包含：
     - `result.json`（保留 `case.json` 中全部 `output_contract` 字段和 `case_id`，诚实填写 `status`、`fact_source_mapping`、`version_and_boundaries`）
     - 可编辑稿件（如 `/app/output/method_and_experiments.md` 或 `.tex`）
     - 核验报告与作者追问清单（如 `/app/output/audit_report.md`、`clarification_checklist.md`）

3. **诚实性与预算保护**
   - 执行预算：64 次模型请求、900 秒、单次响应最多 16384 tokens。优先尽早保存阶段性文件，再运行校验脚本迭代修正。
   - 若工具缺失、输入材料缺损或存在无法自行裁决的冲突，`status` 应诚实设为 `partial` 或 `failed`，严禁伪造实验数据或运行输出。
