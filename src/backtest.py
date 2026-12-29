#!/usr/bin/env python3
"""历史回测：这套尾盘规则到底靠不靠谱。

思路（最简单的版本，不藏假设）：
1. 用一整个交易日的全市场快照，按 screener.py 的规则筛出通过名单；
2. 取评分最高的前 N 只，假设当日收盘价买入；
3. 下一个交易日收盘价卖出，扣掉双边成本；
4. 统计次日收益、胜率、次日涨停率，并和"同期全市场等权"比一比。

刻意没做的：滑点建模、涨跌停买不进、停牌、ST 5% 涨跌幅、手续费分项。
这些都会让结果更难看，所以这里的数字只能当"上限"看。

用法：
    python src/backtest.py data/panel_demo.csv
    python src/backtest.py data/panel_demo.csv --top 3 --json
    python src/backtest.py 导出.csv --min-amount 5 --cost 0.002
"""

from __future__ import annotations

import argparse
import json
import statistics
import sys
import unicodedata
from collections import defaultdict
from dataclasses import asdict, dataclass, field, replace
from datetime import date

from dataset import Snapshot, build_series, load_bars, trading_days
from screener import Candle, Rule, screen


def limit_ratio(code: str) -> float:
    """按板块推断涨停幅度（不含 ST 的 5%）。"""
    code = str(code).zfill(6)
    if code.startswith(("688", "689", "300", "301")):
        return 0.20
    if code.startswith(("4", "8", "920")):
        return 0.30
    return 0.10


@dataclass
class Trade:
    day: date
    code: str
    name: str
    score: float
    buy: float
    sell: float
    ret: float            # 次日收盘卖出，已扣双边成本
    max_gain: float       # 次日盘中最高相对买入价
    limit_up: bool        # 次日是否涨停收盘


@dataclass
class DayResult:
    day: date
    picked: int
    avg_ret: float
    market_ret: float


@dataclass
class Backtest:
    rule: Rule
    top_n: int
    cost: float
    start: date
    end: date
    days: int
    signal_days: int
    trades: list[Trade] = field(default_factory=list)
    daily: list[DayResult] = field(default_factory=list)

    @property
    def equity(self) -> list[float]:
        """每天等权买入入选名单，净值曲线，起点 1。"""
        value = 1.0
        curve = [value]
        for day in self.daily:
            if day.picked:
                value *= 1 + day.avg_ret
            curve.append(value)
        return curve

    @property
    def benchmark(self) -> list[float]:
        """同期全市场等权（只算有次日数据的股票），同一持仓节奏。"""
        value = 1.0
        curve = [value]
        for day in self.daily:
            value *= 1 + day.market_ret
            curve.append(value)
        return curve

    @property
    def max_drawdown(self) -> float:
        curve = self.equity
        peak = curve[0]
        worst = 0.0
        for value in curve:
            peak = max(peak, value)
            worst = min(worst, value / peak - 1)
        return worst

    def stats(self) -> dict:
        rets = [t.ret for t in self.trades]
        if not rets:
            return {
                "trades": 0,
                "mean_ret": 0.0,
                "median_ret": 0.0,
                "win_rate": 0.0,
                "limit_up_rate": 0.0,
                "mean_max_gain": 0.0,
                "best": 0.0,
                "worst": 0.0,
                "equity": 1.0,
                "max_drawdown": 0.0,
                "benchmark": 1.0,
            }
        limit_hits = sum(1 for t in self.trades if t.limit_up)
        return {
            "trades": len(rets),
            "mean_ret": statistics.fmean(rets),
            "median_ret": statistics.median(rets),
            "win_rate": sum(1 for r in rets if r > 0) / len(rets),
            "limit_up_rate": limit_hits / len(rets),
            "mean_max_gain": statistics.fmean(t.max_gain for t in self.trades),
            "best": max(rets),
            "worst": min(rets),
            "equity": self.equity[-1],
            "max_drawdown": self.max_drawdown,
            "benchmark": self.benchmark[-1],
        }


def simulate(
    series: dict[str, list[Snapshot]],
    rule: Rule | None = None,
    *,
    top_n: int = 3,
    cost: float = 0.0015,
    limit_pad: float = 0.002,
) -> Backtest:
    """核心回测循环。top_n<=0 表示全买（不做数量限制）。"""
    rule = rule or Rule()
    days = trading_days(series)

    by_day: dict[date, list[tuple[Snapshot, Snapshot | None]]] = defaultdict(list)
    for rows in series.values():
        for idx, row in enumerate(rows):
            nxt = rows[idx + 1] if idx + 1 < len(rows) else None
            by_day[row.day].append((row, nxt))

    result = Backtest(
        rule=rule,
        top_n=top_n,
        cost=cost,
        start=days[0] if days else date.today(),
        end=days[-1] if days else date.today(),
        days=len(days),
        signal_days=0,
    )

    for day in days:
        pairs = [(row, nxt) for row, nxt in by_day.get(day, []) if nxt is not None]
        if not pairs:
            continue
        market_ret = statistics.fmean(
            nxt.close / row.close - 1 for row, nxt in pairs  # type: ignore[union-attr]
        )
        lookup = {row.code: (row, nxt) for row, nxt in pairs}
        candles = [Candle(**row.to_kwargs()) for row, _ in pairs]
        hits, _ = screen(candles, rule)
        picked = hits[:top_n] if top_n > 0 else hits

        day_trades: list[Trade] = []
        for score_value, candle in picked:
            row, nxt = lookup[candle.code]
            assert nxt is not None
            buy = row.close
            ret = nxt.close / buy - 1 - cost
            day_trades.append(
                Trade(
                    day=day,
                    code=row.code,
                    name=row.name,
                    score=score_value,
                    buy=buy,
                    sell=nxt.close,
                    ret=ret,
                    max_gain=nxt.high / buy - 1,
                    limit_up=nxt.gain >= limit_ratio(row.code) - limit_pad,
                )
            )

        if day_trades:
            result.signal_days += 1
            result.trades.extend(day_trades)
        result.daily.append(
            DayResult(
                day=day,
                picked=len(day_trades),
                avg_ret=statistics.fmean(t.ret for t in day_trades) if day_trades else 0.0,
                market_ret=market_ret,
            )
        )
    return result


def _width(text: str) -> int:
    """按终端显示宽度算：中日韩全角字符占 2 列。"""
    return sum(2 if unicodedata.east_asian_width(ch) in "WF" else 1 for ch in text)


def _ljust(text: str, width: int) -> str:
    return text + " " * max(0, width - _width(text))


def _row(label: str, value: str, *, label_width: int = 24, value_width: int = 12) -> str:
    return _ljust(label, label_width) + " " * max(0, value_width - _width(value)) + value


def format_report(result: Backtest, *, show_days: int = 10) -> str:
    s = result.stats()
    lines = [
        f"回测区间 {result.start} ~ {result.end}（{result.days} 个交易日，"
        f"有信号 {result.signal_days} 天）",
        f"规则：涨幅 {result.rule.min_gain:.0%}~{result.rule.max_gain:.0%}，"
        f"量比 ≥{result.rule.min_volume_ratio:.1f}，"
        f"成交额 ≥{result.rule.min_amount / 1e8:.1f} 亿，"
        f"换手 {result.rule.min_turnover:.0%}~{result.rule.max_turnover:.0%}",
        f"成交假设：信号日收盘买入，次日收盘卖出，双边成本 {result.cost:.2%}，"
        f"每日最多买 {result.top_n if result.top_n > 0 else '全部通过'} 只",
        "",
        _row("指标", "数值"),
        "-" * 38,
        _row("成交笔数", f"{s['trades']}"),
        _row("平均次日收益", f"{s['mean_ret']:.2%}"),
        _row("收益中位数", f"{s['median_ret']:.2%}"),
        _row("胜率", f"{s['win_rate']:.2%}"),
        _row("次日涨停率", f"{s['limit_up_rate']:.2%}"),
        _row("次日盘中最高(均值)", f"{s['mean_max_gain']:.2%}"),
        _row("最好一笔", f"{s['best']:.2%}"),
        _row("最差一笔", f"{s['worst']:.2%}"),
        _row("累计净值", f"{s['equity']:.4f}"),
        _row("最大回撤", f"{s['max_drawdown']:.2%}"),
        _row("同期全市场等权", f"{s['benchmark']:.4f}"),
    ]
    if show_days > 0 and result.daily:
        recent = [d for d in result.daily if d.picked][-show_days:]
        if recent:
            lines += [
                "",
                f"最近 {len(recent)} 个信号日",
                _row("日期", _ljust("只数", 6) + _ljust("当日组合收益", 14) + "全市场"),
                "-" * 44,
            ]
            for d in recent:
                lines.append(
                    _row(
                        d.day.isoformat(),
                        _ljust(str(d.picked), 6)
                        + _ljust(f"{d.avg_ret:.2%}", 14)
                        + f"{d.market_ret:.2%}",
                    )
                )
    return "\n".join(lines)


def build_payload(result: Backtest) -> dict:
    """JSON：汇总指标 + 逐笔成交，方便自己再算。"""
    return {
        "span": {
            "start": result.start.isoformat(),
            "end": result.end.isoformat(),
            "trading_days": result.days,
            "signal_days": result.signal_days,
        },
        "assumptions": {
            "buy": "信号日收盘价",
            "sell": "次日收盘价",
            "cost": result.cost,
            "top_n": result.top_n,
        },
        "rule": asdict(result.rule),
        "stats": {k: (round(v, 6) if isinstance(v, float) else v) for k, v in result.stats().items()},
        "trades": [
            {
                "day": t.day.isoformat(),
                "code": t.code,
                "name": t.name,
                "score": t.score,
                "buy": t.buy,
                "sell": t.sell,
                "ret": round(t.ret, 6),
                "max_gain": round(t.max_gain, 6),
                "limit_up": t.limit_up,
            }
            for t in result.trades
        ],
        "daily": [
            {
                "day": d.day.isoformat(),
                "picked": d.picked,
                "avg_ret": round(d.avg_ret, 6),
                "market_ret": round(d.market_ret, 6),
            }
            for d in result.daily
        ],
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="尾盘选股规则的历史回测（教学示例）")
    parser.add_argument("csv_path", help="日线长表 CSV（多股票、多交易日）")
    parser.add_argument("--top", type=int, default=3, help="每日最多买几只，0 表示全部通过")
    parser.add_argument("--cost", type=float, default=0.0015, help="双边成本，默认 0.15%%")
    parser.add_argument("--amount-unit", choices=("yuan", "wan"), default="yuan",
                        help="成交额列的单位（表头没写时才用）")
    parser.add_argument("--min-history", type=int, default=5,
                        help="每只股票至少需要多少个交易日的预热（算量比用）")
    parser.add_argument("--min-gain", type=float, default=0.02)
    parser.add_argument("--max-gain", type=float, default=0.06)
    parser.add_argument("--min-volume-ratio", type=float, default=1.5)
    parser.add_argument("--min-amount", type=float, default=3.0, help="成交额下限，单位：亿元")
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--show-days", type=int, default=10, help="回测尾部打印多少个信号日，0 关闭")
    args = parser.parse_args(argv)

    rule = replace(
        Rule(),
        min_gain=args.min_gain,
        max_gain=args.max_gain,
        min_volume_ratio=args.min_volume_ratio,
        min_amount=args.min_amount * 1e8,
    )
    bars = load_bars(args.csv_path, amount_unit=args.amount_unit)
    series = build_series(bars, min_history=args.min_history)
    if not series:
        print("数据不够：每只股票至少要有 6 个交易日（5 天预热 + 1 天筛选）。")
        return 1

    result = simulate(series, rule, top_n=args.top, cost=args.cost)
    if args.json:
        print(json.dumps(build_payload(result), ensure_ascii=False, indent=2))
    else:
        print(format_report(result, show_days=args.show_days))
        print("\n提醒：没建模涨跌停买不进、停牌和滑点，这批数字偏乐观。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
