# 最小闭环示意输出（Example Only / 非平台正式案例结果）

> **声明**：以下 JSON 摘录与指标由 `examples/minimal_notes_example/sample_paper.md`、`sample_case.json` 与 `notes_pack_pass.json` 经 `apply_notes_pack.py --finalize-dir --strict` 本地运行得到，仅用于说明输入输出契约与目录格式，**不代表平台正式测评案例结果**。

## 1. `apply_notes_pack.py --finalize-dir --strict` 典型返回摘要（示例）

```json
{
  "status": "completed",
  "section_summaries": 4,
  "knowledge_units": 4,
  "claim_precondition_matrix_rows": 1,
  "result_status": "completed",
  "audit_status": "pass",
  "error_count": 0,
  "warning_count": 0,
  "unfulfilled_contract_fields": [],
  "metrics": {
    "core_section_coverage_rate": 1.0,
    "anchor_and_numeric_grounding_rate": 1.0,
    "grounded_checks_passed": 14,
    "grounded_checks_total": 14,
    "precondition_binding_rate": 1.0,
    "knowledge_unit_count": 4,
    "unreported_item_count": 1,
    "verification_status_breakdown": {
      "machine_verified": 6,
      "not_reported": 1
    }
  }
}
```

## 2. Harbor `result.json` 核心结构示意（示例）

```json
{
  "case_id": "example-notes-01",
  "status": "completed",
  "sources": [
    {
      "source_file": "sample_paper.md",
      "backend": "markdown_native",
      "status": "completed"
    }
  ],
  "uncertainty": {
    "unreported_items": [
      {
        "field_or_question": "Long-term cyclic fatigue beyond 10,000 attachment cycles",
        "status": "not_reported",
        "reason": "Explicitly stated as not measured in Section 4 (P-0004).",
        "checked_anchors": ["P-0004"]
      }
    ],
    "manual_confirmation_needed": [],
    "skeleton_warnings": [],
    "unfulfilled_contract_fields": []
  },
  "change_records": [
    {
      "stage": "structure_extraction",
      "source_file": "sample_paper.md",
      "backend": "markdown_native",
      "status": "completed",
      "sections_extracted": 4,
      "paragraphs_anchored": 4
    },
    {
      "stage": "notes_audit_and_render",
      "audit_status": "pass",
      "error_count": 0,
      "warning_count": 0
    }
  ]
}
```
