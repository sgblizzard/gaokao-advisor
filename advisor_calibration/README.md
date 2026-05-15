# Advisor Calibration 子项目

这个子项目用于校正 `engine/advisor.py` 的家庭画像专业建议逻辑。

当前问题：

```text
家庭画像 E2E 已经能跑通，但 advisor_top_majors 明显偏向计算机、电子、机械。
这个偏向不能只靠调几个加减分解决。
先建立理论框架、证据来源等级和语义测试，再改主算法。
```

## 目标

1. 把专业建议从“就业收益排序”改成“约束 + 家庭资源 + 职业路径 + 风险承受能力”的模型。
2. 给每个权重、加分、扣分和阈值标注依据等级。
3. 用语义测试检查推荐结果是否符合画像。
4. 用 E2E 报告观察算法偏向，而不是只看 HTTP/API 是否通过。

## 当前文件

| 文件 | 作用 |
|---|---|
| `THEORY.md` | 专业建议模型的理论框架 |
| `SOURCE_REGISTER.md` | 需要收集和核验的数据/理论来源 |
| `SEMANTIC_TESTS.md` | 应进入自动化测试的语义规则 |
| `semantic_rules.json` | 机器可读语义审计规则 |
| `semantic_audit.py` | 读取 E2E JSON 报告并生成语义审计报告 |

## 使用

```bash
/usr/bin/python3 advisor_calibration/semantic_audit.py \
  reports/e2e_simulation_20260515_123448.json
```

生成结果：

```text
advisor_calibration/reports/semantic_audit_*.json
advisor_calibration/reports/semantic_audit_*.md
```

默认命令只生成报告，不让 shell 失败。需要 CI 硬失败时使用：

```bash
/usr/bin/python3 advisor_calibration/semantic_audit.py \
  reports/e2e_simulation_20260515_123448.json \
  --fail-on-issues
```

## 当前阶段

```text
Phase 1: 建立理论和审计框架
Phase 2: 收集证据并给参数定级
Phase 3: 重构 advisor 参数
Phase 4: 加入语义测试和 E2E 审计门槛
Phase 5: 更新算法说明文档
```

