# Minimal Example (EXAMPLE ONLY)

> **声明**：本目录为最小合成示例（**Example Only**），仅用于演示 `research-pdf-parser` 的调用接口、输入格式与输出结构，**不构成且不冒充赛事正式评测案例结果**。为遵循提交包“仅收 UTF-8 文本文件、禁止二进制 PDF”规范，示例输入通过纯 Python 脚本按需在临时目录生成合成双栏 PDF。

## 运行步骤

在 Skill 根目录下执行（Windows / Linux 通用）：

```bash
python examples/minimal_pdf_parsing_example/make_demo_pdf.py --out /tmp/demo_paper.pdf
python scripts/probe_env.py --out /tmp/env_capabilities.json
python scripts/parse_pdf.py --pdf /tmp/demo_paper.pdf --out-json /tmp/parsed_document.json --out-md /tmp/parsed_document.md
python scripts/audit_parse.py --pdf /tmp/demo_paper.pdf --parsed /tmp/parsed_document.json --out-json /tmp/audit_report.json --out-md /tmp/audit_report.md
python scripts/build_result_json.py --parsed /tmp/parsed_document.json --parsed-md /tmp/parsed_document.md --audit /tmp/audit_report.json --out /tmp/result.json
```

参考示意输出见 [sample_output_example.md](./sample_output_example.md)。
