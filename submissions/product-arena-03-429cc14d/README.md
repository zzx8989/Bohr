# 参考文献与引用管理 Skill（`reference-and-citation-manager`）

面向科研写作的文献去重归并、编号连锁同步、国标/APA/IEEE 格式化与论断级引用对齐审计 Skill（适用于玻尔产品赛“写作04｜参考文献与引用管理”）。

## 目录结构

```text
.
├── SKILL.md                                     # Skill 核心指令与四步闭环流程
├── SUBMISSION.md                                # 参赛提交说明（好任务 / 好作品 / 好效果）
├── README.md                                    # 使用说明与本地自检指南
├── scripts/
│   ├── citation_common.py                       # 共享 SSOT：引文扫描、词法分词、DOI 与契约校验
│   ├── ingest_and_dedup_bib.py                  # BibTeX/RIS/EndNote/CNKI/JSON 摄取与去重防误合并
│   ├── pre_scan_draft_citations.py              # 草稿预扫描、候选文献排序与论断链接骨架生成
│   ├── sync_and_format_citations.py             # 正文/图表/附录连锁重排与 GB/T 7714/APA7/IEEE 格式化
│   ├── audit_citation_alignment.py              # 引用位置、顺序连续性与论断主题对齐审计
│   └── build_result_json.py                     # 组装 Harbor 合规的 /app/output/result.json
├── references/
│   ├── citation_styles_and_dedup_rules.md       # 去重判据与格式细则
│   └── harbor_contract.md                       # Harbor 运行契约说明
├── templates/
│   ├── claim_citation_links_template.json       # 论断—文献支撑核对模板
│   └── citation_audit_template.md               # 审计报告模板
└── examples/
    └── minimal_citation_example/                # 最小混排文献库去重、重排与错配拦截示例（Example Only）
```

## 快速自检命令

```bash
python -B scripts/ingest_and_dedup_bib.py \
  --inputs examples/minimal_citation_example/bib_inputs \
  --out-json /tmp/cit_lib.json \
  --out-bib /tmp/cit_lib.bib \
  --out-report /tmp/cit_dedup.md

python -B scripts/pre_scan_draft_citations.py \
  --draft examples/minimal_citation_example/draft_messy.md \
  --library /tmp/cit_lib.json \
  --out-json /tmp/cit_prescan.json \
  --out-md /tmp/cit_prescan.md \
  --init-links /tmp/cit_links.json

python -B scripts/sync_and_format_citations.py \
  --draft examples/minimal_citation_example/draft_messy.md \
  --library /tmp/cit_lib.json \
  --style gbt7714-2015 \
  --mode numeric \
  --out-draft /tmp/cit_updated.md \
  --out-refs /tmp/cit_refs.txt \
  --out-map /tmp/cit_map.json

python -B scripts/audit_citation_alignment.py \
  --draft /tmp/cit_updated.md \
  --library /tmp/cit_lib.json \
  --mapping /tmp/cit_map.json \
  --links examples/minimal_citation_example/claim_links_pass.json \
  --out-json /tmp/cit_audit.json \
  --out-md /tmp/cit_audit.md \
  --strict

python -B scripts/build_result_json.py \
  --case-json examples/minimal_citation_example/example_case.json \
  --library /tmp/cit_lib.json \
  --mapping /tmp/cit_map.json \
  --audit /tmp/cit_audit.json \
  --draft /tmp/cit_updated.md \
  --bib /tmp/cit_lib.bib \
  --refs /tmp/cit_refs.txt \
  --dedup-report /tmp/cit_dedup.md \
  --audit-md /tmp/cit_audit.md \
  --links examples/minimal_citation_example/claim_links_pass.json \
  --out /tmp/cit_result.json

# 负向错配拦截自检（预期返回退出码 1 与 CLAIM_CITATION_MISMATCH）
python -B scripts/audit_citation_alignment.py \
  --draft /tmp/cit_updated.md \
  --library /tmp/cit_lib.json \
  --mapping /tmp/cit_map.json \
  --links examples/minimal_citation_example/claim_links_trap.json \
  --out-json /tmp/cit_trap_audit.json \
  --out-md /tmp/cit_trap_audit.md \
  --strict
```
