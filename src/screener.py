#!/usr/bin/env python3
"""A 股尾盘选股初筛脚本（教学示例，非投资建议）。

读取一份"日线快照"CSV，先按硬性条件剔除，再按规则打分排序。

用法：
    python src/screener.py data/sample_watchlist.csv
    python src/screener.py data/sample_watchlist.csv --top 3
    python src/screener.py data/sample_watchlist.csv --json
    python src/screener.py --panel data/panel_demo.csv --date 2026-12-08
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
from dataclasses import asdict, dataclass
from datetime import date

COLUMNS = [
    "code",
    "name",
    "open",
    "high",
    "low",
    "close",
    "prev_close",
    "volume",
    "avg_volume5",
    "amount",
    "turnover",
]


@dataclass
class Candle:
    """一只股票的日线快照。"""

    code: str
    name: str
    open: float
    high: float
    low: float
    close: float
    prev_close: float
    volume: float
    avg_volume5: float
    amount: float
    turnover: float

    @property
    def gain(self) -> float:
        """当日涨幅。"""
        return self.close / self.prev_close - 1 if self.prev_close else 0.0

    @property
    def pullback(self) -> float:
        """收盘价距当日最高价的回落比例。"""
        return (self.high - self.close) / self.high if self.high else 0.0

    @property
    def volume_ratio(self) -> float:
        """当日成交量相对近 5 日均量的倍数。"""
        return self.volume / self.avg_volume5 if self.avg_volume5 else 0.0

    @property
    def is_yang(self) -> bool:
        """收盘价是否高于开盘价（阳线）。"""
        return self.close > self.open


@dataclass
class Rule:
    """筛选规则，全部可调。"""

    min_gain: float = 0.02          # 涨幅下限 2%
    max_gain: float = 0.06          # 涨幅上限 6%
    max_pullback: float = 0.005     # 距日内高点回落不超过 0.5%
    min_volume_ratio: float = 1.5   # 量比下限 1.5 倍
    min_amount: float = 3e8         # 成交额下限 3 亿元
    min_turnover: float = 0.03      # 换手下限 3%
    max_turnover: float = 0.15      # 换手上限 15%


def load_candles(path: str) -> list[Candle]:
    """从 CSV 读取快照，缺列直接报错，空行跳过。"""
    candles: list[Candle] = []
    with open(path, newline="", encoding="utf-8-sig") as fh:
        reader = csv.DictReader(fh)
        fieldnames = reader.fieldnames or []
        missing = [c for c in COLUMNS if c not in fieldnames]
        if missing:
            raise ValueError(f"CSV 缺少列: {', '.join(missing)}")
        for raw in reader:
            if not (raw.get("code") or "").strip():
                continue
            candles.append(
                Candle(
                    code=raw["code"].strip(),
                    name=(raw.get("name") or "").strip(),
                    open=float(raw["open"]),
                    high=float(raw["high"]),
                    low=float(raw["low"]),
                    close=float(raw["close"]),
                    prev_close=float(raw["prev_close"]),
                    volume=float(raw["volume"]),
                    avg_volume5=float(raw["avg_volume5"]),
                    amount=float(raw["amount"]),
                    turnover=float(raw["turnover"]),
                )
            )
    return candles


def check(candle: Candle, rule: Rule) -> tuple[bool, list[str]]:
    """返回 (是否通过, 未通过原因列表)。"""
    reasons: list[str] = []
    if not rule.min_gain <= candle.gain <= rule.max_gain:
        reasons.append(
            f"涨幅 {candle.gain:.2%} 不在 {rule.min_gain:.0%}~{rule.max_gain:.0%}"
        )
    if not candle.is_yang:
        reasons.append("收盘未高于开盘（阴线）")
    if candle.pullback > rule.max_pullback:
        reasons.append(
            f"距日内高点回落 {candle.pullback:.2%} 超过 {rule.max_pullback:.1%}"
        )
    if candle.volume_ratio < rule.min_volume_ratio:
        reasons.append(f"量比 {candle.volume_ratio:.2f} 低于 {rule.min_volume_ratio}")
    if candle.amount < rule.min_amount:
        reasons.append(
            f"成交额 {candle.amount / 1e8:.2f} 亿低于 {rule.min_amount / 1e8:.1f} 亿"
        )
    if not rule.min_turnover <= candle.turnover <= rule.max_turnover:
        reasons.append(
            f"换手率 {candle.turnover:.1%} 不在 "
            f"{rule.min_turnover:.0%}~{rule.max_turnover:.0%}"
        )
    return (not reasons), reasons


def score(candle: Candle, rule: Rule) -> float:
    """打分：涨幅位置 40 分 + 封板强度 30 分 + 放量程度 30 分。"""
    span = max(rule.max_gain - rule.min_gain, 1e-9)
    gain_part = min(max((candle.gain - rule.min_gain) / span, 0.0), 1.0) * 40
    pull_part = max(0.0, 1 - candle.pullback / rule.max_pullback) * 30
    vol_part = min(candle.volume_ratio / 3.0, 1.0) * 30
    return round(gain_part + pull_part + vol_part, 1)


def screen(candles: list[Candle], rule: Rule):
    """逐只筛选，通过的按分数从高到低排序。"""
    hits: list[tuple[float, Candle]] = []
    rejected: list[tuple[Candle, list[str]]] = []
    for candle in candles:
        ok, reasons = check(candle, rule)
        if ok:
            hits.append((score(candle, rule), candle))
        else:
            rejected.append((candle, reasons))
    hits.sort(key=lambda item: (item[0], item[1].amount), reverse=True)
    return hits, rejected


def format_hits(hits: list[tuple[float, Candle]]) -> str:
    header = (
        f"{'排名':<4}{'代码':<9}{'名称':<10}{'涨幅':>8}{'收盘':>8}"
        f"{'量比':>7}{'成交额(亿)':>12}{'换手':>8}{'评分':>7}"
    )
    lines = [header, "-" * 76]
    for idx, (sc, c) in enumerate(hits, 1):
        lines.append(
            f"{idx:<4}{c.code:<9}{c.name:<10}{c.gain:>8.2%}{c.close:>8.2f}"
            f"{c.volume_ratio:>7.2f}{c.amount / 1e8:>12.2f}"
            f"{c.turnover:>8.1%}{sc:>7.1f}"
        )
    return "\n".join(lines)


def build_payload(
    candles: list[Candle],
    hits: list[tuple[float, Candle]],
    rejected: list[tuple[Candle, list[str]]],
    rule: Rule,
) -> dict:
    """组装 JSON 输出：通过名单 + 每只剔除原因，方便事后复盘。"""
    return {
        "total": len(candles),
        "passed": len(hits),
        "rejected_total": len(rejected),
        "rule": asdict(rule),
        "hits": [
            {
                "code": c.code,
                "name": c.name,
                "gain": round(c.gain, 6),
                "close": c.close,
                "volume_ratio": round(c.volume_ratio, 4),
                "amount": c.amount,
                "turnover": c.turnover,
                "score": sc,
            }
            for sc, c in hits
        ],
        "rejected": [
            {"code": c.code, "name": c.name, "reasons": reasons}
            for c, reasons in rejected
        ],
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="A 股尾盘选股初筛（教学示例）")
    parser.add_argument("csv_path", nargs="?", help="日线快照 CSV 路径（与 --panel 二选一）")
    parser.add_argument("--panel", help="日线长表 CSV（多股票、多交易日），自动算出量比等指标")
    parser.add_argument("--date", help="配合 --panel：取哪一天的快照，默认最后一个交易日")
    parser.add_argument("--json", action="store_true", help="以 JSON 输出结果")
    parser.add_argument("--top", type=int, default=0, help="只显示前 N 名，0 表示全部")
    args = parser.parse_args(argv)

    rule = Rule()
    if args.panel:
        from dataset import build_series, load_bars, trading_days

        series = build_series(load_bars(args.panel))
        days = trading_days(series)
        if not days:
            print("长表里没有足够的数据（每只股票至少 6 个交易日）。")
            return 1
        target = date.fromisoformat(args.date) if args.date else days[-1]
        candles = [
            Candle(**row.to_kwargs())
            for rows in series.values()
            for row in rows
            if row.day == target
        ]
        if not candles:
            print(f"{target} 没有可用的快照，可选日期：{days[0]} ~ {days[-1]}")
            return 1
        print(f"快照日期 {target}，共 {len(candles)} 只（来自长表 {args.panel}）")
    elif args.csv_path:
        candles = load_candles(args.csv_path)
    else:
        parser.error("要么给一个快照 CSV 路径，要么用 --panel 指定长表")

    hits, rejected = screen(candles, rule)
    if args.top > 0:
        hits = hits[: args.top]

    if args.json:
        payload = build_payload(candles, hits, rejected, rule)
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return 0

    print(f"样本 {len(candles)} 只，通过 {len(hits)} 只，剔除 {len(rejected)} 只\n")
    print(format_hits(hits) if hits else "没有股票通过全部条件。")
    if rejected:
        print("\n剔除原因（最多 5 条）：")
        for candle, reasons in rejected[:5]:
            print(f"  {candle.code} {candle.name}: {'；'.join(reasons)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
