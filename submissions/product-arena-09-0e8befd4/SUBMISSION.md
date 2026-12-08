# 作品提交说明（阅读14｜微型出版物 Nanopublication）

## 一、好任务：解决什么真实科研痛点

普通大模型（基础 Agent）直接从科研论文抽取 Nanopublication 时常稳定触发五类顽疾：
1. **粒度过粗**：把整段摘要塞进单一 `statement`，无法拆成可独立判定真假的原子命题；
2. **丢失成立条件**：抽取定量指标时丢掉电压、基材、湿度或对照边界，把局部实验结果泛化为无条件真理；
3. **证据过宽与转述混同**：引文复制整段而非最小充分证据子句，或把引言里转述他人论文的结论误标为本文实验直接证据；
4. **导出无法直接机读**：手写 JSON-LD / TriG / N-Quads 缺少标准四命名子图结构、缺少内容寻址标识，或存在语法错误无法被下游三元组库解析；
5. **长文预算失控**：手写冗长嵌套 JSON 模板极易耗尽 Agent 步数与 Token 预算导致超时或半成品截断。

本作品升级打造 `nanopublication-builder` Skill，紧扣“拆得细、对得上、追得回、读得懂”，以**紧凑语义打包 + Trusty 内容指纹 URI + 最小证据与转述拦截 + JSON-LD/TriG/N-Quads 三格式往返验证**打通端到端确定性闭环。

---

## 二、好作品：核心方法与使用方式

1. **原文切分与定位索引（`scripts/prepare_source_passages.py`）**：支持 PDF（`fitz`/`pypdf`）、JATS XML、JSON 与 Markdown，切分细粒度 `PAS-xxxx.Sx` 句子并保留真实页码/行号与高价值断言候选标记。
2. **紧凑语义打包与 Trusty 指纹编译（`scripts/apply_nanopub_pack.py`）**：Agent 只需编写精简的 `claims_pack.json`（压缩 ~70% 机械样板输出），脚本自动从 `source_passages.json` 确定性继承来源元数据、真实非伪造 `locator`、精确 `sentence_ids` 与字符级偏移 `char_span`，按受控词表（17 个科学谓词 + 自然语言别名）映射标准 URI，计算 **Trusty-style SHA-256 内容寻址哈希 URI**，并自动去重同源重复断言。
3. **四维严格审计与最小证据/转述拦截（`scripts/validate_nanopubs.py`）**：强制拦截模糊主语、未拆复合句、引文失配、数值篡改与伪造页码；新增**证据最小充分性检测（`EVIDENCE_QUOTE_TOO_BROAD`）**与**转述误标直接证据检测（`CITATION_MARKER_IN_DIRECT_EVIDENCE`）**。
4. **W3C 三格式导出与往返自检（`scripts/export_nanopubs.py` + `scripts/build_result_json.py`）**：零依赖确定性导出标准 **JSON-LD 1.1**（含 `oa:TextPositionSelector` 字符偏移）、**RDF 1.1 TriG** 与 **W3C N-Quads（`.nq`）**，优先调用 `rdflib`（无 `rdflib` 时启用严格行级 EBNF 解析校验）完成往返验证，并组装保留 `case.json` 全部 `output_contract` 字段的 `result.json`。

---

## 三、好效果：本地 DeepSeek Harness 真机 Bare vs Skill 对照与样例验证

以下均为本地真实脚本与官方 DeepSeek Harness（`@deepseek-ai/dsh`）同输入对照实测结果（明确标明为本地模拟验证，非平台正式白板分）：

### 1. 同输入真机 Bare DeepSeek vs 本 Skill 量化对照（`dsh-nanopub-09-sim`）

| 评估维度 | Bare DeepSeek（无 Skill 基线） | 加载 `nanopublication-builder`（本 Skill） | 实测增益 |
|---|---|---|---|
| **完成状态与耗时** | `300.08s` **超时终止**（`exit=124`，`status=partial`） | **`119.10s` 正常完结**（`exit=0`，`status=completed`） | 耗时降低 **60.3%**，彻底消除超时 |
| **执行步数与 Token 成本** | `43` 步 / `2,520,525` tokens | **`21` 步 / `649,872` tokens** | 步数减少 **51.2%**，Token 降低 **74.2%** |
| **断言拆解与边界诚实性** | 自定义扁平 JSONL，未绑定受控谓词 URI | **`21/21` 原子 W3C Nanopublications**（含条件/局限与 `4` 条显式未报告边界），**0 errors / 0 warnings** | 全量通过四维严格审计 |
| **标准 RDF 互操作导出** | **无** JSON-LD / TriG / N-Quads 导出，无 Trusty URI | **`nanopubs.jsonld`（84 命名子图）+ `nanopubs.trig` + `nanopubs.nq`（497 条合法 N-Quads）+ 21 个 Trusty 内容哈希 URI** | 下游三元组库零清洗直接解析 |

### 2. 20 条可复用样例、反例陷阱与真实论文回归验证

| 验证样本 | 验证维度 | 实测结果 |
|---|---|---|
| **20 条可复用原子断言样例**（经 `apply_nanopub_pack.py` 新链路） | Pack 编译 + 去重/重锚定 + 四维审计 + 三格式导出 | 自动合并 `1` 条同源重复断言并自动重锚定 `1` 处段落笔误；`--strict` 审计 **`20/20` 通过（0 errors, 0 warnings）**；导出 `20` 个 Trusty URI、JSON-LD（`80` 命名子图）、TriG 与 **`472` 条合法 N-Quads**；`result.json` 状态 `completed` |
| **反例陷阱拦截测试**（`nanopubs_trap_example.json`） | 粒度/主语/词表/引文/页码/数值检查 | 自动截获 **`8` 条严重错误与 `2` 条警告**（成功拦截整段多句塞入、`It` 模糊主语、词表外谓词、丢失条件、篡改数值 `99.9` 与伪造页码 `99`） |
| **真实科研论文 `Liu2013_EC_WallClimbing.pdf`（10 页）** | PDF 段落索引 + 实测 Nanopublication 闭环 | 索引出 `203` 段、`376` 句、`45` 条高价值候选结论；实测原子断言与未报告边界 `--strict` 全部通过（`0` errors），成功导出标准 TriG / JSON-LD / N-Quads |
