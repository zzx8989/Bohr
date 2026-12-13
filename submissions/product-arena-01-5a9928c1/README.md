# 科研文献翻译 Skill（`scientific-paper-translator`）

面向科研论文翻译的术语表锁定、全篇段落对齐、不变锚点/否定限定守恒与双语可核验渲染 Skill（适用于玻尔产品赛“阅读03｜文献翻译”）。

## 目录结构

```text
.
├── SKILL.md                                        # Skill 核心指令与四步闭环流程
├── SUBMISSION.md                                   # 参赛提交说明（好任务 / 好作品 / 好效果）
├── README.md                                       # 使用说明与本地自检指南
├── scripts/
│   ├── contract_guard.py                           # SSOT 严格 JSON/路径/单调状态/契约校验守卫
│   ├── segment_and_extract_terms.py                # 文献切分、不变锚点冻结与术语候选抽取
│   ├── apply_translation_pack.py                   # 从精简 translation_pack 生成锁定术语与双语 JSON
│   ├── verify_translation.py                       # 段落全/术语稳/关系准/可核验四维审计
│   ├── render_bilingual.py                         # 渲染双语对照 Markdown 与纯译文稿
│   └── build_result_json.py                        # 组装并校验 Harbor 合规的 /app/output/result.json
├── references/
│   ├── translation_verification_rubric.md          # 四维核验规则与限定强度守恒规范
│   └── harbor_contract.md                          # Harbor 运行契约说明
├── templates/
│   ├── glossary_template.json                      # 锁定术语表 JSON 模板
│   └── bilingual_report_template.md                # 双语对照稿件模板
└── examples/
    └── minimal_translation_example/                # 最小双语翻译与反例陷阱示例（Example Only）
```

## 快速自检命令（基于内置最小示例，跨平台）

> 下面用 `<TMP>` 表示系统临时目录（Linux/macOS 可用 `/tmp/tr_ex`，Windows PowerShell 可用 `$env:TEMP\tr_ex`）；运行全程加 `-B` 避免在交付目录生成 `__pycache__`。

```bash
python -B scripts/segment_and_extract_terms.py \
  --input examples/minimal_translation_example/sample_paper.md \
  --user-glossary examples/minimal_translation_example/locked_glossary.json \
  --out-segments "<TMP>/segs.json" \
  --out-glossary "<TMP>/gl_cand.json"

python -B scripts/verify_translation.py \
  --segments "<TMP>/segs.json" \
  --glossary examples/minimal_translation_example/locked_glossary.json \
  --bilingual examples/minimal_translation_example/bilingual_segments_pass.json \
  --out-json "<TMP>/audit.json" \
  --out-md "<TMP>/audit.md" \
  --strict-exit

python -B scripts/render_bilingual.py \
  --bilingual examples/minimal_translation_example/bilingual_segments_pass.json \
  --glossary examples/minimal_translation_example/locked_glossary.json \
  --audit "<TMP>/audit.json" \
  --out-bilingual-md "<TMP>/bilingual_translation.md" \
  --out-clean-md "<TMP>/translated_manuscript.md"

python -B scripts/build_result_json.py \
  --segments "<TMP>/segs.json" \
  --glossary examples/minimal_translation_example/locked_glossary.json \
  --bilingual examples/minimal_translation_example/bilingual_segments_pass.json \
  --audit "<TMP>/audit.json" \
  --bilingual-md "<TMP>/bilingual_translation.md" \
  --clean-md "<TMP>/translated_manuscript.md" \
  --out "<TMP>/result.json"
```
若在 Harbor 或本地契约测试中使用 `case.json`，传入 `--case-json <path/to/case.json>`；若需要从精简 `translation_pack.json` 生成双语与锁定术语表，先运行 `python -B scripts/apply_translation_pack.py --segments "<TMP>/segs.json" --pack "<TMP>/translation_pack.json" --out-glossary "<TMP>/glossary.json" --out-bilingual "<TMP>/bilingual_segments.json"`（分批续译可附加 `--merge-existing "<TMP>/bilingual_segments.json"`）。
