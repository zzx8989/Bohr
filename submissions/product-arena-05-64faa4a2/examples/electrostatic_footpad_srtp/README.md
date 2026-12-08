# 最小示意示例：静电吸附爬壁机器人脚垫测试（Example Only）

> **声明**：本目录仅为用于演示 Skill 接口、脚本运行方式与预期输出结构的**最小示意示例（Example Only）**，其中数据为构造的演示样例，**不是**任何正式赛题测试案例或正式实验成绩。

## 演示场景
模拟一段“静电吸附爬壁机器人脚垫”的散落实验材料（位于 `inputs/` 子目录）：
1. `inputs/rig_config.yaml`：试验台架与电极参数配置（含 `applied_voltage: 3.0 kV` 等）。
2. `inputs/adhesion_trials.csv`：不同基材（玻璃/亚克力）与电压工况下的法向吸附力与切向剪切力测量记录（含 `repeat_trials_per_condition` 统计）。
3. `inputs/lab_notes_draft.md`：实验笔记草稿（故意包含一处与 `rig_config.yaml` 冲突的电压记录 `2.5 kV`，以及一条 `TBD` 待补充项，用于演示冲突检测与缺口追问）。
4. `sample_output_example.md`：运行脚本并按本 Skill 流程整理后的**示意输出**（标明为示例）。

## 一键运行演示命令

```bash
# 1. 抽取证据、冲突与缺口
python ../../scripts/extract_evidence.py --input-dir ./inputs --out /tmp/example_evidence.json

# 2. 对示例草稿执行对齐核验
python ../../scripts/verify_alignment.py --draft ./sample_output_example.md --evidence /tmp/example_evidence.json --out-json /tmp/example_audit.json --out-md /tmp/example_audit.md

# 3. 组装结构化 result.json
python ../../scripts/build_result_json.py --evidence /tmp/example_evidence.json --audit /tmp/example_audit.json --draft ./sample_output_example.md --out /tmp/example_result.json
```
