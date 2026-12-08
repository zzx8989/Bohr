# 最小文献翻译与反例核验示例（Example Only）

> **重要声明**：本目录所有样本仅作接口与四维核验能力演示（**Example Only / 仅作示例参考，非平台正式测评案例结果**）。

- `sample_paper.md`：包含标题、摘要、方法、实验结果、图注、结论与参考文献的最小科研论文示例（含 `may`、`not`、`3.2 kV`、`$F_n$`、`Fig. 1a`、`[1, 2]` 等锚点）。
- `locked_glossary.json`：锁定 `electroadhesion -> 静电吸附 (EA)`、`dielectric elastomer actuator -> 介电弹性体驱动器 (DEA)`、`shear adhesion pressure -> 切向吸附压强` 及其禁用漂移变体。
- `bilingual_segments_pass.json`：100% 通过 `--strict-exit` 核验的规范双语对照示例。
- `bilingual_segments_trap.json`：故意植入术语漂移（`电粘附`）、首次缩写格式缺失、漏译 `3.2 kV` 与把 `may` 绝对化为 `必定证明` 的反例，演示 `verify_translation.py` 的精准拦截。
