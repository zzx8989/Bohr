# 作品提交说明（写作08｜引言与相关工作写作）

## 一、好任务：解决什么真实科研痛点

普通大模型直接撰写学术《引言》与《相关工作》时，往往出现五类结构性与工程性失真：
1. **空转套话开头**：习惯以“近年来……受到广泛关注”式套话开篇，不交代具体物理/计算约束与未解决矛盾；
2. **逐篇摘要流水账**：相关工作写成 `[1]提出了A。[2]研究了B。[3]设计了C。` 的孤立罗列，缺乏统一比较维度与横向取舍；
3. **研究空白与文献断链**：凭空宣称“尚无任何研究”，却无法由已引文献的共同局限推导出来；
4. **幻觉引用与未完成计划混入贡献**：编造不存在的引用编号/作者年份、引用元数据拼错，或把实验计划中尚未开展的 `planned_or_pending` 任务吹成本文已完成贡献；
5. **人工排表与编号摩擦导致预算超时**：在 Harbor 64 轮预算下，基础 Agent 手工同步 `[1]..[N]` 编号、手排二维对比表、手写参考文献与证据溯源表极易陷入反复修改超时，甚至无法落盘 `result.json`。

本作品重构 `intro-and-related-work-writer` Skill，围绕**立得住、分得清、说得实、对得上**打造“隔离编目 → 紧凑语义包编译 → 自动渲染/四维严格审计/Harbor 原子组装”三步闭环。

---

## 二、好作品：核心创新方法与使用方式

1. **双源隔离编目与精简摘要（`scripts/catalog_research_materials.py`）**：
   - 自动扫描 `.bib`/`.ris`/`.ris.txt`/`.xml`/`.xml.txt`（JATS）/ 含文本层 `.pdf`（自适应 `fitz`/`pypdf`，不内置 OCR，扫描件诚实标记 `scanned_pdf_without_text_layer` 缺口）/ `.json`/`.md`/`.tex`/`.csv`/`.yaml`，严格跳过 `task.md` 等平台元文件、非研究说明文件及符号链接；
   - 将材料硬隔离为 `own_work_facts`（区分可宣称的 `verified_fact` 与严禁宣称的 `planned_or_pending`）与 `literature_corpus`（`LIT-xxx`，自动抽取通用学科路线线索、条件数值与显式局限），同时输出带上下文上限保护的精简 `material_catalog_summary.md`，避免 Agent 通读冗长原始 JSON。
2. **紧凑语义包编译器与双格式自动渲染器（`scripts/apply_intro_pack.py`）**：
   - LLM 只需编写紧凑 `/app/work/intro_pack.json`（正文全部使用稳定 `[LIT-001]` 标签），由确定性脚本在 1 秒内完成：
     - **顺序引用编译**：按首次出现顺序自动重排 `[1]..[N]`（或 `(Author et al., Year)` / `\cite{cite_key}`），直接从已编目核验元数据渲染参考文献表（支持同步导出 `.tex` + `references.bib`，含完整 LaTeX 特殊字符转义）；
     - **二维技术路线对比矩阵自动生成**：一键渲染 `Route × Representative Works × Comparison Axes × Shared Limitations` 标准 Markdown 表及 `booktabs`+`tabularx` LaTeX 表；
     - **1:1 证据溯源总表（`evidence_traceability_map.md`）**：自动生成贡献↔`OWN-xxx`↔图表、空白↔`LIT-xxx`↔`OWN-xxx`、编号↔来源文件及排除计划项的独立可复核映射表；
     - **原子四维严格审计 + Harbor `result.json` 组装**，返回 `strict_pass: true` 后即刻停机。
3. **四维反幻觉与反流水账审计引擎（`scripts/verify_intro_and_related_work.py` + `scripts/build_result_json.py`）**：
   - **立得住**：拦截空洞套话开篇，核查背景技术约束与引用锚点；
   - **分得清**：拦截连续 3 句以上单篇摘要流水账、强制路线分组与横向比较衔接词、检查对比矩阵表与蓝图覆盖；
   - **说得实**：核查空白推导链 `derived_from_lit_ids`，拦截无限定绝对化空白断言；
   - **对得上**：同时兼容 `contributions`/`grounded_own_ids` 与 `contributions_map`/`own_fact_ids`，1:1 核查每条贡献的 `OWN-xxx`、`Fig./Table` 与实测数值（含 `%`/`×` 等符号单位；双重拦截 `planned_or_pending` 混入贡献、允许带引文的基线对比数但阻断未核验捏造数值），并针对 `numeric` / `author_year`（含单/双作者、分号多引文与中文作者）/ `latex_cite` 校验正文引用与文献库一致性；对 `output_contract` 未映射必填字段按 Schema 类型安全兜底并诚实降级为 `partial` 提示通过 `--overrides-json` 补全。

---

## 三、好效果：本地 DeepSeek Harness（`dsh`）真机对照与全量回归实测

> 以下数据均为本地模拟环境实测结果（非平台固定测试集白板分），用于公平对比基础 Agent、旧版 Skill 与重构版 Skill 的质量与效率增益。

### 1. 本地 `dsh` 真机 `Bare vs 旧版 Skill vs 重构版 Skill` 同样例对照（`minimal_intro_example/inputs`）

测试材料包含 6 篇三条技术路线文献（`references.bib`）与本文底稿（`own_experiment_draft.md`：含 2 条已实测事实 `OWN-001/002` 与 1 条未开展的 6 个月户外 UV 老化计划 `OWN-003`），各组超时上限分别为：Bare `260s`、旧版 Skill `240s`、重构最终版 `260s`：

| 对比维度 | Bare DeepSeek（无 Skill） | 旧版 Skill（重构前） | **`intro-and-related-work-writer`（重构最终版）** |
|---|---:|---:|---:|
| **运行状态** | `TIMEOUT`（260.08s，exit 124） | `TIMEOUT`（240.09s，exit 124） | **`COMPLETED`（109.33s，exit 0，较对照组 260s 超时截断缩短 58%）** |
| **执行步数 / 总 Token** | 27 步 / 956,711 tokens | 30 步 / 1,631,216 tokens | **`22` 步 / `762,972` tokens（较旧版 Token -53.2%）** |
| **通读 Skill `.py` 源码次数** | N/A | 5 次（通读 600+ 行源码） | **0 次** |
| **Harbor `result.json` 落盘** | **缺失（`null`）** | 有（但超时中断） | **完整落盘（`status="completed"`，保留全部 `output_contract`）** |
| **交付物丰富度（`/app/output/`）** | 仅零散 MD + 自写 `verify_outputs.py`（无蓝图、无 `.tex`/`.bib`） | 7 份（无 `.tex`/`.bib`） | **9 份完整交付**（`intro_and_related_work.md` + `.tex` + `references.bib` + `argument_blueprint.json` + `evidence_traceability_map.md` + `intro_audit.json`/`md` + `material_catalog.json` + `result.json`） |
| **四维客观审计结果** | 0 errors / **4 warnings**（全部 4 条贡献缺 `OWN` 绑定；无结构化蓝图） | 0 errors / 0 warnings（但超时） | **4/4 全绿，`0` errors / `0` warnings**（3 路线 + 4 比较轴 + 2 空白 + 2 实证贡献） |
| **文献覆盖率 / 幻觉引用** | 6/6 / 0 | 6/6 / 0 | **6/6（100%）/ 0 幻觉引用** |
| **未开展计划隔离** | 人工描述无结构化绑定 | 隔离 `OWN-003` | 确定性绑定 `OWN-001/002`，**强制隔离 `OWN-003`** 并独立披露于适用边界节 |

### 2. 全量单元、反例陷阱与真实语料回归实测

| 验证样本 | 测试内容 | 实测结果 |
|---|---|---|
| **紧凑包正例闭环**（`intro_pack_pass.json`） | 一键生成 MD + `.tex` + `.bib` + 溯源表 + 审计 + `result.json` | 四维 **4/4 全绿**（`0` errors, `0` warnings，`6/6` 覆盖），且生成的 `.tex`/`.bib` 通过 `写作13` 静态 AST 检验（`0` errors） |
| **紧凑包反例拦截**（植入 `OWN-003` 待办项、`LIT-999` 幻觉引用与套话开头） | `apply_intro_pack.py --strict` | 退出码 `2`，精准阻断 `7` 条硬错误（含 `PENDING_WORK_IN_CONTRIBUTION`、`INVALID_OR_UNREADABLE_LIT_ID`、`hollow_cliche_opening`） |
| **独立手写反例陷阱**（`draft_trap.md`） | 植入套话、`no prior work`、4 句流水账、捏造 `[99]`/`Fig. 99` 与 `OWN-003` | `verify_intro_and_related_work.py --strict` 阻断 `13` 条错误与 `3` 条警告（四维全部拦截） |
| **多格式与真实课题库**（JATS `.xml.txt` + `.ris.txt` + `../srtp_pad/`） | 跨学科 JATS/RIS 与真实中英文 PDF +底稿混合编目 | JATS/RIS 完整入库；真实 SRTP 课题库隔离抽出 `33` 条已验证事实与 `3` 条待办计划，完整可读提取 `3/4` 篇 PDF 并诚实标记 `1` 篇加密 PDF |
