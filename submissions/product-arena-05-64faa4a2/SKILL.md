---
name: method-and-experiments-writer
description: >-
  Write, audit, and align academic Method and Experiments sections from scattered
  research artifacts (code, configs, logs, CSV tables, notes, and case.json).
  Extracts provenance-backed parameters, detects cross-file numeric conflicts and
  missing experimental details (steps, setup, seeds/repeats, datasets/specimens,
  baselines, reproducibility, concrete limitations), outputs editable Markdown/LaTeX
  drafts, clarification checklists, and Harbor-compliant result.json without
  fabricating unverified numbers.
---

# 方法与实验章节写作与证据对齐 Skill

本 Skill 用于将散落在代码、配置文件、实验日志、数据表和随手笔记中的科研材料，整理为**写得全、写得准、做得着、说得住**的《方法与实验》章节（支持 Markdown 与 LaTeX），并强制保证每条数值、参数和实验条件都有可回溯来源，显式暴露材料冲突与缺口。

## 1. 适用范围与触发条件

当遇到以下任意场景时启用本 Skill：
- 根据科研项目代码、配置（YAML/JSON/TOML/INI）、实验日志、CSV 表格或实验笔记撰写/改写论文或报告的《方法与实验》章节；
- 需要核查已有《方法与实验》草稿与实际代码/配置/日志是否一致，排查“脑补数值”“条件串台”“基线不公”“空泛局限性”；
- 在 Harbor 评测环境中运行 `写作09｜方法与实验章节写作` 任务（读取 `/input/case.json` 与 `task.md`，输出至 `/app/output/`）。

**适用学科**：同时覆盖**计算/AI 算法实验**（训练/验证/测试划分、超参、GPU/随机种子、基线预算）与**物理/机电/材料硬件实验**（试样制备、传感器与高压/力学台架、温湿度环境、重复次数、物理失效边界）。

---

## 2. 输入与输出规范

### 输入
- **Harbor 环境**：`/input/case.json`、`task.md` 以及 `/input/` 或 `/app/work/` 下的科研材料文件。
- **本地科研项目**：用户提供的工程目录（包含脚本、配置、日志、表格或初稿笔记）。

### 输出（Harbor 环境写入 `/app/output/`；本地模式写入指定输出目录）
1. **可编辑稿件**：`method_and_experiments.md`（或按题目要求输出 `.tex`），包含六大要素、参数与来源映射表、`EV-xxxx` 溯源标注及 `[待作者确认: GAP-xxx]` / `[冲突: CONFLICT-xxx]` 标记。
2. **结构化结果**：`result.json`（保留 `/input/case.json` 中全部 `output_contract` 字段和 `case_id`，并记录 `status`、`fact_source_mapping`、`version_and_boundaries`、`audit_summary`）。
3. **核验报告与追问清单**：`audit_report.md`、`clarification_checklist.md`（列出冲突、缺口、修改记录与待确认问题）。

---

## 3. 依赖与路径约定

- **运行环境**：Python 3.9+（脚本**仅使用 Python 标准库**，零第三方依赖，可离线运行）。
- **路径规则**：设 `<SKILL_DIR>` 为本 `SKILL.md` 所在目录（在 Harbor 中通常为 `/skills/weekly-skill`；本地使用时为 Skill 文件夹路径）。调用脚本与模板时均以 `<SKILL_DIR>` 为基准拼接路径，**不得硬编码任何个人本机路径**。

---

## 4. 标准执行流程（Closed-Loop Workflow）

> **核心铁律**：先抽取事实与冲突，再撰写/改写正文，最后跑脚本做数值与要素审计；**绝不为行文顺畅脑补未出现在原始材料中的数值、版本号或实验结论**。
> **预算守卫（64 轮上限）**：直接按下方命令执行脚本，**严禁阅读 `scripts/*.py` 源码**浪费上下文与轮次；完成核验（`status=pass` 或仅剩显式人工确认项）并写出 `/app/output/result.json` 后立即结束。

### 步骤 1：盘点输入与读取契约
1. 若存在 `/input/case.json` 和 `task.md`，先完整读取，确认：`case_id`、体裁/受众/语言（中文或英文）、目标格式（Markdown 或 LaTeX）、`output_contract` 字段要求与材料所在目录。
2. 查看 `<SKILL_DIR>/references/six_elements_rubric.md` 和 `<SKILL_DIR>/references/harbor_contract.md` 确认核查细则。

### 步骤 2：自动抽取证据、冲突与缺口
运行 `<SKILL_DIR>/scripts/extract_evidence.py` 扫描输入目录（可多次传 `--input-dir` 覆盖 `/input` 与 `/app/work`）：

```bash
python "<SKILL_DIR>/scripts/extract_evidence.py" \
  --input-dir /input \
  --out /app/work/evidence_inventory.json
```

检查输出的 `evidence_inventory.json`：
- `evidence_items`：每条参数/硬件/环境/统计事实均带有 `EV-xxxx` 编号、`source_file`、`locator`（键路径或行号）与 `source_kind`（`config`/`code`/`log`/`table`/`case`/`draft`）。
- `conflicts`：跨文件同名参数出现不同取值（如 `config` 与 `log` 或草稿不一致）时生成的 `CONFLICT-xxx`。
- `gaps`：对照六大要素自动识别的材料缺口 `GAP-xxx` 与草稿 `TODO/TBD` 标记。

### 步骤 3：撰写或改写《方法与实验》章节
基于 `<SKILL_DIR>/templates/method_experiments_template.md`（或 `.tex`）组织正文，严格满足以下四项准则：
1. **写得全（六大要素缺一不可）**：
   - **方法步骤**：分阶段写清 `输入 → 操作 → 输出 → 判定条件`，不把多步操作压成一句话。
   - **实验设置**：将训练/标定、验证/调参、正式测试流程明确隔离；写清硬件/台架型号、软件/固件版本、环境条件（温湿度/OS）、随机种子或重复次数 `n`。
   - **参数与来源**：构造完整的参数表（`参数名 | 符号 | 取值 | 单位 | 作用对象 | 来源定位`），与正文数值 100% 对齐。
   - **数据集与划分 / 试样与工况**：写清名称、版本/批次、规模/尺寸、预处理、划分比例或工况矩阵。
   - **对照实验**：写清基线/对照组版本、**同预算/同工况校验**（不一致处必须标明）、评价指标与统计方式（均值±标准差等）。
   - **可复现性与限制条件**：给出可执行的复现命令或装配/BOM 入口；限制条件必须落到**具体失效触发场景与物理/数据边界**，禁止空泛套话。
2. **写得准**：正文每个数值与参数表项后标注对应 `[EV-xxxx]`（如 `3.0 kV [EV-0009]`）。一级证据（`config`/`code`/`log`/`table`）优先于二手草稿。
3. **说得住（冲突与缺口显式保留）**：
   - 遇到 `CONFLICT-xxx`：不得静默择一，必须在正文/表格及追问清单中并列两方来源与数值，标为 `[冲突: CONFLICT-xxx]`。
   - 遇到 `GAP-xxx` 或原始材料未记录的值：不得脑补常见默认值，必须标为 `[待作者确认: GAP-xxx]`，并按 `<SKILL_DIR>/templates/clarification_checklist.md` 生成逐项追问问题。

### 步骤 4：自动化对齐核验与迭代修正
写完初稿后，立即运行 `<SKILL_DIR>/scripts/verify_alignment.py`：

```bash
python "<SKILL_DIR>/scripts/verify_alignment.py" \
  --draft /app/output/method_and_experiments.md \
  --evidence /app/work/evidence_inventory.json \
  --out-json /app/work/audit_report.json \
  --out-md /app/output/audit_report.md
```

重点检查 `audit_report.md` 中的四类结果：
- `six_elements_coverage` 是否全部为 `true`；
- `ungrounded_unit_claims` 是否为 `0`（若存在未匹配且未标待确认的数值，立刻回查原文或补标 `[待作者确认]`）；
- `table_issues` 是否为 `0`（确保参数表每行均有来源定位且数值与证据一致）；
- `rhetoric_warnings` 是否存在空泛局限性套话或无数据支撑的绝对化结论，如有则改写为具体边界与量化表述，并重新运行 `verify_alignment.py` 直至状态为 `pass`（或仅剩需人工确认的显式占位）。

### 步骤 5：组装结构化 `result.json` 与交付检查
运行 `<SKILL_DIR>/scripts/build_result_json.py` 生成最终 `/app/output/result.json`：

```bash
python "<SKILL_DIR>/scripts/build_result_json.py" \
  --case-json /input/case.json \
  --evidence /app/work/evidence_inventory.json \
  --audit /app/work/audit_report.json \
  --draft /app/output/method_and_experiments.md \
  --audit-md /app/output/audit_report.md \
  --checklist-md /app/output/clarification_checklist.md \
  --out /app/output/result.json
```

若发现关键输入缺失、文件解析异常或存在未决冲突，`build_result_json.py` 会自动将 `status` 诚实保持为 `partial`（切勿强行覆盖为 `completed`）。

---

## 5. 异常处理与边界策略

| 异常情况 | 处理方式 |
|---|---|
| 输入目录缺少代码/配置，只有口述笔记 | 正常抽取 `draft` 证据并在 `gaps` 中提示缺少一级证据（配置/日志），所有关键参数在报告中标注需核对原文。 |
| 配置文件语法损坏（如非标准 JSON/YAML/Python/空 CSV） | `extract_evidence.py` 安全跳过报错文件不崩溃，并在 `parse_errors`、`scanned_files` 与 `gaps` 中显式记录异常；`verify_alignment.py` 与 `build_result_json.py` 会透出该异常并自动降级为 `partial`，Agent 应直接查看原始文本并在正文中注明。 |
| 存在跨文件参数冲突（`CONFLICT-xxx`） | 保留双方数值与位置，列入 `clarification_checklist.md`，`result.json` 的 `status` 设为 `partial`。 |
| 工具缺失或某一步执行失败 | 保留已完成的部分产物，在 `result.json` 中诚实记录 `status: partial/failed` 及具体限制，严禁伪造输出。 |

---

## 6. 最小调用示例（仅作示例参考，非正式案例结果）

本 Skill 在 `<SKILL_DIR>/examples/electrostatic_footpad_srtp/` 提供了一组构造的**最小示意示例（Example Only）**：
- **示例输入**：`rig_config.yaml`（含 `applied_voltage: 3.0 kV` 等电极与环境参数）、`adhesion_trials.csv`（8 条玻璃/亚克力吸附力测试记录）、`lab_notes_draft.md`（含故意制造的 `2.5 kV` 冲突与 `TBD` 传感器缺口）。
- **调用命令**：
  ```bash
  python "<SKILL_DIR>/scripts/extract_evidence.py" --input-dir "<SKILL_DIR>/examples/electrostatic_footpad_srtp/inputs" --out /tmp/ex_ev.json
  python "<SKILL_DIR>/scripts/verify_alignment.py" --draft "<SKILL_DIR>/examples/electrostatic_footpad_srtp/sample_output_example.md" --evidence /tmp/ex_ev.json --out-json /tmp/ex_audit.json --out-md /tmp/ex_audit.md
  ```
- **示意输出**：见 `<SKILL_DIR>/examples/electrostatic_footpad_srtp/sample_output_example.md`（已明确标明为示例，演示如何带 `EV-xxxx` 溯源输出六大要素并自动抓出 `CONFLICT-001` 与 `GAP-001`）。
