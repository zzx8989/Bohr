# 科研文献翻译 Skill（`scientific-paper-translator`）

面向科研论文翻译的术语表锁定、全篇段落对齐、不变锚点/否定限定守恒与双语可核验渲染 Skill（适用于玻尔产品赛“阅读03｜文献翻译”）。

## 目录结构

```text
.
├── SKILL.md                                        # Skill 核心指令与四步闭环流程
├── SUBMISSION.md                                   # 参赛提交说明（好任务 / 好作品 / 好效果）
├── README.md                                       # 使用说明与本地自检指南
├── scripts/
│   ├── segment_and_extract_terms.py                # 文献切分、不变锚点冻结与术语候选抽取
│   ├── verify_translation.py                       # 段落全/术语稳/关系准/可核验四维审计
│   ├── render_bilingual.py                         # 渲染双语对照 Markdown 与纯译文稿
│   └── build_result_json.py                        # 组装 Harbor 合规的 /app/output/result.json
├── references/
│   ├── translation_verification_rubric.md          # 四维核验规则与限定强度守恒规范
│   └── harbor_contract.md                          # Harbor 运行契约说明
├── templates/
│   ├── glossary_template.json                      # 锁定术语表 JSON 模板
│   └── bilingual_report_template.md                # 双语对照稿件模板
└── examples/
    └── minimal_translation_example/                # 最小双语翻译与反例陷阱示例（Example Only）
```

## 快速自检命令（基于内置最小示例）

```bash
python -B scripts/segment_and_extract_terms.py \
  --input examples/minimal_translation_example/sample_paper.md \
  --user-glossary examples/minimal_translation_example/locked_glossary.json \
  --out-segments /tmp/tr_ex_segs.json \
  --out-glossary /tmp/tr_ex_gl.json

python -B scripts/verify_translation.py \
  --segments /tmp/tr_ex_segs.json \
  --glossary examples/minimal_translation_example/locked_glossary.json \
  --bilingual examples/minimal_translation_example/bilingual_segments_pass.json \
  --out-json /tmp/tr_ex_audit.json \
  --out-md /tmp/tr_ex_audit.md \
  --strict-exit

python -B scripts/render_bilingual.py \
  --bilingual examples/minimal_translation_example/bilingual_segments_pass.json \
  --glossary examples/minimal_translation_example/locked_glossary.json \
  --audit /tmp/tr_ex_audit.json \
  --out-bilingual-md /tmp/tr_ex_bi.md \
  --out-clean-md /tmp/tr_ex_clean.md
```
