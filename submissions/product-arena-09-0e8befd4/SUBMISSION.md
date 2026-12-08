# 作品提交说明（阅读14｜微型出版物 Nanopublication）

## 一、好任务：解决什么真实科研痛点

普通大模型直接从论文抽取 Nanopublication 时常存在四类顽疾：
1. **粒度过粗**：把整段摘要塞进一个 `statement` 字段，无法拆成独立可判真假的原子命题；
2. **丢失成立条件**：抽定量数据时丢掉电压、基材、湿度或对照条件，把局部实验结果夸大为普适结论；
3. **证据断链与转述混淆**：无法把引文定位到精确页码/段落，甚至把引言里转述他人论文的话当成本文实验直接证据；
4. **导出不可直接解析**：手写 JSON-LD 或 RDF TriG 存在括号不匹配、缺失前缀或非法 URI，下游解析器无法直接读取。

本作品构建 `nanopublication-builder` Skill，紧扣“拆得细、对得上、追得回、读得懂”，实现原子拆解—受控词表—原文引文回溯—JSON-LD/TriG 导出四步闭环。

---

## 二、好作品：核心方法与使用方式

1. **原文切分与定位索引（`scripts/prepare_source_passages.py`）**：支持 PDF（`fitz`/`pypdf`）、JATS XML、JSON 与 Markdown，切分细粒度 `PAS-xxxx.Sx` 句子并保留真实页码/行号与高价值断言候选标记。
2. **受控词表与四维严格审计（`references/predicate_vocabulary.json` + `scripts/validate_nanopubs.py`）**：覆盖 17 个受控科学谓词、11 类实体与 5 类证据层级；强制校验单命题原子性、禁止模糊主语、校验 `conditions_and_scope`、核查 `evidence_quote` 原文子串与数值一致、检测同源冲突与重复。
3. **标准序列化导出与回读自检（`scripts/export_nanopubs.py`）**：零依赖确定性生成标准 **JSON-LD** 与 **W3C RDF TriG**（每条 Nanopublication 含 `#Head`、`#assertion`、`#provenance`、`#pubinfo` 四命名子图），并在输出前自动执行 `json.loads` 与 TriG 语法自检。
4. **可复用 20 条断言样例与 Harbor 契约组装（`examples/nanopub_20_assertions_showcase/` + `scripts/build_result_json.py`）**：附带 20 条覆盖直接实验证据、间接机制推论、引文转述与未报告拒答的完整样例。

---

## 三、好效果：20 条样例与真实论文 `Liu2013` 实测结果

以下均为本地脚本实测结果（非平台正式测评白板分）：

| 验证样本 | 验证维度 | 实测结果 |
|---|---|---|
| **20 条可复用原子断言样例**（`nanopubs_20_example.json`） | 四维审计 + JSON-LD/TriG 导出 | `--strict` 审计通过 `20/20`（`0` errors, `0` warnings）；导出 JSON-LD（`80` 命名子图，`jsonld_roundtrip_valid=true`）与 RDF TriG（`7` 前缀、`80` 命名图块、语法通过）；`result.json` 状态 `completed` |
| **反例陷阱拦截测试**（`nanopubs_trap_example.json`） | 粒度/主语/词表/引文/页码检查 | 自动截获 `8` 条严重错误与 `2` 条警告（成功拦截整段多句塞入、`It` 模糊主语、词表外谓词、丢失条件、篡改数值 `99.9` 与伪造页码 `99`） |
| **真实科研论文 `Liu2013_EC_WallClimbing.pdf`（10 页）** | 段落索引 + 实测 Nanopublication 闭环 | 索引出 `203` 段、`376` 句、`45` 条高价值候选结论；构造的 `3` 条实测原子断言（含 `1 mm` 电极几何、`3000 V / 20 N` 表格参数、`0.5-2.5 mm` 间接推论）与 `1` 条未报告边界（转弯动态力模型）`--strict` 全部通过（`0` errors），成功导出 `12` 个命名子图的 TriG 与 JSON-LD |
