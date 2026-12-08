# 作品提交说明（阅读10｜文献总结与结构化笔记）

## 一、好任务：解决什么真实科研痛点

普通大模型做文献总结时常常输出“好看但不可用”的通篇摘要，存在四类实际障碍：
1. **脱离原论文论证结构**：强行套用通用八股模板，打乱了原论文章节先后顺序，丢失节间论证承接关系；
2. **丢失成立前提与失效边界**：记了结论数值（如“吸附力可达 37 N”），却丢掉了让结论成立的前提条件与失效边界（如“墙面介电常数 2→10、±1000 V、过薄绝缘膜会电击穿”），导致跨篇横向比较失效；
3. **双栏 PDF 错序、无细粒度锚点、数字易脑补**：直接读复杂双栏期刊 PDF 易出现串栏与超时；只写笼统出处，缺乏精确 `P-xxxx`/`TAB-xxx` 锚点及定量原文核对；
4. **手写大 JSON 摩擦高且不可横向比较**：要求 Agent 手写完整嵌套结构易在长论文上耗尽预算，且输出纯文本难以直接用于多篇并排对比与程序化检索。

本作品开发 `structured-literature-notes` Skill，紧扣“对得上、留得住、找得回、用得上”，打通**双栏防串栏骨架抽取 → 紧凑语义包（`notes_pack.json`）→ 四维严格审计 → 结论前提矩阵/JSONL/横向对比 CSV 一键闭环**。

---

## 二、好作品：核心方法与关键升级

1. **多格式论文骨架与有效锚点提取（`scripts/parse_paper_structure.py`）**：支持 PDF（`fitz` 或含 `pypdf 6.x` 同栏 `tm[5]` 坐标回跳防串栏修复与 PUA 符号恢复的纯 Python 引擎）、JATS XML（兼容 `.xml.txt`）、LaTeX、JSON 与 Markdown；原样提取 `sections` 论证顺序（精准区分含正文的核查核心节与 0 段空容器标题）、自动探测 DOI/年份线索，并预提取定量与前提/失效边界候选句。
2. **紧凑语义包编译器与单命令原子闭环（`scripts/apply_notes_pack.py`）**：Agent 只需编写精简 `notes_pack.json`，脚本自动继承论文元数据、回填精确 `section_title` 与页码/行号 `locator`、解析图表别名（`Table 1 → TAB-001`）、确定性组装**结论—成立前提—失效边界对照矩阵（`claim_precondition_matrix`）**，并通过 `--finalize-dir --strict` 一键串联编译、四维审计、全套渲染与 Harbor `result.json` 组装。
3. **四维确定性审计（`scripts/audit_notes.py`）**：
   - **对得上**：核查 `section_summaries` 是否按原论文 `sections` 顺序覆盖全部核心节并说明 `argument_role` 与 `transition_to_next`；
   - **留得住**：核查 `paper_card` 七大要素、定量发现的**前提条件绑定率（`precondition_binding_rate`）**及 `machine_verified` / `needs_manual_check` / `not_reported` 分类；
   - **找得回**：校验全部锚点真实存在于 `valid_anchor_index`，对定量测量数值执行原文绑定核验（同时剥离 `Section 2`/`Table 1` 等结构编号以消除误报）；
   - **用得上**：校验 `knowledge_units` 规范术语去重及同词同条件下的潜在篇内数值冲突。
4. **多通道复用导出与 Harbor 组装（`scripts/render_notes.py` + `scripts/build_result_json.py`）**：输出五段式 `literature_notes.md`（横向可比论文卡片 + **结论—成立前提—失效边界矩阵** + 原序章节承接链 + 可检索知识点与分类倒排索引 + 未报告清单）、扁平 `knowledge_units.jsonl`、标准 UTF-8-SIG 多篇横向对比 **`comparable_card.csv`** 及 Harbor 合规 `result.json`。

---

## 三、好效果：本地真机 `dsh` Bare vs Skill 对照与回归实证

以下均为本地脚本与本地 DeepSeek Harness（`dsh`）真实论文模拟对照结果（清晰标明为本地模拟，非平台正式白板）：

### 3.1 本地 `dsh` 真机 `Bare vs Skill` 对照（10 页真实双栏期刊 PDF `Liu2013_EC_WallClimbing.pdf`，限时 260s）

| 运行模式 | 完成状态与耗时 | 步数 / Token 消耗 | 核心产出与质量对比 |
|---|---|---:|---|
| **`Bare` 基线**（无 Skill） | **260.08s 超时**（`exit=124`） | 21 步 / 417,365 | **`0` 个输出文件（`output_files: []`）**，无 `result.json`、无卡片、无章节笔记与知识点库 |
| **`Skill`（首轮优化前）** | 195.98s 完结（`exit=0`） | 35 步 / 2,410,589 | 暴露出空容器标题标识歧义、参考/脚本读屏开销及 Windows CSV `\r\r\n` 换行问题 |
| **`Skill`（最终版）** | **`69.06s` 首次即零错完结**（`completed`，`exit=0`） | **`8` 步 / `233,131`**（较首轮步数 **-77.1%**、Token **-90.3%**、提速 **2.84 倍**；较超时 Bare Token 再省 **44.1%**，`0` 次通读源码） | 全套 7 份产物 + Harbor `result.json` 完整落盘；**19/19（100.0%）核心章节原序覆盖**；**61/61（100.0%）锚点与定量数值原文核验通过**；**100.0% 结论前提绑定（7 行结论-前提-边界矩阵）**；`14` 条可检索 JSONL 知识点 + 规范单行 `comparable_card.csv` + 明确区分 `28` 项 `machine_verified`、`1` 项 `needs_manual_check`（Fig. 13 曲线读数）与 `6` 项显式未报告边界（**0 errors / 0 warnings**） |

### 3.2 单元测试、反例陷阱与真文回归

| 测试对象 | 验证动作 | 实测结果 |
|---|---|---|
| **最小紧凑 Pack 闭环示例**（`examples/minimal_notes_example/sample_paper.md`） | `parse_paper_structure.py` + `apply_notes_pack.py --finalize-dir --strict` | 核心章节覆盖 `100.0%`、锚点及数值核验 `14/14`（`100.0%`）、前提绑定 `100.0%`（`0` errors / `0` warnings），导出 `literature_notes.md`、`knowledge_units.jsonl`、`comparable_card.csv` 与 `result.json`（`honest_status="completed"`） |
| **反例拦截测试**（`literature_notes_trap.json`） | 故意打乱章节顺序、删除核心章节、塞入伪造锚点 `P-9999` 与脑补数值 `99.9` | `audit_notes.py --strict` 精准拦截 `3` 类阻断错误（`SECTION_ORDER_VIOLATION`、`MISSING_CORE_SECTIONS`、`NONEXISTENT_ANCHOR`） |
| **真实论文 `Liu2013_EC_WallClimbing.pdf`（10 页）** | `parse_paper_structure.py` 移植 `tm[5]` 防串栏修复验证 | 精准恢复 180 个 PUA 符号、第 3 页零串栏、自动识别 DOI `10.5772/54634` 与年份 `2013`，抽取 24 节（19 核心节）、85 段落、15 图注与 8 行 `Table 1` |
| **真实论文 `Gu2018_SoftWallClimbing.pdf`（13 页）** | 骨架抽取与全量核心节原序总结回归 | 抽取 18 节、149 段落、17 图注、1 表、47 定量候选与 7 前提边界候选，核心章节原序与锚点数值审计 100% 通过 |
