# A 股尾盘选股初筛 + 历史回测

一个小而完整的 Python 项目：按几条尾盘强势股的硬性条件筛股票、打分排序，**再用历史日线回测这套规则到底有没有用**。

![CI](https://github.com/zqrt5653/a-share-screener/actions/workflows/ci.yml/badge.svg)
![License: MIT](https://img.shields.io/badge/license-MIT-green.svg)
![Python](https://img.shields.io/badge/python-3.9%2B-blue.svg)
[![在线说明](https://img.shields.io/badge/docs-GitHub%20Pages-informational)](https://zqrt5653.github.io/a-share-screener/)

**纯标准库、零依赖**，Python 3.9+ 就能跑；34 个单元测试 + GitHub Actions 双版本矩阵。

> ⚠️ 定位是学习与二次开发的起点，不是选股神器。演示数据全部虚构，真实数据要你自己从客户端导出，回测没建模涨跌停买不进和滑点，**不构成投资建议**。

## 三件事

| 想做什么 | 用什么 | 命令 |
| --- | --- | --- |
| 看某一天的筛选结果 | `src/screener.py` | `python src/screener.py data/sample_watchlist.csv` |
| 用真实导出的长表筛某一天 | `src/screener.py --panel` | `python src/screener.py --panel 导出.csv --date 2026-12-08` |
| 回测规则有没有用 | `src/backtest.py` | `python src/backtest.py 导出.csv --top 3` |

## 快速开始

```bash
# 单日筛选（虚构示例，12 只）
python src/screener.py data/sample_watchlist.csv

# 长表自动算量比、换手后筛某一天（不写 --date 就取最后一个交易日）
python src/screener.py --panel data/panel_demo.csv

# 历史回测（虚构演示数据，4 只 × 45 天）
python src/backtest.py data/panel_demo.csv --top 3

# 输出 JSON，方便接自己的流程
python src/backtest.py data/panel_demo.csv --json

# 跑测试
python -m unittest discover -s tests -v
```

## 真实数据从哪来

项目**不内置行情接口**，只读你导出的 CSV。最常见的两种导出：

- **东方财富**：行情列表右键"导出全部数据"，或个股 K 线页"导出全部数据"
- **同花顺**：K 线页右键"数据导出"，选日线 + 全部字段

长表就是"每一行 = 一只股票的一个交易日"，至少需要 6 个交易日（前 5 天算量比）。列名中英文都认，GBK/UTF-8 都行，`成交额(万元)` 这类表头会自动换算。

**完整字段说明、两种客户端的具体导出步骤、6 个常踩的坑（不复权、成交额单位、只有一天数据……）见 [docs/data-format.md](docs/data-format.md)。**

## 回测是怎么做的

1. 每个交易日取全市场快照，按规则筛出通过名单
2. 取评分最高的前 N 只（`--top`），假设**当日收盘价买入**
3. **下一个交易日收盘价卖出**，扣掉双边成本（默认 0.15%，`--cost` 可改）
4. 统计次日收益、胜率、次日涨停率，并和"同期全市场等权"对比

### 演示数据上的实际运行结果

```text
回测区间 2026-10-15 ~ 2026-12-09（40 个交易日，有信号 14 天）
规则：涨幅 2%~6%，量比 ≥1.5，成交额 ≥3.0 亿，换手 3%~15%
成交假设：信号日收盘买入，次日收盘卖出，双边成本 0.15%，每日最多买 3 只

指标                            数值
--------------------------------------
成交笔数                          16
平均次日收益                   0.56%
收益中位数                     0.53%
胜率                          62.50%
次日涨停率                     0.00%
次日盘中最高(均值)             1.83%
最好一笔                       4.87%
最差一笔                      -2.19%
累计净值                      1.0689
最大回撤                      -3.01%
同期全市场等权                1.1398
```

**注意这段结果最重要的信息：净值 1.0689 跑输了同期全市场等权的 1.1398。** 演示数据是虚构的（代码 900101 起、"演示甲"等名字对不上任何真实股票），所以这组数字只能证明"回测流程能跑通"，不能说明规则好坏。真实结论要拿你自己的数据跑。

## 回测的局限（读结果前先看这段）

- **没建模买不进**：涨停板上的票实际买不到，而规则又特意避开了涨停，这一项影响相对小
- **没建模停牌与滑点**：停牌股会被跳过，大资金冲击成本没算
- **T+1 只做一天**：买次日卖，不管盘中怎么波动，实际交易不会这么机械
- **ST 股的 5% 涨跌幅没单独处理**，涨停判定按 10%/20%/30% 三档
- **样本偏差**：演示数据只有 4 只股票，任何胜率都不可信；真实回测请导全市场、至少一年
- **前视偏差已避免**：量比只用当天及之前的成交量算，不用未来数据

## 筛选规则

| 条件 | 阈值 | 想排除的情况 |
| --- | --- | --- |
| 当日涨幅 | 2% ~ 6% | 太弱的票没动量，涨停板追不进也接不住 |
| 收盘 vs 开盘 | 收盘 > 开盘 | 冲高回落的阴线 |
| 收盘距当日最高 | ≤ 0.5% | 尾盘走弱、封不住 |
| 量比（当日量 / 前 5 日均量） | ≥ 1.5 倍 | 无量上涨 |
| 成交额 | ≥ 3 亿元 | 流动性太差，进出滑点大 |
| 换手率 | 3% ~ 15% | 太低没人气，太高是情绪过热 |

参数都在 `src/screener.py` 的 `Rule` 里；回测时也能用命令行临时改：`--min-gain`、`--max-gain`、`--min-volume-ratio`、`--min-amount`（单位：亿元）。

## 打分逻辑

通过硬性条件后按 100 分打分，只用于排序：

- **涨幅位置 40 分**：越靠近 6% 上限越高
- **封板强度 30 分**：收盘越贴近当日最高分越高
- **放量程度 30 分**：量比越大越高，3 倍封顶

## 目录结构

```text
a-share-screener/
├── src/
│   ├── screener.py           # 单日筛选：读取、校验、打分、输出
│   ├── dataset.py            # 真实长表导入：编码/表头/单位兼容，算量比
│   └── backtest.py           # 历史回测：成交假设、胜率、净值、基准对比
├── data/
│   ├── sample_watchlist.csv  # 虚构的单日快照（12 只）
│   ├── panel_demo.csv        # 虚构的长表（4 只 × 45 天）
│   ├── template.csv          # 单日快照空模板
│   └── panel_template.csv    # 长表空模板
├── tools/make_demo_panel.py  # 生成 panel_demo.csv 的脚本
├── tests/                    # 34 个单元测试
│   ├── test_screener.py
│   ├── test_dataset.py
│   ├── test_backtest.py
│   └── test_template.py
├── docs/
│   ├── data-format.md        # 怎么导出真实数据、6 个常见坑
│   ├── rules.md              # 每条规则的取舍与常见误区
│   ├── faq.md                # 常见问题
│   └── index.html            # GitHub Pages 说明页
├── .github/workflows/ci.yml  # 测试 + 冒烟运行
├── requirements.txt          # 无第三方依赖
├── CHANGELOG.md
└── LICENSE                   # MIT
```

## 可以接着做

- 把阈值搬到配置文件，一次跑多套参数做对比
- 分年度、分市值、分板块看稳定性，找出规则失效的时段
- 加一定仓位管理（等权之外：按评分加权、单日最多只数）
- 把结果导出 Excel 或飞书多维表格
- 用 AKShare 等开源接口自动拉数据（注意接口稳定性与合规）

## 免责声明

本项目为编程与量化入门示例，所有规则均为公开讨论中的经验性条件，未经统计检验，不保证有效性。股市有风险，任何买卖决策请自行判断并承担后果。
