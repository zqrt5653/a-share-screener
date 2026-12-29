#!/usr/bin/env python3
"""生成虚构的演示长表数据（data/panel_demo.csv）。

只为让回测流程能跑起来：代码 900101 起、名字"演示甲"等都对应不上任何真实股票。
真实回测请从行情软件导出自己的数据。

    python tools/make_demo_panel.py
"""

from __future__ import annotations

import csv
import random
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "data" / "panel_demo.csv"

STOCKS = [
    ("900101", "演示甲", 12.40, 6.0e8),
    ("900102", "演示乙", 8.60, 7.2e8),
    ("900103", "演示丙", 21.30, 4.4e8),
    ("900104", "演示丁", 5.75, 8.6e8),
]

COLUMNS = ["date", "code", "name", "open", "high", "low", "close", "volume", "amount", "turnover"]


def trading_days(start: date, count: int) -> list[date]:
    days, cur = [], start
    while len(days) < count:
        if cur.weekday() < 5:
            days.append(cur)
        cur += timedelta(days=1)
    return days


def main() -> None:
    rng = random.Random(20261226)
    days = trading_days(date(2026, 10, 8), 45)
    rows: list[dict] = []

    for code, name, price, float_shares in STOCKS:
        close = price
        base_volume = float_shares * 0.025 / 100  # 手：约 2.5% 换手
        for day in days:
            prev_close = close
            spike = rng.random() < 0.14
            if spike:
                gain = rng.uniform(0.025, 0.055)
                volume = base_volume * rng.uniform(1.8, 2.8)
                gap = rng.uniform(-0.004, 0.006)
                close = round(prev_close * (1 + gain), 2)
                open_ = round(prev_close * (1 + gap), 2)
                high = round(close * (1 + rng.uniform(0.0, 0.0035)), 2)
                low = round(min(open_, close) * (1 - rng.uniform(0.0, 0.008)), 2)
            else:
                gain = rng.uniform(-0.022, 0.018)
                volume = base_volume * rng.uniform(0.7, 1.4)
                close = round(prev_close * (1 + gain), 2)
                open_ = round(prev_close * (1 + rng.uniform(-0.006, 0.006)), 2)
                high = round(max(open_, close) * (1 + rng.uniform(0.0, 0.012)), 2)
                low = round(min(open_, close) * (1 - rng.uniform(0.0, 0.012)), 2)

            amount = round(volume * 100 * close, 2)
            turnover = round(volume * 100 / float_shares, 4)
            rows.append(
                {
                    "date": day.isoformat(),
                    "code": code,
                    "name": name,
                    "open": f"{open_:.2f}",
                    "high": f"{high:.2f}",
                    "low": f"{low:.2f}",
                    "close": f"{close:.2f}",
                    "volume": int(volume),
                    "amount": f"{amount:.2f}",
                    "turnover": f"{turnover:.4f}",
                }
            )

    OUT.parent.mkdir(parents=True, exist_ok=True)
    with OUT.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=COLUMNS)
        writer.writeheader()
        writer.writerows(rows)
    print(f"写入 {OUT}：{len(rows)} 行（{len(STOCKS)} 只 × {len(days)} 天）")


if __name__ == "__main__":
    main()
