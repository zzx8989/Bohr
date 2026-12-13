# 作品提交说明（阅读10｜文献总结与结构化笔记）

## 一、好任务：解决什么真实科研痛点

普通大模型做文献总结时常常输出“好看但不可用”的通篇摘要，存在四类实际障碍：
1. **脱离原论文论证结构**：强行套用通用八股模板，打乱了原论文章节先后顺序，丢失节间论证承接关系；
2. **丢失成立前提与失效边界**：记了结论数值（如“吸附力可达 37 N”），却丢掉了让结论成立的前提条件与失效边界（如“墙面介电常数 2→10、±1000 V、过薄绝缘膜会电击穿”），导致跨篇横向比较失效；
3. **双栏 PDF 错序、无细粒度锚点、数字/单位易脑补**：直接读复杂双栏期刊 PDF 易出现串栏与超时；只写笼统出处，缺乏精确 `P-xxxx`/`TAB-xxx` 锚点及定量数值、单位与比较符原文核对；
4. **手写大 JSON 摩擦高且契约易失真**：要求 Agent 手写完整嵌套结构易耗尽预算，且部分方案在契约字段未满足或局部解析失败时仍误报 `completed`。

本作品开发 `structured-literature-notes` Skill，紧扣“对得上、留得住、找得回、用得上”，打通**双栏防串栏骨架抽取 → 紧凑语义包（`notes_pack.json`）→ 共享 SSOT 四维严格审计 → 结论前提矩阵/JSONL/横向对比 CSV 与 Harbor `result.json` 原子闭环**。

---

## 二、好作品：核心方法与关键升级

1. **共享 SSOT 底座与容错输入校验（`scripts/notes_common.py`）**：统一严格 JSON 读写（禁止 `NaN`/`Infinity`）、原子文件落盘、枚举状态白名单（拒绝将未知状态静默升格为 `machine_verified`）、全 Unicode 术语规范键，以及**数值 + 单位 + 比较符极性**联合抽取校验与多篇 `DOCk:` 锚点命名空间。
2. **多格式论文骨架与有效锚点提取（`scripts/parse_paper_structure.py`）**：支持 PDF（`fitz` 优先并在打开异常时安全回退至含 `pypdf 6.x` 同栏 `tm[5]` 防串栏与 PUA 符号恢复引擎，或 `pdftotext` CLI 含扫描页/空表告警）、JATS XML（兼容 `.xml.txt`，修正 `<body>` 尾段归属）、LaTeX（修复同行 `\begin{abstract}...\end{abstract}` 环境吞噬）、JSON 与 Markdown；原样提取 `sections` 论证顺序与 `Core` 标记，自动探测 DOI/年份线索。
3. **紧凑语义包编译器与原子闭环（`scripts/apply_notes_pack.py` + `scripts/build_result_json.py`）**：Agent 只需编写精简 `notes_pack.json`（可选附带 `task_answers` 应对题面定向问答与 `contract_overrides`），脚本确定性继承元数据、回填 `section_title` 与 `locator`、解析图表别名，并原子落盘全部产物与 Harbor `result.json`；严格保留合法 `case_id`（含 `0`），绝不将摘要或模板占位塞入未满足的 `output_contract` 字段，局部解析缺失或契约未满足时单调降级为 `partial` 或 `failed`。
4. **四维确定性审计（`scripts/audit_notes.py`）**：
   - **对得上**：核查 `section_summaries` 是否按原论文 `sections` 顺序覆盖全部核心节（避免 0 核心节虚报 100%）、说明 `argument_role` 与 `transition_to_next`；
   - **留得住**：核查 `paper_card` 七大要素、严格按单条发现独立计算**前提条件绑定率（`precondition_binding_rate`）**及 `machine_verified` / `needs_manual_check` / `not_reported` 分布（`needs_manual_check` 文本缺失数值降级为人工复核告警而非 `--strict` 死锁）；
   - **找得回**：校验全部引用锚点（含 `checked_anchors` 与 `precondition_anchors`）并执行**数值 + 单位 + 比较符极性**原文绑定核验（剥离 `Section 2`/`Table 1` 等结构编号且不采信节标题数字）；
   - **用得上**：校验 `knowledge_units` 全 Unicode 术语去重及同词同条件下的篇内数值冲突。
5. **多通道复用导出（`scripts/render_notes.py`）**：输出五/六段式 `literature_notes.md`、扁平 `knowledge_units.jsonl`、规范 LF 换行 UTF-8-SIG 横向对比 **`comparable_card.csv`**（不在结论矩阵中跨锚点盲目复制全局前提）。

---

## 三、好效果：本地验证、对抗回归与历史模拟记录

以下均为本地脚本、`self_test.py` 及历史本地 DeepSeek Harness（`dsh`）真实论文模拟对照记录（**清晰标明为本地验证与本地模拟，非平台正式白板**）：

### 3.1 独立对抗自测与反例拦截（当前提交版本实测）

| 验证对象 | 验证动作 | 实测结果 |
|---|---|---|
| **Red→Green 对抗自测套件**（`python -B scripts/self_test.py`） | 覆盖 `output_contract` 假完成/`case_id=0`、`15.8 MPa` 单位篡改、比较符反转、全局前提交叉虚报、`partial` 透传、未知状态/`NaN`/标量行/混合 `authors`/损坏 JSON、LaTeX 同行环境、JATS 尾段、`needs_manual_check` 无死锁、`task_answers` 与多文档汇总、Harbor 合规检查 | **`9/9` 全量通过**（`0` CRLF、`0` symlink、`0` `__pycache__`） |
| **最小紧凑 Pack 闭环示例**（`examples/minimal_notes_example/`） | `parse_paper_structure.py` + `apply_notes_pack.py --finalize-dir --strict`（配合 `notes_pack_pass.json` 与 `sample_case.json`） | 核心章节覆盖 `100.0%`、锚点/数值/单位核验 `14/14`（`100.0%`）、前提绑定 `100.0%`（`0` errors / `0` warnings），导出全套产物与 `result.json`（`status="completed"`，`case_id="example-notes-01"`） |
| **独立反例拦截测试**（`literature_notes_trap.json`） | 故意逆序章节、遗漏核心节、伪造 `P-9999` 锚点、注入 `99.9 kPa` 编造数值与 `15.8 MPa` 单位篡改（分别触发） | `audit_notes.py --strict` 精准拦截 **`5`** 个阻断错误（`SECTION_ORDER_VIOLATION`、`MISSING_CORE_SECTIONS`、`NONEXISTENT_ANCHOR`、`UNGROUNDED_NUMERIC_CLAIM`、`UNGROUNDED_UNIT_MISMATCH`） |
| **真实论文 `Liu2013_EC_WallClimbing.pdf`（10 页）** | `parse_paper_structure.py` 移植 `tm[5]` 防串栏修复后回归验证 | `status="completed"`，恢复 `180` 个 PUA 符号、自动识别 DOI `10.5772/54634` 与年份 `2013`，抽取 `24` 节（`19` 核心节）、`85` 段落、`15` 图注与 `1` 表 `TAB-001`（`9` 行含表头 / `8` 数据行） |

### 3.2 历史本地 `dsh` 真机 `Bare vs Skill` 模拟对照（10 页双栏 PDF `Liu2013_EC_WallClimbing.pdf`，限时 260s）

> 注：下表记录开发期本地 `dsh` 对照模拟结果（非当前加固后版本重跑，亦非平台官方评测白板）。

| 运行模式 | 完成状态与耗时 | 步数 / Token 消耗 | 核心产出与质量对比 |
|---|---:|---:|---|
| **`Bare` 基线**（无 Skill） | **260.08s 超时**（`exit=124`） | 21 步 / 417,365 | **`0` 个输出文件**，无 `result.json`、无卡片、无章节笔记与知识点库 |
| **`Skill`（开发期调优后）** | **`69.06s` 完结**（`exit=0`） | **`8` 步 / `233,131`** | 全套 7 份产物 + Harbor `result.json` 落盘；19/19 核心章节原序覆盖；7 行结论-前提-边界矩阵 + 14 条 JSONL 知识点 |
