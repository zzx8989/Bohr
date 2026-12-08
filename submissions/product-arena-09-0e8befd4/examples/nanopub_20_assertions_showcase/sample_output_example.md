# 20 条原子断言样例示意输出说明（Example Only）

> 本文件仅用于说明 `nanopublication-builder` 的输出结构与校验行为，**不代表平台正式测评案例结果**。

1. `validate_nanopubs.py --strict` 对 `nanopubs_20_example.json` 审计结果：`audit_status: "pass"`、`20/20` 条原子断言全部通过、`error_count: 0`、`warning_count: 0`；
2. `export_nanopubs.py` 导出 `nanopubs.jsonld`（`80` 个命名子图，`json.loads` 回读有效）与 `nanopubs.trig`（`7` 条 `@prefix`、`80` 个命名图块、括号与语法自检通过）；
3. `validate_nanopubs.py` 对 `nanopubs_trap_example.json` 自动截获 `8` 条严重错误（含整段多句塞入、模糊主语 `It`、词表外谓词 `always_guarantees`、缺失成立条件、篡改数值/引文不匹配与伪造页码 `99`）。
