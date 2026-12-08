# 参考文献与引用管理 Skill（`reference-and-citation-manager`）

面向科研写作的文献去重归并、编号连锁同步、国标/APA/IEEE 格式化与论断级引用对齐审计 Skill（适用于玻尔产品赛“写作04｜参考文献与引用管理”）。

## 目录结构

```text
.
├── SKILL.md                                     # Skill 核心指令与四步闭环流程
├── SUBMISSION.md                                # 参赛提交说明（好任务 / 好作品 / 好效果）
├── README.md                                    # 使用说明与本地自检指南
├── scripts/
│   ├── ingest_and_dedup_bib.py                  # BibTeX/RIS/EndNote/CNKI/JSON 摄取与去重防误合并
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

python -B scripts/sync_and_format_citations.py \
  --draft examples/minimal_citation_example/draft_messy.md \
  --library /tmp/cit_lib.json \
  --style gbt7714-2015 \
  --mode numeric \
  --out-draft /tmp/cit_updated.md \
  --out-refs /tmp/cit_refs.txt \
  --out-map /tmp/cit_map.json
```
