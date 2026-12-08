# Bohrium Academic Reading & Writing Skills (SEU Station · Phase 1)

This repository hosts 10 deterministic, evidence-grounded Agent Skills built for the Bohrium Campus Challenge (Southeast University Station, Phase 1: AI Literature Reading & Academic Writing). Every skill pairs structured Markdown instructions (`SKILL.md`) with pure-Python audit/validation pipelines, domain templates, reference rubrics, and reproducible minimal examples.

## Skill Index

### Literature Reading Track (5 Skills)

| Challenge ID | Task | Skill Name | Entry |
|---|---|---|---|
| `product-arena-08-3027d350` | Reading 01 · 科研 PDF 文档解析 | `research-pdf-parser` | [SKILL.md](submissions/product-arena-08-3027d350/SKILL.md) |
| `product-arena-01-5a9928c1` | Reading 03 · 文献翻译 | `scientific-paper-translator` | [SKILL.md](submissions/product-arena-01-5a9928c1/SKILL.md) |
| `product-arena-06-6d8cf72b` | Reading 10 · 文献总结与结构化笔记 | `structured-literature-notes` | [SKILL.md](submissions/product-arena-06-6d8cf72b/SKILL.md) |
| `product-arena-09-0e8befd4` | Reading 14 · 微型出版物 Nanopublication | `nanopublication-builder` | [SKILL.md](submissions/product-arena-09-0e8befd4/SKILL.md) |
| `product-arena-10-760d1a0b` | Reading 15 · 文献知识图谱构建 | `literature-knowledge-graph` | [SKILL.md](submissions/product-arena-10-760d1a0b/SKILL.md) |

### Academic Writing Track (5 Skills)

| Challenge ID | Task | Skill Name | Entry |
|---|---|---|---|
| `product-arena-02-7051d92d` | Writing 02 · 学术语言润色 | `academic-language-polisher` | [SKILL.md](submissions/product-arena-02-7051d92d/SKILL.md) |
| `product-arena-03-429cc14d` | Writing 04 · 参考文献与引用管理 | `reference-and-citation-manager` | [SKILL.md](submissions/product-arena-03-429cc14d/SKILL.md) |
| `product-arena-04-4b82ad21` | Writing 08 · 引言与相关工作写作 | `intro-and-related-work-writer` | [SKILL.md](submissions/product-arena-04-4b82ad21/SKILL.md) |
| `product-arena-05-64faa4a2` | Writing 09 · 方法与实验章节写作 | `method-and-experiments-writer` | [SKILL.md](submissions/product-arena-05-64faa4a2/SKILL.md) |
| `product-arena-07-865de7e4` | Writing 13 · LaTeX 写作与编译 | `latex-writing-and-compilation` | [SKILL.md](submissions/product-arena-07-865de7e4/SKILL.md) |

## Design Principles

1. **Zero Fabrication & Strict Provenance**: Every extracted fact, parameter, citation, nanopublication assertion, or KG edge traces back to verified source file paths, line ranges, JATS paragraph IDs, or PDF pages.
2. **Deterministic Audit Gates**: Automated scripts catch term drift, number/unit tampering, claim inflation, citation hallucination, cross-paper metadata bleed, and unverified placeholders before emission.
3. **Pure UTF-8 Text Packages**: All skill folders contain strictly clean UTF-8 text files and Python 3.9+ scripts with no binary artifacts or embedded credentials.
