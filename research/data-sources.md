# 高考志愿填报AI助手 — 数据源调研

> 调研日期: 2026-04-09
> 状态: 第一轮完成

---

## 数据表 → 数据源映射

| 表 | 需要的数据 | 最佳来源 | 覆盖度 | 获取方式 | 难度 |
|---|---|---|---|---|---|
| admission_records | 历年录取分数/位次（省×校×专业×年） | 掌上高考API + eol.cn爬虫 | ~2800校, 3-5年, 31省 | API逆向/爬虫 | **中** |
| score_segments | 一分一段表 | 各省考试院 + eol.cn汇总 | 31省, 需逐年收集 | 爬虫+手动 | **中** |
| batch_lines | 省控线/批次线 | eol.cn/掌上高考 | 完整, 31省×多年 | API/爬虫 | **低** |
| universities | 高校基础信息(标签/评估/保研率) | 阳光高考+掌上高考 | ~2800校 | API逆向 | **低** |
| majors | 专业目录+就业数据 | 阳光高考专业库 | ~700专业 | 爬虫 | **低** |
| major_metrics | 壁垒指数/对口率/薪资 | 麦可思报告+人社部 | 需二次加工 | 手动+PDF | **高** |
| enrollment_plans | 当年招生计划 | 各校招生章程/掌上高考 | 每年5-6月更新 | API | **中** |
| filing_rules | 各省投档规则 | 手动整理 | 31省, 结构化配置 | 人工编写 | **中** |
| demographic_data | 考生人数/录取率 | 教育部+国家统计局 | 完整, 公开数据 | 手动 | **低** |

---

## GitHub开源数据集

### 可直接用的

| Repo | 内容 | 数据量 | 格式 | 活跃度 | 评估 |
|---|---|---|---|---|---|
| [gkvr_system_backend](https://github.com/electronic-pig/gkvr_system_backend) | 高考志愿推荐系统, 数据来自掌上高考 | MySQL dump(v2.0, 2024.3) | SQL | 前端2026.4更新 | **最有价值** — 已结构化的掌上高考数据, 需下载release asset验证 |
| [gaokao-crawler](https://github.com/vasthan/gaokao-crawler) | 全国大学历年录取分数爬虫 | 全国范围 | MySQL | 2024年更新 | **有用** — 爬取gkcx.eol.cn, Java实现 |
| [Gaokao-Dataset](https://github.com/chenowl/Gaokao-Dataset) | 山西省高考数据 | 2017-2020, 4年 | CSV+Excel | 停更 | 单省, 参考schema |
| [gaokao-mentor-wisdom](https://github.com/dongsheng123132/gaokao-mentor-wisdom) | 张雪峰语录结构化JSON | 105+条 | JSON | 2026.3更新 | Chloe已有更完整报告 |
| [charlieJ107/gaokao](https://github.com/charlieJ107/gaokao) | 开源高考志愿查询系统 | 广西/福建, OCR处理 | JSON | 数据质量差, 大量缺失 | 参考schema, 数据不可用 |

### 不相关的 (LLM benchmark, 非录取数据)

- GAOKAO-Bench, GAOKAO-Eval, GAOKAO-MM — 都是用高考题目测试大模型的, 不含录取数据

---

## 商业/免费API和平台

### 掌上高考 (gaokao.cn / api.zjzw.cn) — **主要数据源**

- **运营方**: 中教智网(北京) — 中国教育在线旗下
- **API入口**: `https://api.zjzw.cn/web/api/`
- **已知endpoint**:
  - `apidata/api/gkv3/school/lists` — 高校列表(支持province_id, keyword, page, size)
  - 录取分数线、专业分数线 — 多篇CSDN逆向文章有参数文档
- **覆盖**: ~2700+院校, 1400+专业, 历年分数线, 招生计划
- **反爬**: 有signsafe参数签名, 需逆向
- **评估**: **这是最完整的单一数据源**, 多个开源项目的数据都来自这里

### 阳光高考 (gaokao.chsi.com.cn) — **官方权威源**

- **运营方**: 教育部/学信网
- **功能**: 2024年上线"阳光志愿"系统, 免费
- **数据**: 招生/就业/调查/测评大数据, 冲稳保推荐
- **接口**: JSON接口, 需分析网络请求, JS动态加载
- **反爬**: 较严格, 需Selenium或分析API
- **评估**: 数据最权威, 但接口最难搞

### 中国教育在线 (eol.cn / gkcx.eol.cn) — **数据查询平台**

- **内容**: 历年分数线, 一分一段表, 各省批次线
- **网址**: https://www.eol.cn/e_html/gk/gkfsd/index.shtml (一分一段表工具)
- **评估**: 数据全, 已有开源爬虫(gaokao-crawler)针对此站

### CSDN付费数据包

- 有人售卖2008-2023全国录取分数+招生计划+一分一段表打包数据
- 格式: Excel/CSV
- 需付费, 质量未知

---

## 竞品分析 (AI志愿填报产品)

| 产品 | 类型 | 定价 | 数据覆盖 | 特色 | 备注 |
|---|---|---|---|---|---|
| **夸克** | App | 免费 | 全国, 1.2亿+用户 | 自研高考志愿大模型, 清华测评认可 | **行业第一**, 2025已发布志愿大模型 |
| **阳光志愿** | 官方Web | 免费 | 全国 | 教育部背书, 冲稳保推荐 | 官方免费竞品, UX差 |
| **百度AI志愿助手** | 搜索内嵌 | 免费 | 全国 | 接入掌上高考数据 | 流量大但功能浅 |
| **优志愿** | App | 会员制 | 全国 | "专业组纯净度"指标 | 新高考适配强 |
| **完美志愿** | App | VIP制 | 全国 | 10万+院系就业数据 | 就业导向 |
| **靠谱AI** | App | 99-6488元 | 全国 | <3分误差(985/211) | 高价定位 |
| **高考纸鸢** | 小程序 | 免费 | 3000+校, 2000+专业 | 9步推荐流程 | 微信生态 |

**市场洞察**:
- 2025年1335万考生 (历史新高)
- 29省已实施新高考
- 免费产品(夸克/阳光志愿)已占大头, 付费市场在萎缩
- **差异化方向**: 张雪峰方法论(壁垒理论/容错率) + 人口趋势修正 — 这是现有产品都没做的

---

## 官方/公开数据源

| 数据 | 来源 | 格式 | 获取难度 |
|---|---|---|---|
| 高考报名人数(全国+各省) | 教育部/各省考试院 | 新闻稿, 需手动提取 | **低** |
| 录取率 | 教育部年度统计 | PDF/新闻 | **低** |
| 出生人口(预测未来考生数) | 国家统计局 | 公开 | **低** |
| 学科评估(第四轮) | cdgdc.edu.cn | 公开查询 | **低** |
| 学科评估(第五轮) | 各校自行公布, 官方不公开 | 散落各处, 需汇总 | **高** |
| 保研率 | 各校研究生院公示 | 分散, 需逐校爬取 | **高** |
| 就业质量报告 | 各校每年发布 | PDF | **高** |
| 麦可思就业蓝皮书 | 年度付费报告 | PDF(皮书数据库) | **高**(付费) |
| 专业目录 | 教育部本科专业目录 | 公开 | **低** |

---

## 缺口分析与建议路径

### 低难度 (4月即可完成)

1. **掌上高考API爬取** — 录取分数+高校信息+专业信息+招生计划
   - 这是核心数据源, 覆盖admission_records + universities + majors + batch_lines
   - 已有多个开源逆向参考, signsafe签名需破解
   - 预计工作量: 3-5天开发爬虫 + 2-3天数据清洗

2. **eol.cn一分一段表** — score_segments
   - 已有开源爬虫(gaokao-crawler), 可直接用或改造
   - 补充掌上高考可能缺失的历年一分一段表

3. **gkvr_system SQL dump** — 快速验证
   - 下载这个repo的release, 看里面MySQL数据量/质量
   - 如果质量好, 可以直接作为baseline数据

4. **demographic_data** — 手动录入
   - 31省×5年的考生人数 + 出生人口, 数据量小, 手动即可

5. **filing_rules** — 人工编写
   - 31省的投档规则配置, 基于公开政策文件

### 中难度 (5月)

6. **阳光高考数据补充** — universities + majors深度信息
   - 学科评估、硕博点、专业详情
   - JS动态加载, 可能需要Selenium

7. **enrollment_plans动态接入** — 当年招生计划
   - 5-6月各校陆续发布, 掌上高考会汇总
   - 需要定时任务每日增量爬取

### 高难度 / 需要变通

8. **major_metrics(专业指标量化)** — 核心差异化数据
   - 麦可思报告: 付费, 但CSDN/知乎有散落摘要
   - 专业壁垒指数: 需自定义算法(执照要求+对口率+跨行流动性)
   - **建议**: 先用公开摘要+人工标注覆盖TOP 100热门专业, 后续迭代

9. **第五轮学科评估** — 官方不公开
   - 需从各校宣传材料汇总, 已有CSDN博文整理
   - 不完整, 但比没有强

10. **保研率** — 分散在各校研究生院
    - 可从阳光高考或各校官网爬取
    - 优先覆盖985+211

---

## 推荐执行顺序

```
Week 1 (4/10-4/16):
  ├─ 下载gkvr_system SQL dump, 评估数据质量 → 确定baseline
  ├─ 逆向掌上高考API signsafe签名
  └─ 手动录入demographic_data + filing_rules

Week 2-3 (4/17-4/30):
  ├─ 掌上高考全量爬取 (录取+高校+专业+批次线)
  ├─ eol.cn一分一段表爬取
  └─ 数据清洗入库 (PostgreSQL)

Week 4-5 (5/1-5/15):
  ├─ major_metrics人工标注 (TOP 100专业)
  ├─ 阳光高考补充数据
  └─ 启动enrollment_plans定时接入

Week 6 (5/16-5/31):
  ├─ 当年招生计划增量爬取
  └─ 数据质量校验 + 缺口填补
```

---

## 关键链接索引

- 掌上高考: https://www.gaokao.cn/
- 掌上高考API: https://api.zjzw.cn/web/api/
- 阳光高考: https://gaokao.chsi.com.cn/
- 阳光志愿: https://gaokao.chsi.com.cn/zyck/
- 中国教育在线: https://gaokao.eol.cn/
- eol.cn一分一段表工具: https://www.eol.cn/e_html/gk/gkfsd/index.shtml
- 高考数据库(eol): https://gkcx.eol.cn/
- 学科评估(第四轮): https://www.cdgdc.edu.cn/dslxkpgjggb/
- 学科评估(第五轮汇总): https://hub.baai.ac.cn/view/42971
- 麦可思: http://www.mycos.com.cn/
- gkvr_system_backend: https://github.com/electronic-pig/gkvr_system_backend
- gaokao-crawler: https://github.com/vasthan/gaokao-crawler
- 36kr竞品分析: https://36kr.com/p/3354871626417927
