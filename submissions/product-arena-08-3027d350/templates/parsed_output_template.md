# Parsed PDF Document: `<filename>.pdf`

- **Run Status**: `<completed | partial | failed>` | **Backend**: `<fitz | pypdf_layout>` | **Pages**: `<N>`
- **Detected Title**: `<title>`
- **DOI**: `<doi>`
- **Repair Stats**: de-hyphenations=`<n>`, PUA symbols recovered=`<n>`, sub/superscripts=`<n>`, headers/footers isolated=`<n>`

## Extraction Boundaries & Uncertainties

- **[SEVERITY] `<boundary_kind>`** (page `<pdf_page>`): `<honest explanation of unparsed region or offset>`

## Section Outline

- `SEC-001` [p.`<pdf_page>` | paper p.`<printed_page>`] `<Section Title>`

## Extracted & Flagged Tables

### TAB-001 [p.`<pdf_page>` | paper p.`<printed_page>`] — `<extracted_text_table | ocr_extracted_table | unparsed_non_text_table>`

**Caption**: `<Table Caption>`

| Col 1 | Col 2 |
| --- | --- |
| ... | ... |

## Numbered Equations

- **EQ-001 (`(1)`)** [p.`<pdf_page>`, `<linear_text | degraded_2d_linearized>`]: `<equation text>`

## Reading-Order Content

### `<Section Title>`

[P-0001 | p.`<pdf_page>`] `<Paragraph text with clean reading order and de-hyphenation>`

## References (`<N>` entries)

- [REF-0001 | p.`<pdf_page>`] `<Reference entry>`
