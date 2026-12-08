# 作品提交说明（写作08｜引言与相关工作写作）

## 一、好任务：解决什么真实科研痛点

普通大模型直接写学术《引言》与《相关工作》时，往往出现四类结构性失真：
1. **空转套话开头**：习惯写“近年来……受到广泛关注”，却不交代具体的物理约束或核心技术矛盾；
2. **逐篇罗列流水账**：相关工作写成 `[1]提出了A。[2]研究了B。[3]设计了C。` 的孤立摘要拼接，缺乏路线分组维度与横向对比；
3. **研究空白与文献断链**：凭空宣称“尚无研究”，却无法由已引文献的共同局限推导出来；
4. **幻觉引用与夸大贡献**：自造 `[99]` 或作者年份引用，甚至把实验计划中尚未完成的 `planned` 工作写进本文贡献。

本作品打造 `intro-and-related-work-writer` Skill，围绕“立得住、分得清、说得实、对得上”构建可核验的编目—蓝图—审计闭环。

---

## 二、好作品：核心方法与使用方式

1. **双源事实隔离编目（`scripts/catalog_research_materials.py`）**：将本文自身底稿/数据表与外部参考文献库（`.bib`/`.ris`/`.pdf`/笔记）严格拆分为 `own_work_facts`（区分 `verified_fact` 与 `planned_or_pending`）与 `literature_corpus`（`LIT-xxx`）。
2. **四维反流水账与反幻觉审计（`scripts/verify_intro_and_related_work.py`）**：
   - **立得住**：拦截空洞套话开篇，核查背景技术约束与引用锚点；
   - **分得清**：拦截连续 3 句以上单篇摘要流水账、强制路线分组比较与对比矩阵表；
   - **说得实**：核查研究空白推导链 `derived_from_lit_ids`，拦截无依据绝对化空白断言；
   - **对得上**：1:1 核查每条贡献绑定的 `OWN-xxx`、`Fig./Table` 与数值（拦截把 `planned_or_pending` 或编造图表写入贡献），并 100% 校验正文引用存在于 `literature_corpus`（零幻觉）。
3. **Harbor 契约组装（`scripts/build_result_json.py`）**：生成保留全部 `output_contract` 字段的 `result.json`。

---

## 三、好效果：最小示例、反例拦截与真实课题库实测结果

以下均为本地脚本实测输出（非平台白板分）：

| 验证样本 | 测试内容 | 实测结果 |
|---|---|---|
| **最小静电吸附示例**（`examples/minimal_intro_example/draft_pass.md`） | 6 篇三条技术路线文献 + 实测底稿（`OWN-001/002`）与未测计划（`OWN-003`） | 四维审计 **4/4 全绿**（`立得住/分得清/说得实/对得上 = true`、`0` errors, `0` warnings）；文献覆盖率 `6/6` (`100%`)，幻觉引用 `0` 处，`honest_status="completed"` |
| **反例陷阱拦截测试**（`draft_trap.md`） | 故意植入套话开头、`no prior work` 绝对空白、4 句流水账罗列、捏造 `[99]` 与 `Fig. 99` 及把 `OWN-003` 未做实验写入贡献 | 四维审计全部阻断（`4/4 = false`），精准截获 `13` 条错误与 `3` 条警告（含 `hollow_cliche_opening`、`laundry_list_enumeration`、`ungrounded_absolute_gap_assertion`、`hallucinated_numeric_citation` 与未实证贡献） |
| **真实 SRTP 课题库**（`../srtp_pad/antigravity.md` + `Guo2020`/`Liu2013`/`Gu2018` 三篇真实 PDF） | 真实混合材料编目 | 隔离抽出 `33` 条本文已验证事实（`verified_fact`）、精准标记 `3` 条未完成计划项（`planned_or_pending`），并完整可读提取 `3/3` 篇真实科研 PDF 文献信息 |

### Bare Agent（无约束直写） vs 本 Skill 定量对照（基于示例与反例集实测）

| 评估指标 | Bare 直写对照（`draft_trap.md` 注入典型失效） | `intro-and-related-work-writer`（本 Skill 正例闭环） |
|---|---|---|
| 四维质量门禁（立得住/分得清/说得实/对得上） | **0 / 4**（全部不通过，触发 **13** 条错误 + **3** 条警告） | **4 / 4 全绿**（`0` errors, `0` warnings，`honest_status="completed"`） |
| 幻觉引用与伪造图表 | 放行捏造 `[99]`、`Fig. 99` | **0 幻觉引用**（1:1 校验外部文献库 `LIT-xxx`） |
| 待做计划混入本文贡献 | 把 `OWN-003`（`planned_or_pending`）写入已完成贡献 | 自动拦截；在真实 SRTP 库精准隔离 **33** 实证 vs **3** 计划项 |
| 文献路线分组与覆盖率 | 4 句孤立流水账 + `no prior work` 空泛空白断言 | **6 / 6（100%）** 文献覆盖率 + 对比矩阵表 + 可追溯空白推导 |
