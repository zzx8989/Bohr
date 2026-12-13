# 作品提交说明（写作02｜学术语言润色）

## 一、好任务：解决什么真实科研痛点

普通大模型做学术润色时最危险的不是“改得不够好”，而是“改坏了原作者的事实与认识论边界”：
1. **擅自升级断言强度（Claim Inflation）**：删掉 `may / suggest / preliminary / 在干态条件下`，把试探性发现或条件结论改成 `proves / demonstrates / 彻底消除`；
2. **顺手改错或编造硬事实**：整段重写导致 `3.2 ± 0.1 kV`、`< 55% RH`、`$F_n$`、`\cite{...}`、`Fig. \ref{...}` 丢失变形，或凭空添出原文不存在的百分比/新引用，甚至擅自猜改原稿中方向矛盾的数据；
3. **跨章节术语与缩写漂移**：同一稿件混用 `electro-adhesion` 与 `Electroadhesion`、`wall climbing` 与 `wall-climbing`，或缩写未在首次出现时规范定义、后文又重复定义；
4. **整段重写不可核对与长文轮数失控**：只给润色文本或要求模型复写整篇未修改句子的巨型账本，导致 64 轮预算紧张且缺乏词级编辑率与理由追溯。

本作品构建 `academic-language-polisher` Skill，紧扣“改得对、说得像、没改坏、讲得清”，升级为**无损切句与锚点冻结 → 极简稀疏句级补丁（`edit_pack.json`）→ 保真/防编造/最小编辑率/改后全篇术语回扫一键闭环**架构。

---

## 二、好作品：核心方法与关键升级

1. **无损块分解、保护锚点冻结与精简审校视图（`scripts/pre_scan_manuscript.py`）**：支持 Markdown、LaTeX `.tex` 与纯文本，100% 透传保留代码块、`\begin{equation}`、`\begin{tabular}` 等结构；抽取每句的 `numbers_and_units`（兼容 `\SI`/`\qty` 与 `\pm`）、`formulas`、`citations`、`cross_refs`、认识论情态三级基线及五语域风格/中式英语诊断，并输出紧凑 `pre_scan_summary.md` 供 Agent 一眼审校。
2. **稀疏句级补丁编译器与单命令原子闭环（`scripts/apply_polish_pack.py`）**：Agent 仅需为真正要改或待确认的句子编写极简 `edit_pack.json`（未提及原句 100% 字节级保持 `unchanged`），脚本自动规范枚举别名、计算词级最小编辑率 `edit_ratio` 与行内词级差异 `[-old-][+new+]`，并通过 `--finalize-dir --strict` 单命令串联编译、严格审计、全套渲染与 Harbor `result.json` 组装。
3. **保真守恒、防编造新增、最小编辑率门控与改后全篇一致性回扫（`scripts/audit_polish_fidelity.py`）**：
   - 100% 守恒校验 + 新增测量数值/引文/交叉引用防编造硬拦截（`FABRICATED_MEASURED_NUMBER`、`FABRICATED_CITATIONS`）；
   - 修复含口语 `Obviously` 同句出现时的 `CLAIM_INFLATION_L1_TO_L3` 精确判定、否定词守恒；
   - 词级最小编辑率门控（非中式英语重构且编辑率 `> 68%` 触发 `EXCESSIVE_REWRITE_RISK` 非阻断建议）；
   - **改后全篇术语与缩写一致性回扫（Post-Polish Rescan）**：对比改前/改后拼写漂移簇、缩写问题与风格告警数量，量化证明问题真正消除。
4. **无损重构与双通道交付（`scripts/render_polished_outputs.py` + `scripts/build_result_json.py`）**：原位输出可编辑 `.tex`/`.md`/`.txt` 成稿、含词级差异与编辑率的 `sentence_edit_ledger.md`、含改前/改后对比的 `terminology_sheet.md`、`author_confirmation_list.md`、`polish_audit.md` 及 Harbor `result.json`。

---

## 三、好效果：本地真机 `dsh` Bare vs Skill 对照与回归实证

以下均为本地脚本与本地 DeepSeek Harness（`dsh`）模拟对照实测结果（清晰标明为本地模拟，非平台正式白板）：

### 3.1 本地 `dsh` 真机 `Bare vs Skill` 对照（16 句 IEEE LaTeX 混合陷阱学术稿 + 术语表，限时 260s）

| 运行模式 | 完成状态与耗时 | 步数 / Token 消耗 | 核心产出与质量对比 |
|---|---|---:|---|
| **`Bare` 基线**（无 Skill） | **260.09s 超时**（`exit=124`） | 27 步 / 1,453,857 | **无 `result.json`**、无逐句修改对照、无术语核查表、无作者确认清单、无审计报告（仅残留 1 份半成品 `.tex` 且未消除重复定义 `polyimide (PI)`） |
| **`Skill`（稀疏补丁原子闭环）** | **`108.44s` 零错完结**（`completed`，`exit=0`） | **`17` 步 / `495,880`**（步数 **-37.0%**，Token **-65.9%**，`0` 次通读 `.py` 源码） | 全部 7 份产物 + Harbor `result.json` 完整落盘；**10/16 句修订、6 句零改动原样保真（平均词级编辑率 `17.2%`，0 条过度重写告警）**；**29/29（100.0%）锚点守恒**；改前→改后：风格/中式英语告警 **`14 → 0`**、拼写漂移簇 **`2 → 0`**、缩写定义异常 **`2 → 0`**；精准保留 `3.2 kV → 2.8 kV` 矛盾原值并标出待作者确认项（**0 errors / 0 warnings**） |

### 3.2 单元测试、反例陷阱与真实立项底稿回归

| 验证样本 | 测试内容 | 实测结果 |
|---|---|---|
| **LaTeX 最小稀疏润色示例**（`examples/minimal_polish_example/draft_paper.tex` + `edit_pack_pass.json`） | 经 `apply_polish_pack.py --finalize-dir --strict` 修正语法、宣传用词与 `electro-adhesion` 漂移 | `0` errors / `0` warnings；平均编辑率 `12.7%`；风格告警 `5 → 0`，漂移簇 `1 → 0`，硬事实锚点 `100.0%`（`6/6`）守恒，`contract_valid=true`，`honest_status="completed"` |
| **断言升级与防编造反例测试**（`examples/minimal_polish_example/edit_pack_trap.json`） | 故意删除 `may` 升级为 `proves`、篡改 `3.0 kV → 3.5 kV`、编造 `98.5%` 与 `\cite{fake2025}`、混用 `electro-adhesion` 并删去 `do not` | `--strict` 精准拦截全部 `6` 类阻断错误（`CLAIM_INFLATION_L1_TO_L3`、`DROPPED_OR_ALTERED_NUMBERS_AND_UNITS`、`FABRICATED_MEASURED_NUMBER`、`FABRICATED_CITATIONS`、`TERMINOLOGY_DRIFT`、`NEGATION_DROPPED`） |
| **对抗边界与契约回归套件**（`python -B scripts/self_test.py`） | 覆盖 `T01–T24`（空稿/清空句拦截、反向极性翻转与公式编造、共享主语并列谓词/定语从句迁移/等义重排/同义改写的谓词-论元配对守恒、未改句人工确认项保留、`output_contract` 自指诊断/布尔 schema/组合 schema `anyOf/oneOf` 与全数组终验、`status` 降级单向锁与唯一真值、同目录排他临时文件原子发布与中途回滚、预扫描全部输出互斥与精确 frontmatter 护栏、同句缩写先用后定义与大小写漂移、Windows CRLF+CJK+公式字节级无损往返、正反例全字段 parity 与产物路径磁盘存在性） | **`24/24` 全通过**（零工作区污染、零 `__pycache__` 残留） |
| **真实 SRTP 立项技术底稿**（`../srtp_pad/antigravity.md`，`grant_proposal` 语域） | 全文 `47` 句预扫描与 0 改动稀疏包字节级无损复现验证 | 冻结并 `94/94`（`100.0%`）守恒全部数值/公式/引用锚点，未改句子与原稿 100% 字节一致 |
