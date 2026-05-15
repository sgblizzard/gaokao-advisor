# 高考志愿推荐引擎技术说明

面向对象：开发商、数据服务商、教育产品团队、二次开发者。

本文说明项目结构、数据要求、算法流程、接口、年度更新和发布边界。

## 发布结构

本项目按代码仓库和参考数据包两部分组织。

```text
代码仓库
  app.py
  engine/
  static/
  docs/
  reports/
  测试脚本
  LICENSE

参考数据包
  gaokao.db
  数据来源说明
  数据缺口说明
  数据更新时间
```

代码和原创文档可采用 MIT License。`gaokao.db` 和其他独立数据资产单独说明，不纳入代码开源许可。

参考数据包：

```text
https://pan.quark.cn/s/103c570d256c
```

当前本地数据规模：

```text
data/gaokao.db 约 2GB
data/ 目录约 21GB
```

使用者取得数据库后，放入：

```text
data/gaokao.db
```

即可运行本项目。

## 运行入口

| 文件 | 作用 |
|---|---|
| `app.py` | HTTP 服务，提供页面和 API |
| `engine/data_loader.py` | 读取 SQLite，构建位次、学校统计和院校元数据 |
| `engine/probability.py` | 录取概率和冲稳保标签 |
| `engine/recommend.py` | 候选生成、过滤、排序和选槽 |
| `engine/utility.py` | 学校层次、城市、专业偏好、领域强校和路径风险评分 |
| `engine/drift.py` | 首年换制省份漂移修正 |
| `engine/profile.py` | 用户画像到查询参数的转换 |
| `engine/advisor.py` | 家庭背景和职业目标的专业建议规则 |
| `engine/monte_carlo.py` | 平行志愿录取模拟 |
| `audit_data.py` | 数据审计 |
| `e2e_simulation.py` | 合成画像端到端测试 |

默认数据库路径在 `engine/data_loader.py` 中定义：

```text
data/gaokao.db
```

本地启动：

```bash
python3 app.py
```

默认端口：

```text
http://localhost:8000
```

也可以用环境变量改端口：

```bash
PORT=9000 python3 app.py
```

核心调用链：

```text
score/category/province
  -> score_to_rank
  -> school_stats
  -> admission probability
  -> major candidates
  -> utility scoring
  -> chong/wen/bao slot selection
  -> explanation / simulation
```

## 数据表

项目使用 SQLite。核心表如下。

### `score_segments`

一分一段/一分一档数据，用于分数转省内位次。

| 字段 | 说明 |
|---|---|
| `province_id` | 省份代码 |
| `province` | 省份名称 |
| `year` | 年份 |
| `category` | 科类，如 `物理类`、`历史类`、`理科`、`文科`、`3+3综合` |
| `score_high` / `score_low` | 分数或分数段 |
| `count` | 该分数/分数段人数 |
| `cumulative` | 累计人数 |
| `total_score` | 满分 |

### `universities`

院校基础信息，用于展示和效用评分。

| 字段 | 说明 |
|---|---|
| `school_id` | 学校 ID |
| `name` | 学校名称 |
| `province_id` | 学校所在省份 |
| `city` | 城市代码 |
| `f985` / `f211` / `dual_class` | 学校层次标签 |
| `level` | 本科/专科层次 |

### `admission_scores`

学校层面历史录取数据，用于估计学校录取难度。

| 字段 | 说明 |
|---|---|
| `school_id` | 学校 ID |
| `province_id` | 招生省份 |
| `year` | 年份 |
| `type_name` / `type_code` | 科类 |
| `batch` / `batch_name` | 批次 |
| `min_score` | 最低分 |
| `min_rank` | 最低位次 |

模型主要使用 `min_rank`。缺少 `min_rank` 的记录不会进入学校统计。

### `major_scores`

专业层面历史录取数据，用于生成“学校 + 专业”候选项。

| 字段 | 说明 |
|---|---|
| `school_id` | 学校 ID |
| `province_id` | 招生省份 |
| `year` | 年份 |
| `type_code` | 科类代码 |
| `sp_name` | 专业名称 |
| `level1_name` | 本科/专科层次 |
| `level3_name` | 专业类别 |
| `sp_xuanke` | 选科要求 |
| `local_batch` | 专业录取批次或本地批次说明 |
| `zslx_name` | 招生类型说明 |
| `min_score` / `min_rank` | 专业最低分/位次 |

### `enrollment_plans`

当年招生计划，用于过滤计划数为 0 的学校/专业。

处理规则：

```text
明确 2025 计划数为 0 -> 排除
没有计划记录 -> 保留，视为未知
```

## 年度数据更新

每年一分一档/一分一段公布后，先更新 `score_segments`。

更新流程：

```text
导入当年 score_segments
校验累计人数单调性
校验省份、年份、科类覆盖
重建 rank 映射
运行 audit_data.py
运行 e2e_simulation.py
更新 README / 数据说明中的数据日期
```

改制省份单独处理。

当前代码对 2025 首年换制省份使用 `engine/drift.py` 中的 `SWITCHING_2025`：

```text
山西、内蒙古、河南、四川、云南、陕西、青海、宁夏
```

每年发布前需要核对是否有新增首年改制省份。新增时需要同时处理：

```text
旧科类 -> 新科类映射
pool size 缩放
漂移修正或降置信度
sigma 放大
API / 前端换制提示
数据说明记录
```

## 分数转位次

实现位置：`DataLoader.score_to_rank()`。

定义：

```text
rank(score) = 一分一段表中分数 >= score 的累计人数
```

处理细节：

| 数据情况 | 处理 |
|---|---|
| 精确分数行 | 返回对应 `cumulative` |
| 分数段 | 判断输入分数是否落入 `[score_low, score_high]` |
| 高于有效最高分 | 返回 1 |
| 低于最低分 | 返回考生池总人数 |
| 最高分附近零人数占位 | 向下寻找有效累计人数 |
| 局部非单调 | 使用单调保护 |

单调保护：

```text
rank(score) = max(当前分数累计人数, 所有更高分的最大累计人数)
```

## 学校统计

每个学校在某省某科类汇总为 `SchoolStats`。

```text
mu_rank          预期录取位次
sigma_rank       年度波动
mu_percentile    预期录取百分位
years_data       有效历史年份数
pool_total       当前科类考生池
is_year1_switch  首年换制标记
```

`mu_rank` 使用历史最低录取位次加权计算：

```python
YEAR_WEIGHTS = {
    2025: 5,
    2024: 4,
    2023: 3,
    2022: 2,
    2021: 1,
    2020: 1,
    2019: 1,
}
```

`sigma_rank` 表示年度波动。历史年份不足时，使用同层次学校的典型波动做收缩估计。

## 录取概率

实现位置：`engine/probability.py`。

公式：

```text
P(admit) = 1 - Φ((student_rank - μ) / σ)
```

| 符号 | 说明 |
|---|---|
| `student_rank` | 考生省内位次 |
| `μ` | 学校预期录取位次 |
| `σ` | 学校年度波动 |
| `Φ` | 标准正态分布 CDF |

标签：

| 标签 | 概率区间 |
|---|---:|
| 冲 | `0.10 <= P < 0.45` |
| 稳 | `0.45 <= P < 0.75` |
| 保 | `0.75 <= P <= 1.00` |
| 排除 | `P < 0.10` |

阈值是产品参数。二次开发者可自行调整。

## 首年换制修正

实现位置：`engine/drift.py`。

如果数据库里已经有当年 `物理类` / `历史类` 的真实录取数据，系统优先使用真实数据。只有缺少当年新科类数据时，才启用旧文理科到新科类的漂移估计。

处理路径：

```text
2024 理科/文科历史位次
  -> 按 2024/2025 考生池比例缩放
  -> 应用首年换制漂移函数
  -> 得到 2025 物理类/历史类预期位次
```

漂移函数：

```text
drift(p) = 0.6998p - 2.1828p² + 1.6168p³
```

首年换制放大波动：

```python
YEAR1_SIGMA_FACTOR = 2.0
```

## 候选生成

候选粒度：

```text
school_id + sp_name
```

进入候选池的条件：

```text
学校有历史录取统计
该省该科类有专业录取数据
层次符合本科/专科要求
学校层次满足最低门槛
选科要求满足
属于普通录取行
招生计划未明确为 0
录取概率 >= 10%
```

专业关键词：

```text
用户手动输入 -> 严格匹配
家庭画像注入 -> 建议性匹配
```

普通录取行过滤在候选池阶段完成。当前排除：

```text
专项、预科、单列、援疆、民族、定向、A1段、特殊类型、优师、
建档立卡、革命老区、边防、地矿、苏区、中外合作、合作办学
```

实现位置：

```text
engine/recommend.py
  is_regular_major_score_row()
  _regular_major_sql_filter()
```

过滤字段：

```text
local_batch
zslx_name
sp_name
```

`local_batch` 和 `zslx_name` 用完整关键词表。`sp_name` 使用更窄的专业名关键词，避免把普通专业名误伤，例如 `民族学` 仍作为普通专业保留。

## 效用评分

实现位置：`engine/utility.py`。

公式：

```text
U = w_tier * 学校层次
  + w_city * 城市偏好
  + w_major * 专业偏好
```

默认权重：

```text
学校层次 0.45
城市偏好 0.30
专业偏好 0.25
```

学校层次基础分：

| 层次 | 分值 |
|---|---:|
| 985 | 1.00 |
| 211 | 0.75 |
| 双一流 | 0.55 |
| 本科 | 0.30 |
| 专科 | 0.10 |

专业强校加成由 `SPECIALTY_SCHOOLS` 控制。仅在用户专业关键词命中时触发。

当前强校表覆盖：

```text
政法、财经、外语、医学、师范、邮电/电子、交通、电力、建筑、农林
```

`EXTRA_DOMAIN_LEADER_SCHOOLS` 用于 985/211/双一流院校中的领域强校。它不改变学校层次标签，只影响专业匹配质量。

## 路径依赖专业处理

实现位置：`engine/utility.py`。

系统不采用专业黑名单。部分宽口径、强路径依赖专业会进入风险识别表：

```text
工商管理、市场营销、人力资源管理、旅游管理、酒店管理、
会展经济、公共管理、公共事业管理、行政管理
```

处理规则：

```text
不删除候选
无明确专业偏好时降权
用户明确选择时保留，但仍显示提示
家庭画像风险较高时额外降权
```

家庭画像触发额外降权的因素：

```text
贫困/工薪家庭
第一代大学生
本科毕业直接工作
就业稳定优先或目标未确定
```

如果父母职业背景包含 `business` 或 `government`，降权会适当回收，因为这类背景可能提高管理/公共事务路径的信息和资源匹配度。

前端提示文案：

```text
路径依赖强：建议提前确认读研、考公、实习或家庭资源路径
```

## 冲稳保选槽

实现位置：`RecommendationEngine._select_slots()`。

默认比例：

```text
冲 20%
稳 50%
保 30%
```

家庭风险偏好可调整比例。保守画像提高保底占比，激进画像提高冲刺占比。

同一学校最多推荐两个专业：

```python
MAX_MAJORS_PER_SCHOOL = 2
```

## Monte Carlo 模拟

实现位置：`engine/monte_carlo.py`。

流程：

```text
重复 N 次：
  按志愿顺序遍历
  对每个志愿按录取概率抽样
  第一个成功项作为录取结果
  全部失败记为未录取
```

输出：

```text
未录取概率
落入各学校层次概率
落入冲/稳/保概率
平均录取槽位
中位槽位
90% 分位槽位
```

## API

### 查询位次

```http
GET /api/rank?province_id=21&category=物理类&score=600&year=2025
```

返回：

```json
{
  "rank": 13601,
  "pool": 143368,
  "max_score": 750
}
```

`/api/rank` 可通过 `year` 指定年份。

### 生成推荐

```http
POST /api/recommend
Content-Type: application/json
```

请求：

```json
{
  "province_id": 21,
  "category": "物理类",
  "score": 600,
  "min_tier": "本科",
  "preferred_cities": ["北京", "上海", "大连"],
  "major_keywords": ["计算机", "软件", "人工智能"],
  "xuanke_codes": ["70000", "70001", "70002"],
  "max_slots": 30
}
```

主要返回字段：

| 字段 | 说明 |
|---|---|
| `student_rank` | 省内位次 |
| `total` | 推荐数量 |
| `chong` / `wen` / `bao` | 冲稳保数量 |
| `coverage` | 保志愿覆盖概率 |
| `switch_note` | 换制提示 |
| `recommendations` | 推荐列表 |

`recommendations[]` 中每个推荐项还包含：

| 字段 | 说明 |
|---|---|
| `school_name` | 学校名称 |
| `city` | 城市 |
| `tier` | 学校层次 |
| `sp_name` | 专业名称 |
| `p` | 录取概率 |
| `tag` | 冲/稳/保 |
| `utility` | 排序效用值 |
| `major_match` | 是否匹配专业关键词 |
| `note` | 专业路径提示；无提示时为空字符串 |

推荐接口当前使用 `engine/profile.py` 中的 `YEAR` 作为运行年份。需要多年度服务时，先把 `year` 纳入 `StudentProfile` 和请求解析，再让推荐引擎按年份选择数据池。

## 审计和测试

脚本：

```text
audit_data.py
e2e_simulation.py
selftest.py
integrated_test.py
scenario_test.py
calibration_test.py
accuracy_test.py
```

当前结果：

```text
quality_audit: PASS，high 0，medium 3，low 4
selftest: 130/130
integrated_test: 114/114
scenario_test: 53/53
calibration_test: 7/7
accuracy_test: 122/122
```

已知数据边界：

```text
西藏 2025 一分一段表缺失
西藏 2025 专业层面录取数据缺失
湖北/新疆部分公开表有局部累计不一致，运行时已加单调保护
部分 admission_scores 缺少 min_rank，不进入学校统计
数据库中存在特殊招生、预科、中外合作等专业录取行，普通推荐候选池已过滤
江西历史类某合成基准场景没有结构性保底桶
```

## 当前技术局限

### 数据局限

```text
公开数据来源格式不统一，部分来自网页、图片 OCR 和后续整理
部分省份或年份缺少专业层面录取位次
部分记录只有最低分，没有最低位次
部分学校/专业名称存在合并、改名、括号说明和校区差异
招生计划、专业组、选科要求需要持续核对当年版本
```

数据包用于复现项目运行方式。商业产品应接入自有或已授权数据源。

### 模型局限

当前录取概率模型使用历史最低录取位次和波动估计。它不预测今年具体报考人数、招生计划临时变化、政策突发调整、院校宣传热度变化。

```text
P(admit) 是基于历史数据的风险估计
冲稳保是产品分层，不代表录取承诺
首年换制省份即使用了漂移修正，仍然需要更宽的置信区间
```

### 规则局限

当前推荐粒度是 `school_id + sp_name`。更精细的正式填报规则还需要继续开发：

```text
院校专业组
专业组内调剂
校区差异
学费差异
体检、语种、单科成绩要求
招生章程中的特殊限制
```

普通推荐已经排除中外合作、预科、专项、单列、定向等特殊录取行。后续如果要支持这些项目，应单独建入口、单独建模、单独展示规则，不能和普通批混在同一个概率池里。

### 家庭画像局限

`engine/advisor.py` 是规则模型。家庭经济、父母职业、读研意愿、风险偏好会影响专业建议和排序，参数仍需要更多真实案例校准。

路径依赖专业处理也是规则层。当前系统采用降权和提示，不做硬排除。不同服务商可以根据自己的数据、价值判断和用户群体调整关键词、降权幅度和提示文案。

## 二次开发接口

常见改造点：

```text
替换或补充数据库
调整冲稳保概率阈值
调整冲稳保比例
调整学校/城市/专业权重
接入就业、薪资、考研、行业数据
增强院校专业组规则
增加前端解释层
增加用户账号和收藏方案
```

## 后续开发方向

### 数据工程

```text
建立分省数据源注册表
记录每张表的来源 URL、抓取日期、OCR 状态和人工修订记录
做年度数据 diff，标出学校、专业、计划数、选科要求变化
增加数据版本号，让推荐结果可复现
```

### 招生规则

```text
接入院校专业组
解析招生章程
为专项计划、中外合作、预科、单列、定向等特殊项目建立独立推荐入口
按省份生成填报数量、平行志愿和调剂规则模板
```

### 专业和就业模型

```text
接入就业质量报告、考研去向、行业薪资、考公岗位、职业资格数据
校准不同专业的路径清晰度、资源依赖度、读研依赖度
扩展领域强校表
把路径依赖专业从关键词表升级为可解释的专业画像表
```

### 产品功能

```text
方案收藏和对比
一键导出家长讨论版
一键导出开发者调试版
结果解释 API
多数据库版本切换
Docker / 一键启动包
面向国内用户的 Gitee/GitCode 镜像和网盘数据包
```

### 校准和评估

```text
收集真实录取结果回填
按省份、科类、分数段评估概率校准
保留失败案例，形成回归测试
对家庭画像参数做盲测和人工复核
```

商业部署建议：

```text
使用自有或已授权数据源
保留数据更新时间和来源说明
保留审计报告
对改制省份显示风险提示
最终填报前提示核验官方规则
```
