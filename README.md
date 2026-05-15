# 高考志愿填报助手

一个本地运行的高考志愿推荐程序。

程序读取本地 SQLite 数据库，把分数换成省内位次，再结合历史录取位次、学校层次、城市偏好、专业偏好、家庭情况和风险偏好，生成“学校 + 专业”的冲稳保清单。

运行时不调用大模型，不需要把学生信息发送给 AI 服务。

## 快速开始

需要 Python 3.8 或以上版本。

```bash
python3 --version
```

下载参考数据库：

```text
https://pan.quark.cn/s/103c570d256c
```

把数据库放到：

```text
data/gaokao.db
```

启动：

```bash
python3 app.py
```

浏览器打开：

```text
http://localhost:8000
```

## 数据说明

代码仓库不包含完整数据库和原始数据目录。

参考数据包来自公开网站、公开页面、图片 OCR 和后续整理。代码和原创文档使用 MIT License；数据库和其他独立数据资产不随 MIT License 授权。

如果用于商业服务，请接入自有或已取得使用权的数据源。

## 文档

| 文件 | 说明 |
|---|---|
| [ALGORITHM.zh-CN.md](ALGORITHM.zh-CN.md) | 算法说明，从张雪峰方法论到工程化实现 |
| [docs/TECHNICAL.zh-CN.md](docs/TECHNICAL.zh-CN.md) | 给开发者和服务商看的技术说明 |
| [docs/PARENTS.zh-CN.md](docs/PARENTS.zh-CN.md) | 给家长和同学看的使用说明 |
| [docs/ZHIHU_ARTICLE.zh-CN.md](docs/ZHIHU_ARTICLE.zh-CN.md) | 项目介绍文章草稿 |

## 核心模块

| 文件 | 作用 |
|---|---|
| `app.py` | 本地 HTTP 服务和 API |
| `engine/data_loader.py` | 读取数据库、分数转位次、构建学校统计 |
| `engine/probability.py` | 录取概率和冲稳保标签 |
| `engine/recommend.py` | 候选生成、过滤、排序和选槽 |
| `engine/utility.py` | 学校、城市、专业、领域强校和路径风险评分 |
| `engine/profile.py` | 用户画像转推荐查询 |
| `engine/advisor.py` | 家庭背景和职业目标的专业建议规则 |
| `engine/monte_carlo.py` | 平行志愿录取模拟 |

## 测试

```bash
python3 selftest.py
python3 scenario_test.py
python3 integrated_test.py
python3 calibration_test.py
python3 accuracy_test.py
python3 quality_audit.py --quick --no-report
```

当前本地验证状态：

```text
selftest: 130/130
scenario_test: 53/53
integrated_test: 114/114
calibration_test: 7/7
accuracy_test: 122/122
quality_audit: PASS，high 0，medium 3，low 4
```

## License

代码和原创文档使用 MIT License。详见 [LICENSE](LICENSE)。
