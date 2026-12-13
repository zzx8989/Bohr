# 作品提交说明（阅读14｜微型出版物 Nanopublication）

## 一、好任务：解决什么真实科研痛点

普通大模型（基础 Agent）直接从科研论文抽取 Nanopublication 时常稳定触发五类顽疾：
1. **粒度过粗**：把整段摘要塞进单一 `statement`，无法拆成可独立判定真假的原子命题；
2. **丢失成立条件**：抽取定量指标时丢掉电压、基材、湿度或对照边界，把局部实验结果泛化为无条件真理；
3. **证据过宽与转述混同**：引文复制整段而非最小充分证据子句，或把引言里转述他人论文的结论误标为本文实验直接证据；
4. **导出无法直接机读**：手写 JSON-LD / TriG / N-Quads 缺少标准四命名子图结构、缺少内容寻址标识，或格式间字段丢失/语法错误导致下游三元组库无法直接解析；
5. **长文与异常边界失控**：手写冗长嵌套 JSON 模板极易耗尽 Agent 步数与 Token 预算；或误用任务包装元数据覆盖原论文作者/DOI、在审计/导出失败时虚报 `completed`。

本作品升级打造 `nanopublication-builder` Skill，围绕“拆得细、对得上、追得回、读得懂”构建**SSOT 公共内核（`nanopub_common.py`）+ 紧凑语义打包 + Trusty 内容指纹 URI + 绑定句级数值/引文严格审计 + 规范四元组三格式等价导出 + 诚实契约状态机**，打通端到端确定性闭环。

---

## 二、好作品：核心方法与使用方式

1. **原文切分与来源隔离索引（`scripts/prepare_source_passages.py`）**：支持 PDF（`fitz` 优先、异常自动回退 `pypdf`）、JATS XML、JSON 与 Markdown/TXT，切分细粒度 `PAS-xxxx.Sx` 句子并保留真实页码/行号/JSON 路径；对 `task.md`/`case.json` 误作正文输入执行防污染拦截，且绝不用 `--case-json` 元数据覆盖原论文作者与 DOI（冲突如实记入 `document_boundaries`）。
2. **紧凑语义打包与严格编译（`scripts/apply_nanopub_pack.py`）**：Agent 只需编写精简的 `claims_pack.json`，脚本确定性继承来源元数据、真实非伪造 `locator`、精确 `sentence_ids` 与字符级偏移 `char_span`，按受控词表（23 个科学谓词 + 11 个实体类型 + 5 个证据类型）严格解析（未知谓词/证据类型直接报错，不静默降级），支持非 ASCII/中文安全防碰撞 URI 生成，计算 **Trusty-style SHA-256 内容寻址哈希 URI**，并在合并兼容命题证据后重算哈希。
3. **四维严格审计（`scripts/validate_nanopubs.py`）**：强制拦截模糊主语、多句/复合句（含中文无空格连句）、引文失配、`char_span` 越界/失配、伪造页码、以及**绑定 `evidence_quote` 内部数值、单位token与数值-单位配对忠实性校验**（防同段邻句数字或单位张冠李戴，`QUANTIFICATION_UNIT_UNGROUNDED` 与 `NUMERIC_UNIT_PAIR_MISMATCH` 均作为严格 `error` 拦截）；同时检测 `EVIDENCE_QUOTE_TOO_BROAD` 与 `CITATION_MARKER_IN_DIRECT_EVIDENCE`。
4. **规范四元组三格式等价导出与诚实契约组装（`scripts/export_nanopubs.py` + `scripts/build_result_json.py`）**：由共享 `build_canonical_quads` 生成完全对齐的 **JSON-LD 1.1**、**RDF 1.1 TriG** 与 **W3C N-Quads**，并执行 JSON-LD 规范四元组等价核验与严格 TriG/N-Quads 词法/转义/IRI 校验（预装 `rdflib` 时同步做图集合等价校验）；`build_result_json.py` 递归解析嵌套与必选/可选 `output_contract`、`--status` 仅允许向下收严防绕过失败、绝不为未映射字段伪造占位文本。

---

## 三、好效果：本地验证、对抗测试与模拟对照

以下均为本地实测与模拟验证结果（明确标明为本地模拟/脚本回归验证，非平台官方 3 个隐藏案例评分）：

### 1. 同输入本地 DeepSeek Harness 模拟对照（`dsh-nanopub-09-sim`，重构前基线快照）

> 注：以下为本轮 SSOT 架构重构前在本地 `@deepseek-ai/dsh` 模拟环境记录的快照（同一测试集上另有一组早期联合运行在 `300.09s` / 57 步超时；本轮重构后已通过下方对抗回归全套验证，未重跑付费在线 Harness）。

| 评估维度 | Bare DeepSeek（无 Skill 基线） | 加载 `nanopublication-builder`（重构前单跑记录） |
|---|---|---|
| **完成状态与耗时** | `300.08s` 超时终止（`exit=124`，`status=partial`） | `119.10s` 正常完结（`exit=0`，`status=completed`） |
| **执行步数与 Token 成本** | `43` 步 / `2,520,525` tokens | `21` 步 / `649,872` tokens |
| **断言拆解与 RDF 导出** | 自定义扁平 JSONL，无 TriG / N-Quads | `21` 条原子 Nanopublication + `84` 命名子图 JSON-LD / TriG / `497` 行 N-Quads |

### 2. 重构后样例闭环、反例拦截、对抗边界与真实论文实跑验证

| 验证样本 | 验证维度 | 实测结果（`python -B` 重构后实跑） |
|---|---|---|
| **20 条可复用原子断言样例**（`nanopubs_20_example.json`） | `prepare` + `validate --strict` + `export` + `build_result_json` | `--strict` 审计 **`20/20` 通过（0 errors, 0 warnings）**；规范四元组导出 JSON-LD（`80` 命名子图）、TriG（`80` 命名图块）与 **`882` 条合法 N-Quads**；`result.json` 状态 `completed` |
| **20 条样例 Pack 编译全闭环**（经 `apply_nanopub_pack.py`） | Pack 编译 + `char_span` 生成 + 审计 + 规范导出 | 退出码全 `0`；自动补齐 20 条 `char_span` 偏移，导出 **`945` 条合法 N-Quads**（`0 errors, 0 warnings`） |
| **反例陷阱拦截测试**（`nanopubs_trap_example.json`） | 粒度/主语/词表/引文/页码/数值与单位检查 | 自动截获 **`9` 条严重错误与 `2` 条警告**（拦截多句混杂、模糊主语 `It`、词表外谓词、丢失条件、篡改数值 `99.9`、未落地单位 `kPa` 与伪造页码 `99`） |
| **对抗边界与契约健壮性测试（T1–T6, M1–M4）** | 嵌套/可选契约 / `--status` 封顶 / 元数据冲突 / 防污染 / 数值-单位配对 / JSON-LD 规范等价 | 全部拦截通过：阻断 `--status completed` 越权升级；嵌套必选契约漏项降级 `partial`、可选未映射不强写 `null`；拒用 `case.json` 覆盖论文 DOI；拒收 `task.md`/`case.json`（exit `2`）；拦截 `20 N` vs `20 kV ... 5 N` 错配；JSON-LD/TriG/N-Quads 全量四元组等价自检通过 |
| **真实科研论文 `Liu2013_EC_WallClimbing.pdf`（10 页）** | PDF 段落切分与候选项索引 | `pypdf_positioned` 后端退出码 `0`：索引出 **`203` 段、`376` 句、`45` 条高价值候选结论、`11` 条复合多命题句** |
