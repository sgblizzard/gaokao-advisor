# Advisor Parameter Model

日期：2026-05-15

## 目标

把家庭画像从“解释文字”提升为排序变量。模型输出仍是建议，不做最终决策。

## 输入

```text
family_profile:
  economic_tier
  parental_background[]
  career_priority
  risk_tolerance
  family_support_years
  first_gen_college
  postgrad_willing
  overseas_plan

student_profile:
  province_id
  category
  score/rank
  xuanke_codes
  major_keywords
```

## 排序层

### Layer 1: Base Quality

基础质量分只表达一般市场吸引力。

```text
base =
  0.40 * employ
  + 0.25 * income
  + 0.20 * time_factor
  + 0.15 * path_clarity
```

`path_clarity` 初始人工值：

| 专业类 | path_clarity |
|---|---:|
| 计算机/AI/数据 | 0.90 |
| 电子/通信/集成电路 | 0.82 |
| 机械/自动化/机器人 | 0.80 |
| 土木/建筑/规划 | 0.70 |
| 经济/金融/会计 | 0.72 |
| 工商/管理/市场 | 0.58 |
| 法学 | 0.70 |
| 医学/护理/药学 | 0.78 |
| 师范/教育 | 0.82 |
| 文史哲/中文 | 0.50 |
| 外语 | 0.55 |
| 理学 | 0.55 |
| 新闻/传媒/传播 | 0.48 |
| 艺术/设计 | 0.45 |
| 农林/环境/生态 | 0.62 |

### Layer 2: Category Fit

```text
历史类/文科:
  电子/通信/集成电路 -0.24
  机械/自动化/机器人 -0.22
  理学 -0.14
  计算机/AI/数据 -0.08
  法学 +0.08
  工商/管理/市场 +0.08
  师范/教育 +0.08
  文史哲/中文 +0.08
  外语 +0.06
  新闻/传媒/传播 +0.06

物理类/理科:
  不做额外惩罚
```

### Layer 3: Economic Feasibility

```text
贫困/工薪:
  connx <= 0.15 and income >= 0.70: +0.08
  path_clarity >= 0.80: +0.05
  connx >= 0.45: -0.15
  long_train and support < 8: -0.18

中产:
  connx >= 0.55: -0.08
  long_train and support < 8: -0.10

富裕:
  不做默认惩罚
```

### Layer 4: Family Pathway Match

| 家庭背景 | 专业类 | bonus |
|---|---|---:|
| medical | 医学/护理/药学 | +0.28 |
| legal | 法学 | +0.24 |
| finance | 经济/金融/会计 | +0.22 |
| education | 师范/教育 | +0.24 |
| technical | 计算机/AI/数据、电子/通信/集成电路 | +0.14 |
| business | 经济/金融/会计、工商/管理/市场 | +0.22 |
| government | 法学、工商/管理/市场 | +0.22 |
| government | 师范/教育 | +0.12 |
| military | 师范/教育 | +0.18 |
| military | 工商/管理/市场、法学 | +0.14 |

### Layer 5: Career Priority

| 目标 | 专业类 | effect |
|---|---|---:|
| 就业稳定 | 高就业率专业 | +0.08 |
| 就业稳定 | 师范、医学、机械、农林 | +0.08 |
| 收入最大化 | 高收入专业 | +0.10 |
| 收入最大化 | 低收入专业 | -0.12 |
| 社会地位 | 医学、法学 | +0.12 |
| 个人发展 | tier premium 高的专业 | +0.06 |
| 未确定 | 路径清晰专业 | +0.04 |

### Layer 6: Study Plan

保留现有读研、读博、出国逻辑，但医学长周期的硬惩罚只有在医疗家庭背景存在时才部分抵消。

## 展示排序

`major_advice` 是算法分排序。`advisor_top_majors` 应与 `narrative_top3_indices` 保持一致，再补足其他高分专业。

原因：

```text
用户看到的 top majors 应该反映家庭路径匹配。
如果推荐引擎用 narrative_top3 注入关键词，而 API 仍展示 raw score top6，会造成解释和实际推荐脱节。
```

## 审计阈值

当前初始阈值：

```text
family cases = 12
max_top1_share <= 0.50
max_top3_share <= 0.85
history_top3_stem_heavy_max <= 1
background_expectations: 每个有背景画像 top3 至少包含一个匹配方向
```

这些阈值用于抓明显偏向，不用于证明模型正确。

## 证据等级

```text
L0: 官方制度/规则
L1: 项目真实数据统计
L2: 同领域学术研究
L3: 经验规则，有公开常识支持但未量化
L4: 初始假设，必须被审计或后续数据替换
```

当前系数整体为 L3/L4。模型结构有 L0/L2 支持，精确数值还没有回归估计。
