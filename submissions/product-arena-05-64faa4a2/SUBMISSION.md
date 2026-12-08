# 方法与实验章节写作（`method-and-experiments-writer`）

## 1. 好任务：为什么科研人员在方法与实验章节最容易翻车

科研论文的方法（Method）与实验（Experiments）章节往往分布在代码、配置文件、实验日志与零散草稿四类异构材料中。普通模型直接“根据笔记润色成文”时存在三类高频风险：

1. **盲信口述覆盖一级证据**：草稿记错电压/超参（例如实验日志写 `2.5 kV` 而配置文件 `rig_config.yaml` 为 `3.0 kV`），模型常直接挑一个值写死，掩盖真实批次差异。
2. **遗漏可复现六要素与单位溯源**：省略数据集划分、对照组设定、随机种子/重复次数、具体失效边界，甚至在无原始记录支撑时编造百分比或物理量数值。
3. **混入空泛局限性套话与绝对化修辞**：用“取得显著提升、在所有场景下有效”替代可核验边界，或把 `[待作者确认]` 当成已完成输出。

---

## 2. 好作品：Skill 架构与确定性审计流水线

本 Skill（`method-and-experiments-writer`）将方法与实验章节写作拆解为**先证据清单、再对齐起草、最后刚性验真与结构化封装**的闭环：

1. **多源证据分层抽取（[scripts/extract_evidence.py](scripts/extract_evidence.py)）**
   - 依据 [references/evidence_source_priority.md](references/evidence_source_priority.md) 划分证据优先级：一级真值（代码/配置/试验表格）优先于二级口述草稿；
   - 自动给每条事实分配 `EV-xxxx` 唯一编号与精确文件行号/键位定位；
   - 自动检测跨文件同名参数冲突（`CONFLICT-xxx`）以及随机种子、重复次数 `n`、具体失效边界与 `TBD` 缺口（`GAP-xxx`）。
2. **六要素对齐起草与待确认清单（[templates/method_experiments_template.md](templates/method_experiments_template.md)、[templates/clarification_checklist_template.md](templates/clarification_checklist_template.md)）**
   - 严格覆盖**方法流程、实验装置/环境、关键参数与来源定位、数据集与样本划分、基线与对照设定、可复现性与失效边界**六大要素；
   - 对无法在一级材料中落盘的缺失项或冲突项显式保留 `[冲突: CONFLICT-xxx]` / `[待作者确认: GAP-xxx]`，严禁脑补；同时适配 [references/journal_method_styles.md](references/journal_method_styles.md) 的英文/中文学术排版规范。
3. **零容忍定量与溯源审计（[scripts/verify_alignment.py](scripts/verify_alignment.py) + [scripts/build_result_json.py](scripts/build_result_json.py)）**
   - `verify_alignment.py` 对输出草稿执行六要素覆盖检查、带单位数值的一级证据锚点匹配、参数表来源核验与修辞警告检测；
   - `build_result_json.py` 自动按输入 `/input/case.json` 的 `output_contract` 回填核心字段，并将 `summary`、`sources`、`target_artifact`、`fact_source_mapping`、`version_and_boundaries`、`uncertainty`、`artifacts` 写入结构化 `result.json`；当发现高危缺口或未决冲突时诚实置为 `partial`。

---

## 3. 好效果：本地可复现对照与实测结果

以下数据均为本地运行脚本得到的真实可复现结果（**非平台正式基准得分**）：

### 3.1 Bare Draft（无约束直写） vs Skill 审计闭环对照

在最小科研工程示例 [examples/electrostatic_footpad_srtp/](examples/electrostatic_footpad_srtp/) 上（输入包含 `rig_config.yaml`、`adhesion_trials.csv` 与刻意注入 `2.5 kV` 冲突及 `TBD` 传感器的 `lab_notes_draft.md`），对比无约束直写草稿与本 Skill 流程：

| 对比维度 | Bare Draft（无约束直写对照） | `method-and-experiments-writer`（本 Skill） |
|---|---|---|
| 跨文件冲突检测 | 未识别，直接写死 `2.5 kV` | 自动检出 `CONFLICT-001`（`2.5 kV` vs `3.0 kV`）并保留双源定位 |
| 未决缺口隔离 | 忽略或脑补 `TBD` 传感器参数 | 自动检出 `GAP-001`（高危）并生成澄清清单条目 |
| 六大要素完整性 | `3 / 6`（缺参数表、数据集划分、复现局限） | `6 / 6`（`all_six_elements_covered: true`） |
| 带单位数值溯源 | `0` 条Grounded，`5` 条未溯源数值（`ungrounded_unit_claims=5`） | `15` 条带单位声明全部落盘（`ungrounded_unit_claims=0`） |
| 引用锚点与表格核验 | `0` 个 `[EV-xxxx]` 锚点 | `35` 次 `[EV-xxxx]` 引用、`table_issues=0`、`rhetoric_warnings=0` |
| `audit_report.status` / `result.status` | `needs_revision`（不通过） | `audit=pass`；因存在真实输入冲突诚实输出 `partial` |

### 3.2 本地工程真实资料提取实测

对本地项目工作目录 `../srtp_pad`（包含 6 个文件，其中超限 PDF 由脚本按 `exceeds_512KB` 安全跳过，完整解析 `antigravity.md` 等可文本读取材料）运行 `extract_evidence.py`：
- 共抽取 **49** 条分类证据（`method_steps: 8`、`experimental_setup: 6`、`parameters_and_sources: 18`、`datasets_and_splits: 6`、`baselines_and_comparisons: 8`、`reproducibility_and_limitations: 3`）；
- 自动识别并列出 **2** 项待补缺口：`GAP-001`（缺少随机种子或独立重复实验次数 `n`）与 `GAP-002`（缺少具体失效场景与适用边界），供作者在定稿前逐条核验。
