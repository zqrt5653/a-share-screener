"""回测核心逻辑的单元测试：成交假设、涨停判定、汇总指标。

运行：python -m unittest discover -s tests -v
"""

import sys
import unittest
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from backtest import build_payload, format_report, limit_ratio, simulate  # noqa: E402
from dataset import Bar, build_series, load_bars  # noqa: E402
from screener import Rule  # noqa: E402

LAX = Rule(
    min_gain=-0.5,
    max_gain=0.5,
    max_pullback=1.0,
    min_volume_ratio=0.0,
    min_amount=0.0,
    min_turnover=0.0,
    max_turnover=1.0,
)

DAYS = [date(2026, 12, d) for d in (1, 2, 3, 4, 7, 8)]


def bar(code: str, day: date, close: float, *, high: float | None = None) -> Bar:
    return Bar(
        code=code,
        name="测试",
        day=day,
        open=round(close * 0.99, 2),
        high=high if high is not None else round(close * 1.001, 2),
        low=round(close * 0.98, 2),
        close=close,
        volume=50_000,
        amount=4e8,
        turnover=0.06,
    )


def two_stock_series():
    a = [10.0, 10.1, 10.2, 10.5, 10.3, 10.6]
    b = [20.0, 19.8, 20.4, 20.2, 20.9, 20.5]
    bars = [bar("600001", d, c) for d, c in zip(DAYS, a)]
    bars += [bar("600002", d, c) for d, c in zip(DAYS, b)]
    return build_series(bars, min_history=2)


class TestLimitRatio(unittest.TestCase):
    def test_main_board(self):
        self.assertAlmostEqual(limit_ratio("600001"), 0.10)

    def test_chi_next_and_star(self):
        self.assertAlmostEqual(limit_ratio("300001"), 0.20)
        self.assertAlmostEqual(limit_ratio("688001"), 0.20)

    def test_beijing(self):
        self.assertAlmostEqual(limit_ratio("830001"), 0.30)
        self.assertAlmostEqual(limit_ratio("920001"), 0.30)


class TestSimulate(unittest.TestCase):
    def test_trades_follow_close_to_close(self):
        series = two_stock_series()
        result = simulate(series, LAX, top_n=1, cost=0.0)
        self.assertEqual(result.signal_days, 3)
        self.assertEqual(len(result.trades), 3)
        self.assertNotIn(DAYS[-1].isoformat(), [d.day.isoformat() for d in result.daily])

        by_code = {code: rows for code, rows in series.items()}
        for trade in result.trades:
            rows = by_code[trade.code]
            idx = [r.day for r in rows].index(trade.day)
            self.assertAlmostEqual(trade.ret, rows[idx + 1].close / rows[idx].close - 1)
            self.assertAlmostEqual(trade.buy, rows[idx].close)
            self.assertAlmostEqual(trade.sell, rows[idx + 1].close)

    def test_cost_is_subtracted(self):
        series = two_stock_series()
        free = simulate(series, LAX, top_n=1, cost=0.0)
        paid = simulate(series, LAX, top_n=1, cost=0.002)
        self.assertAlmostEqual(free.trades[0].ret - paid.trades[0].ret, 0.002)

    def test_top_n_limits_orders(self):
        series = two_stock_series()
        result = simulate(series, LAX, top_n=1, cost=0.0)
        per_day = {}
        for trade in result.trades:
            per_day[trade.day] = per_day.get(trade.day, 0) + 1
        self.assertTrue(all(count == 1 for count in per_day.values()))

    def test_empty_series_is_safe(self):
        result = simulate({}, LAX)
        self.assertEqual(result.trades, [])
        stats = result.stats()
        self.assertEqual(stats["trades"], 0)
        self.assertAlmostEqual(stats["equity"], 1.0)


class TestReport(unittest.TestCase):
    def test_report_and_payload_keys(self):
        series = two_stock_series()
        result = simulate(series, LAX, top_n=2, cost=0.0015)
        text = format_report(result, show_days=3)
        self.assertIn("成交笔数", text)
        self.assertIn("同期全市场等权", text)
        payload = build_payload(result)
        self.assertEqual(set(payload), {"span", "assumptions", "rule", "stats", "trades", "daily"})
        self.assertEqual(len(payload["trades"]), len(result.trades))
        self.assertEqual(payload["span"]["signal_days"], result.signal_days)


class TestDemoPanel(unittest.TestCase):
    def test_demo_panel_loads_and_trades(self):
        path = ROOT / "data" / "panel_demo.csv"
        series = build_series(load_bars(path), min_history=5)
        self.assertEqual(len(series), 4)
        result = simulate(series, Rule(), top_n=3)
        self.assertGreater(result.signal_days, 0)
        self.assertGreater(len(result.trades), 0)


if __name__ == "__main__":
    unittest.main()
