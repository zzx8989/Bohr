# 示意输出（EXAMPLE ONLY — 非正式评测案例结果）

以下为运行 `examples/minimal_pdf_parsing_example/make_demo_pdf.py` 生成合成双栏 PDF 并执行完整流程后的示意输出结构：

```markdown
# Parsed PDF Document: `demo_paper.pdf`

- **Run Status**: `completed` | **Backend**: `pypdf_layout` | **Pages**: `1`
- **Detected Title**: Synthetic Double-Column Electroadhesion Study
- **Repair Stats**: de-hyphenations=`1`, PUA symbols recovered=`0`, sub/superscripts=`0`, headers/footers isolated=`2`

## Section Outline

- `SEC-001` [p.1 | paper p.101] Synthetic Double-Column Electroadhesion Study
- `SEC-002` [p.1 | paper p.101] 1. Introduction
- `SEC-003` [p.1 | paper p.101] 2. Prototype Parameters

## Extracted & Flagged Tables

### TAB-001 [p.1 | paper p.101] — `extracted_text_table`

**Caption**: Table 1. Synthetic pad parameters

| Electrode width | 1.0 mm |
| --- | --- |
| Dielectric thickness | 25 um |
| Drive voltage | 1000 V |

## Numbered Equations

- **EQ-001 (`(1)`)** [p.1 | paper p.101, `linear_text`]: `Fn = 0.5 * eps * A * U^2 / d^2 (1)`

## Reading-Order Content


### 1. Introduction

[P-0001 | p.1 | paper p.101] Electroadhesion pads generate controllable normal force on dielectric substrates. The ideal force scales with applied voltage squared.
```
