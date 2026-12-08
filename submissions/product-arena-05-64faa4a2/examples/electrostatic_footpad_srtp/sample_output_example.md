# 方法与实验章节（最小示意输出 · Example Only）

> **声明**：以下内容为根据 `inputs/` 示例材料生成的**示意输出（Example Only）**，仅用于展示证据溯源、冲突标注与六大要素组织格式。

## 1. 方法原理与可执行步骤
1. **阶段 1（电极与绝缘层制备）**：输入叉指电极模板与聚酰亚胺（`Polyimide_PI` `[EV-0019]`）薄膜（厚度 50 um `[EV-0020]`），按线宽 2.0 mm `[EV-0017]`、极距 1.5 mm `[EV-0018]` 制备有效面积 48.0 `cm2`（48.0 `[EV-0021]`）的脚垫 `[EV-0010]`。
2. **阶段 2（基材预处理与预压吸附）**：使用无水乙醇擦拭测试基材并晾干 `[EV-0010]`，在施加电压后保持预压 5 s `[EV-0027]` 形成稳定极化吸附。
3. **阶段 3（拉脱测试与卸载）**：在立式拉力试验机上以 1.0 `mm/s`（1.0 `[EV-0028]`）速率执行法向与切向拉脱测试 `[EV-0013]`，记录峰值吸附力。

## 2. 实验设置与运行环境
- **试验台架与传感设备**：高压电源 `Trek_610E_Example` `[EV-0022]`；力传感器型号与量程 `[待作者确认: GAP-001]` `[EV-0014]`。
- **环境与重复设置**：环境温度 23.0 °C `[EV-0026]`，相对湿度 45 % `[EV-0025]`；配置约定每组工况独立重复 5 次 `[EV-0029]`（注：示例数据表当前仅记录了 8 条试验数据 `[EV-0001]`，需核对是否补齐每组 5 次）。
- **测试条件隔离**：标定零电压对照组（0.0 kV）与 3.0 kV 激励组在相同湿度（45 % `[EV-0008]`）与拉脱速率下分别测量。

## 3. 关键参数与来源映射表

| 参数名称 | 符号 | 取值 | 单位 | 作用对象/阶段 | 原始来源定位 |
|---|---|---|---|---|---|
| 电极线宽 | $w$ | 2.0 | mm | 叉指电极结构 | `inputs/rig_config.yaml:yaml:electrode.electrode_width_mm` (`EV-0017`) |
| 电极极距 | $g$ | 1.5 | mm | 叉指电极结构 | `inputs/rig_config.yaml:yaml:electrode.electrode_gap_mm` (`EV-0018`) |
| 介电层厚度 | $d$ | 50 | um | `Polyimide_PI` 绝缘层 | `inputs/rig_config.yaml:yaml:electrode.dielectric_thickness_um` (`EV-0020`) |
| 施加电压 | $V$ | `[冲突: CONFLICT-001]` (3.0 vs 2.5) | kV | 高压激励 | `inputs/rig_config.yaml` (`3.0 kV`, `EV-0023`) vs `inputs/lab_notes_draft.md` (`2.5 kV`, `EV-0011`) |
| 相对湿度 | RH | 45 | % | 测试环境 | `inputs/rig_config.yaml:yaml:environment.relative_humidity` (`EV-0025`) |
| 温度 | $T$ | 23.0 | °C | 测试环境 | `inputs/rig_config.yaml:yaml:environment.temperature` (`EV-0026`) |
| 传感器型号与量程 | -- | `[待作者确认: GAP-001]` | -- | 力测量通道 | `inputs/lab_notes_draft.md:line:6` (`TBD`, `EV-0014`) |

## 4. 试验试样与工况划分
- **测试基材**：示例记录包含 `glass` 与 `acrylic` 两类平板基材 `[EV-0004]`（表面粗糙度 $R_a$ 与批次号 `[待作者确认]`）。
- **数据集/记录规模**：`adhesion_trials.csv` 共 8 条记录 `[EV-0001]`，覆盖 `3.0 kV` 激励组与 `0.0 kV` 未通电对照组。

## 5. 对照实验与评价指标
- **对照组设置**：包含未通电对照组（`unpowered_control`，0.0 kV）与被动硅胶垫标签（`passive_silicone_pad`）`[EV-0009]`。
- **评价指标**：法向吸附力（`normal_force_N`，N）与切向剪切力（`shear_force_N`，N）。需注意 `0.0 kV` 组当前仅有 2 次记录且未独立列出 `passive_silicone_pad` 对照测量行，统计显著性对比待补充完整数据后给出。

## 6. 可复现性清单与具体限制条件
- **复现清单**：依据 `inputs/rig_config.yaml` 配置高压电源与 1.0 `mm/s` `[EV-0028]` 拉脱速率，按 `inputs/adhesion_trials.csv` 字段格式采集法向/切向力。
- **具体失效边界**：
  1. **高湿环境失效**：当环境相对湿度升高时，介电表面泄漏电流增大，导致静电吸附力下降 `[EV-0015]`（具体失效阈值 RH% 需补充高湿对照实验标定）。
  2. **表面颗粒污染失效**：当玻璃或基材表面存在明显灰尘时，气隙增大削弱静电场强，引起法向吸附力下降 `[EV-0015]`。

## 7. 待作者确认清单（冲突与缺口）
- **`CONFLICT-001`**：`inputs/rig_config.yaml`（`EV-0023`）与 `inputs/adhesion_trials.csv` 记录施加电压为 `3.0 kV`，但 `inputs/lab_notes_draft.md` 第 4 行记录为 `2.5 kV`（`EV-0011`），请确认实际测试电压。
- **`GAP-001`**：`inputs/lab_notes_draft.md` 第 6 行传感器型号与量程标注为 `TBD`（`EV-0014`），请补充传感器型号、量程与采样率。
- **`GAP-002`**：`inputs/rig_config.yaml` 约定每组重复 5 次（`EV-0029`），但当前 CSV 仅含 8 条记录（每工况 2～3 次），且缺少基材粗糙度 $R_a$ 与代码仓库/运行命令，待补充确认。
