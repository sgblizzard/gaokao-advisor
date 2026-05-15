# Advisor Calibration Implementation Spec

日期：2026-05-15

## 当前机制图

```text
HTTP /api/recommend
  -> app.py parses family_profile
  -> StudentProfile
  -> profile_to_query()
      -> MajorAdvisor().advise()
      -> advisor weights / slot ratios
      -> advisor narrative_top3 keyword injection
  -> RecommendationEngine.recommend()
  -> app.py returns advisor_note + advisor_top_majors
  -> e2e_simulation.py validates family cases
  -> semantic_audit.py checks distribution/background/category bias
```

## 问题定位

1. `MajorAdvisor._score_major()` 的基础分过强。
2. `MajorAdvisor.advise()` 不接收 `category`，所以历史类和物理类在 advisor 层没有差别。
3. 家庭背景 bonus 太小，无法进入 API 展示 top3。
4. `profile_to_query()` 已经用 `narrative_top3_indices` 注入关键词，但 `app.py` 展示 `adv.major_advice[:6]`，解释层和推荐层不一致。

## 修改范围

### `engine/advisor.py`

- `advise(fp, has_major_keywords=False, category="")`
- `_score_major(idx, fp, category="")`
- 增加 `_PATH_CLARITY`
- 增加 `_BG_SCORE_BONUS`
- 增加 `_CP_SCORE_BONUS`
- 增加 `_CATEGORY_BONUS`
- 调低基础收益权重
- 保留现有 `AdvisorOutput` 字段，避免破坏调用方

### `engine/profile.py`

- 在 `profile_to_query()` 调用 advisor 时传入 `profile.category`

### `app.py`

- `advisor_top_majors` 先按 `adv.narrative_top3_indices` 排，再补足 `adv.major_advice` 中的其他高分项

### `advisor_calibration`

- 保留当前语义规则
- 生成新的 e2e 和 semantic audit 报告

## 测试矩阵

| 层级 | 命令 | 通过标准 |
|---|---|---|
| 语法 | `/usr/bin/python3 -m py_compile app.py engine/advisor.py engine/profile.py e2e_simulation.py advisor_calibration/semantic_audit.py` | 0 exit |
| 基础单测 | `/usr/bin/python3 selftest.py` | 0 exit |
| 集成测试 | `/usr/bin/python3 integrated_test.py` | 0 exit |
| 场景测试 | `/usr/bin/python3 scenario_test.py` | 0 exit |
| 校准测试 | `/usr/bin/python3 calibration_test.py` | 0 exit |
| e2e | 启动本地 server 后运行 `/usr/bin/python3 e2e_simulation.py` | 0 exit |
| 语义审计 | `/usr/bin/python3 advisor_calibration/semantic_audit.py <latest-e2e-json> --fail-on-issues` | 0 exit |

## 接受标准

1. 12 个 family e2e case 无功能失败。
2. semantic audit 无 failure。
3. 历史类 family case 的 top3 不再被电子/机械压住。
4. medical/legal/finance/education/government/military/business/technical 背景在 top3 中至少出现匹配方向。
5. `advisor_top_majors` 展示顺序与关键词注入逻辑一致。

## 不在本轮解决

1. 解析 2026 本科专业目录。
2. 接入逐校逐专业选科要求。
3. 医学/法学/师范内部细分职业资格路径。
4. 用真实结果数据回归估计参数。
