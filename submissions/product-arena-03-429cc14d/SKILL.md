---
name: reference-and-citation-manager
description: >-
  Multi-source bibliography deduplication, pre-edit citation placement &
  candidate matching, cascade citation renumbering, multi-style formatting
  (GB/T 7714-2015, APA 7, IEEE across numeric, author-year, and footnote modes),
  and claim-level citation alignment auditing. Ingests BibTeX, RIS, EndNote,
  CNKI, and JSON libraries, merges preprints/bilingual duplicates while guarding
  against same-author near-miss merges, synchronizes body/caption/table/appendix
  markers with bibliography parity, flags bare claims, citation dumps, phantom
  citations, and topic mismatches, and builds Harbor-compliant result.json.
---

# 参考文献与引用管理 Skill（`reference-and-citation-manager`）

本 Skill 用于将散落的多源文献库与学术草稿整理为**挂得对、编得顺、收得净、对得上**的规范化稿件与参考文献表，覆盖多格式文献摄取、可解释去重归并、防误合并保护、草稿引用预扫描与候选匹配、正文—图表—文末连锁重编号、`GB/T 7714—2015` / `APA 7` / `IEEE`（含顺序编码、著者—出版年、脚注三制式）转换，以及论断级引用一致性核验。

## 1. 适用范围与触发条件

当遇到以下任意任务时启用本 Skill：
- 在 Harbor 评测环境中运行 `写作04｜参考文献与引用管理`（读取 `/input/case.json`、`task.md` 及稿件与文献库，输出至 `/app/output/`）；
- 需要合并去重混合来自 BibTeX（`.bib`）、RIS（`.ris`）、EndNote（`.enw`/`.ciw`）、CNKI 导出或 JSON 的文献库，区分“预印本与正式版/中英双语重复”与“同名作者同年不同论文”；
- 需要插入/删除/调序后重排正文、图片题注、表格注与附录编号，或转换参考文献为 `GB/T 7714—2015`、`APA 7`、`IEEE` 标准；
- 需要核查无文献支撑的裸断言、段末堆砌引用、悬空未解析引用及张冠李戴的论断—文献错配。

## 2. 依赖与极速预算铁律（Harbor 64 请求 / 900 秒限制）

- **Python 环境**：Python 3.9+（**全部脚本仅使用 Python 标准库**，零第三方 `pip` 依赖）。
- **路径与执行纪律**：
  - 设 `<SKILL_DIR>` 为当前读取到本 `SKILL.md` 所在的真实目录（可能位于 `/skills/weekly-skill`、`/app/submission` 或 `.dsh/skills/reference-and-citation-manager`）。
  - **Task-First 优先**：始终优先满足 `/input/case.json` 与 `/input/task.md`（或工作目录 `task.md`）指定的引用制式（`numeric`/`author-year`/`footnote`）、规范（`gbt7714-2015`/`apa7`/`ieee`）、特定输出文件名与 `output_contract` 字段。
  - **严禁探索 Skill 目录与冗余查源码**：禁止列举 `<SKILL_DIR>`、禁止读取 `references/`、`templates/`、`examples/`、`.py` 源码或运行 `--help`——全部命令参数与 JSON 格式已 100% 内联在下方，读完输入后直接执行步骤 1！
  - **通过即停机（STOP IMMEDIATELY）**：步骤 4 的 `build_result_json.py` 已内置 `work/` 证据自动归集到 `/app/output/`、`SHA-256` 一致性核验与 `output_contract` 两阶段校验。仅当步骤 1–4 全部退出码为 `0`、`contract_valid: true` 且 `honest_status` 为 `"completed"`（或因原稿缺漏文献且已如实记录边界的 `"partial"`）时，**严禁自行编写 `enrich_result.py`、`edit_record.md` 或任何二次检查脚本**，立即输出简明结果总结结束任务！若因超时风险需要早期断点保护，可在步骤 1 后追加 `--early-partial` 先落盘一版诚实 `partial` 的 `result.json`。

## 3. 标准执行流程（4-Step Fast Closed-Loop Workflow）

### 步骤 1：文献库去重归并 + 草稿引用预扫描与候选骨架生成（收得净 + 诊全病）
读取 `/input/case.json`、`/input/task.md`（或 `task.md`）及 `/input/` 文件列表后，一次连续运行两个脚本（内含非文献 JSON/草稿 `.txt` 防误扫守卫）：
```bash
python -B "<SKILL_DIR>/scripts/ingest_and_dedup_bib.py" \
  --inputs /input \
  --out-json /app/work/clean_library.json \
  --out-bib /app/output/clean_library.bib \
  --out-report /app/output/dedup_report.md

python -B "<SKILL_DIR>/scripts/pre_scan_draft_citations.py" \
  --draft /input/<manuscript> \
  --library /app/work/clean_library.json \
  --out-json /app/work/prescan_report.json \
  --out-md /app/work/prescan_report.md \
  --init-links /app/work/claim_citation_links.json
```
查看 `/app/output/dedup_report.md` 与 `/app/work/prescan_report.md`：立刻掌握去重合并簇、`near_miss_non_merged` 防误合并保护、漏引裸断言及其 Top-3 候选文献、段末堆砌引用、悬空未解析引用及疑似错配句。

### 步骤 2：编辑修正草稿引用位置并执行连锁重排与格式化（挂得对 + 编得顺）
根据 `prescan_report.md` 与题面要求编辑 `/app/work/edited_draft.md`（或 `.tex`）：补齐漏引裸断言的精准句内引用（可直接写 `[REF-001]` 或 `[@citekey]`）、拆散段末堆砌引用、修正错配引用（若存在无法核实的悬空条目保留并记录，绝不编造文献）。随后运行连锁重排与格式化（按题面选择 `--style gbt7714-2015|apa7|ieee`、`--mode numeric|author-year|footnote`、`--marker-style auto|bracket|superscript|latex`）：
```bash
python -B "<SKILL_DIR>/scripts/sync_and_format_citations.py" \
  --draft /app/work/edited_draft.md \
  --library /app/work/clean_library.json \
  --style gbt7714-2015 \
  --mode numeric \
  --out-draft /app/output/updated_manuscript.md \
  --out-refs /app/output/formatted_references.txt \
  --out-map /app/work/renumber_mapping.json
```

### 步骤 3：复核论断—文献链接并执行严格一致性审计（对得上）
`pre_scan_draft_citations.py` 会将全部骨架项标记 `"review_status": "pending_review"`。逐条核修 `/app/work/claim_citation_links.json`（格式：`{"links":[{"claim_id":"CLAIM-01","claim_text":"...","ref_id":"REF-001","support_verdict":"supported|insufficient|mismatch","bilingual_bridge":true,"rationale":"..."}]}`；确保覆盖定稿引用的全部 `ref_id`、每条具备非空 `claim_text` 与 `rationale`，中英跨语引用加 `"bilingual_bridge": true`，核查后将 `"review_status"` 改为 `"reviewed"` 或移除），随后运行严格审计：
```bash
python -B "<SKILL_DIR>/scripts/audit_citation_alignment.py" \
  --draft /app/output/updated_manuscript.md \
  --library /app/work/clean_library.json \
  --mapping /app/work/renumber_mapping.json \
  --links /app/work/claim_citation_links.json \
  --out-json /app/work/citation_audit.json \
  --out-md /app/output/citation_audit.md \
  --strict
```
若返回非零退出码（存在悬空引用、编号断号、文末条目数失配、未覆盖引用、未复核 `pending_review` 骨架或 `CLAIM_CITATION_MISMATCH`），按 `citation_audit.md` 修正后重跑步骤 2–3（**最多自动修复 2 轮**；若因原稿确实缺失文献或仅有题名/摘要无法核实全文，诚实标 `"insufficient"`、去掉 `--strict` 并在步骤 4 标 `partial`）。

### 步骤 4：组装 Harbor `result.json`（自动归集证据与校验契约）
若 `case.json` 的 `output_contract` 含题面特有扩展字段，可先写 `/app/work/overrides.json` 并传 `--overrides-json /app/work/overrides.json`：
```bash
python -B "<SKILL_DIR>/scripts/build_result_json.py" \
  --case-json /input/case.json \
  --library /app/work/clean_library.json \
  --mapping /app/work/renumber_mapping.json \
  --audit /app/work/citation_audit.json \
  --draft /app/output/updated_manuscript.md \
  --bib /app/output/clean_library.bib \
  --refs /app/output/formatted_references.txt \
  --dedup-report /app/output/dedup_report.md \
  --audit-md /app/output/citation_audit.md \
  --links /app/work/claim_citation_links.json \
  --prescan-json /app/work/prescan_report.json \
  --prescan-md /app/work/prescan_report.md \
  --out /app/output/result.json
```
确认上述 4 步退出码均为 `0`、`contract_valid: true` 且 `honest_status` 为 `"completed"`（或有明确缺口说明的 `"partial"`）后**立即停机汇报**。

## 4. 异常处理与边界策略

| 异常情形 | 处理方式 |
|---|---|
| **悬空引用（正文引了但库中无记录）** | `sync_and_format_citations.py` 保留原始未解析标记并写入 `unresolved_tokens`，`audit_citation_alignment.py` 报出精确行号，绝不瞎编一条文献补数。 |
| **同作者同年不同文章** | `ingest_and_dedup_bib.py` 触发 `near_miss_non_merged` 阻止误合并；`author-year` 模式自动分配 `2020a`、`2020b` 消歧。 |
| **可疑 DOI 或元数据缺失** | 在 `metadata_issues` 与 `SUSPICIOUS_OR_PLACEHOLDER_DOI` 中显式标记，绝不凭空补造页码或 DOI。 |

## 5. 最小调用示例（Example Only）

详见 `<SKILL_DIR>/examples/minimal_citation_example/README.md`。
