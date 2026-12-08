# Literature Knowledge Graph & Executed Queries Report (`{{case_id}}`)

- **Topic**: {{topic}}
- **Validation Passed**: `{{validation_passed}}`
- **Distinct Canonical Papers**: `{{distinct_paper_count}}`
- **Total Nodes**: `{{node_count}}` | **Total Directed Edges**: `{{edge_count}}`
- **Cross-Paper Merged Concepts**: `{{merged_concept_count}}` | **Non-Merged Boundaries**: `{{non_merged_boundary_count}}`

## 1. Isolated Source Metadata (Strict Per-Paper Binding)

| `source_id` | Role | DOI | Title | Authors | Authentic PDF Pages? | Unified File Views |
|---|---|---|---|---|---|---|
| `paper-primary` | `primary` | `10.xxxx/...` | Primary Title | Author A et al. | `false` | `primary-material.json`, `material.json` |
| `paper-secondary` | `secondary` | `10.yyyy/...` | Secondary Title | Author B et al. | `false` | `secondary-material.json`, `secondary-publisher.xml`, `material.json` |

## 2. Cross-Paper Entity Alignment Dual Ledger

### 2.1 Merged Shared Concepts (`merged_concepts`)
- **`CONCEPT-ID` (Canonical Name)** [`entity_type`]: Merge basis + dual-paper `[source_id | paragraph_id | pdf_page=null]` short quotes.

### 2.2 Non-Merged Boundaries (`non_merged_boundaries`)
- **`BND-001` — Term `...`** (Kept Separate: `NODE-P1-...`, `NODE-P2-...` | Reason: `different_sample_or_condition`): Explicit explanation of sample/condition/metric incompatibility.

## 3. Executed Graph Queries (>= 3 Queries)
- **Q1 / Q2 / Q3**: Question, Answer Summary, Matched Subgraph (`nodes`, `edges`, `multi_hop_paths`), Verifiable Paragraph Quotes, Non-Merged Boundaries Hit, and `undetermined_relations`.

## 4. Unreported Items, In-Source Conflicts & Undetermined Relations
- Explicit listing of out-of-package image/attachment boundaries, in-source trade-offs, and undetermined cross-paper relations.
