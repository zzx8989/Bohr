# 文献知识图谱受控本体、证据绑定与跨篇对齐规范

## 1. 受控实体类型（`entity_type`）与角色（`mention_role`）

| `entity_type` | 定义与抽取边界 | 跨篇合并规则（`node_scope`） |
|---|---|---|
| `researcher` | 论文作者团队或文中明确具名对比的研究团队（如 `Gu et al.`） | 仅在确证指代同一学者/团队时合并；须区分本文作者与被引作者 |
| `material` | 物理材料、化学组分、介电层/电极基材（如 `Kapton polyimide film`、`VHB 4905 dielectric elastomer`） | 抽象材料类别可设 `cross_paper_shared_concept`；**特定厚度/配比/物理制备样品必须保留 `paper_specific_instance`** |
| `method` | 算法、机制、结构设计、驱动或实验方法（如 `Electroadhesion (EA)`、`Interdigital electrode design`） | 通用原理/方法概念可跨篇对齐；**具体模型实例/控制器参数必须分篇建实例节点并通过 `instance_of` / `variant_of` 关联** |
| `task` | 研究任务或应用场景（如 `Vertical wall climbing`） | 相同任务定义可跨篇对齐；若任务约束不同（干燥水泥墙 vs 潮湿木墙）须通过 `requires_condition` 区分 |
| `metric` | 评价指标定义或具体实测指标（如 `Shear adhesion pressure`） | 抽象指标定义可跨篇对齐；**带具体实测数值的指标节点严禁跨篇合并** |
| `finding` | 论文得出的实验结论或定量发现 | **严禁跨篇合并**（必须为 `paper_specific_instance`，绑定各自论文条件与短引） |
| `dataset_or_sample` | 具体实验测试样品、受试队列、数据集版本或测试基材实例 | **严禁跨篇合并**（相同通用基材名如“glass substrate”在两篇中属于不同物理批次与尺寸，必须分立节点） |
| `condition` | 电压、频率、温湿度、超参数、环境或硬件运行条件 | **严禁跨篇合并**（必须绑定各自论文具体实验设置） |

### 角色区分（`mention_role`）
- `author_primary_work`：该论文作者在本文中亲自设计、制备、测试或证明的对象与结论（对应证据强度 `direct_experimental` 或 `author_interpretation`）。
- `cited_work_mention`：作者在引言/相关工作中转述他人论文的对象或数据（证据强度**必须标为 `background_citation`**，不得冒充本文直接实验证据）。
- `shared_domain_concept`：两篇论文共同研究或共享的抽象科研概念（需在 `alignment_ledger.merged_concepts` 中登记两篇各自原文短引）。

---

## 2. 受控有向关系类型（`relation_type`）

严禁建立 `co_occurs_with` / `related_to` 等无明确语义的共现连边。每条边均为**有向边**且必须填写非空的 `applicability_condition`：

- `uses`：`Method/System -> Material/Method`（系统或方法采用特定材料/子方法）
- `instance_of` / `variant_of`：`Paper-Specific Instance -> Cross-Paper Shared Concept`（将单篇具体样品/方法实例挂接到跨篇共享抽象概念，既实现跨篇连通，又防止篡改各自实验条件！）
- `evaluates_on`：`Method/Material -> Dataset_or_Sample / Task`（在特定样品/数据集/任务上评测）
- `requires_condition`：`Method/Finding/Metric -> Condition`（结论或测量成立的前提条件）
- `has_metric`：`Method/Material -> Metric`（关联评价指标）
- `reports_finding`：`Method/Material/Researcher -> Finding`（报告具体实验发现）
- `compares_with`：`Method A -> Method B`（同篇控制变量对比）
- `outperforms`：`Method A -> Method B`（**仅限同篇在明确 `applicability_condition` 下实验证明优于对方**；跨篇不同条件下的数值高低**严禁**直接连 `outperforms`，必须记入 `undetermined_relations`！）
- `supports` / `contradicts`：`Finding A -> Finding B`（明确支持或与既有假设/源内另一条件下结论冲突）

---

## 3. `kg_draft.json` 标准结构

```json
{
  "case_id": "example-case",
  "topic": "主题简述",
  "nodes": [
    {
      "id": "CONCEPT-EA",
      "canonical_name": "Electroadhesion",
      "entity_type": "method",
      "node_scope": "cross_paper_shared_concept",
      "mention_role": "shared_domain_concept",
      "aliases": ["electroadhesion", "EA", "electrostatic adhesion"],
      "description": "利用高压静电场在电极与基材间产生极化/静电吸力的附着机制",
      "attributes": {},
      "evidence": [
        {
          "source_id": "paper-primary",
          "paragraph_id": "sec1-p1",
          "pdf_page": null,
          "short_quote": "electroadhesion (EA) enables climbing on conductive and insulating wall substrates",
          "evidence_strength": "author_interpretation"
        },
        {
          "source_id": "paper-secondary",
          "paragraph_id": "p1",
          "pdf_page": null,
          "short_quote": "electrostatic adhesion (electroadhesion) pads integrated with dielectric elastomer actuators",
          "evidence_strength": "author_interpretation"
        }
      ]
    }
  ],
  "edges": [
    {
      "id": "EDGE-001",
      "source": "NODE-P1-PAD",
      "target": "CONCEPT-EA",
      "relation_type": "instance_of",
      "applicability_condition": "Paper-1 copper-Kapton flexible pad implementation",
      "evidence": [
        {
          "source_id": "paper-primary",
          "paragraph_id": "sec2-p1",
          "pdf_page": null,
          "short_quote": "flexible copper-clad Kapton electroadhesive pad",
          "evidence_strength": "direct_experimental"
        }
      ]
    }
  ],
  "alignment_ledger": {
    "merged_concepts": [
      {
        "concept_node_id": "CONCEPT-EA",
        "merged_surface_forms": ["electroadhesion", "EA", "electrostatic adhesion"],
        "merge_basis": "两篇均指代利用叉指电极边缘静电场在墙面诱导极化电荷产生法向/切向吸附力的同一物理机制。"
      }
    ],
    "non_merged_boundaries": [
      {
        "boundary_id": "BND-001",
        "candidate_term": "interdigital electroadhesive pad",
        "kept_separate_node_ids": ["NODE-P1-PAD", "NODE-P2-PAD"],
        "non_merge_reason": "different_sample_or_condition",
        "comparison_dimension": "电极基材、驱动波形与测试墙面不同",
        "boundary_explanation": "第一篇为刚柔耦合履带用铜箔-Kapton 焊盘（DC 3.5 kV，干燥水泥墙），第二篇为软体机器人硅胶封装铜电极焊盘（3.12 kV 方波交变驱动，木板/玻璃墙），物理样品与工况完全不同，严禁合并为同一实例节点。"
      }
    ]
  },
  "undetermined_relations": [
    {
      "id": "UND-001",
      "subject_node_id": "NODE-P2-PAD",
      "object_node_id": "NODE-P1-PAD",
      "candidate_relation": "outperforms",
      "reason_undetermined": "两篇测试电压、基材粗糙度与切向加载速率均不相同，且缺乏同基材同电压对照实验，无法确定哪一种焊盘绝对吸附性能更优。",
      "missing_evidence_or_control": "同基材、同电压与同湿度条件下的平行剪切力测试数据（原文及无附件包均未提供）"
    }
  ],
  "unreported_items": [],
  "in_source_conflicts": []
}
```
