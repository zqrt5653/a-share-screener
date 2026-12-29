"""规则与读取逻辑的单元测试。

运行：python -m unittest discover -s tests -v
"""

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from screener import (  # noqa: E402
    Candle,
    Rule,
    build_payload,
    check,
    load_candles,
    score,
    screen,
)


def make(**kwargs) -> Candle:
    """构造一只默认全部达标的股票，按需覆盖字段。"""
    base = dict(
        code="900999",
        name="测试股",
        open=10.05,
        high=10.60,
        low=10.00,
        close=10.55,
        prev_close=10.00,
        volume=45_000_000,
        avg_volume5=25_000_000,
        amount=475_000_000,
        turnover=0.06,
    )
    base.update(kwargs)
    return Candle(**base)


class TestCheck(unittest.TestCase):
    def setUp(self):
        self.rule = Rule()

    def test_pass(self):
        ok, reasons = check(make(), self.rule)
        self.assertTrue(ok)
        self.assertEqual(reasons, [])

    def test_limit_up_rejected(self):
        # 涨停（+10%）不该被选进 2%~6% 区间
        ok, reasons = check(make(close=11.00, high=11.00), self.rule)
        self.assertFalse(ok)
        self.assertTrue(any("涨幅" in r for r in reasons))

    def test_weak_gain_rejected(self):
        ok, reasons = check(make(close=10.12, high=10.15), self.rule)
        self.assertFalse(ok)
        self.assertTrue(any("涨幅" in r for r in reasons))

    def test_far_from_high_rejected(self):
        # 涨幅达标，但收盘离日内高点太远
        ok, reasons = check(make(close=10.40, high=10.90), self.rule)
        self.assertFalse(ok)
        self.assertTrue(any("回落" in r for r in reasons))

    def test_low_volume_rejected(self):
        ok, reasons = check(make(volume=26_000_000), self.rule)
        self.assertFalse(ok)
        self.assertTrue(any("量比" in r for r in reasons))

    def test_small_amount_rejected(self):
        ok, reasons = check(make(amount=150_000_000), self.rule)
        self.assertFalse(ok)
        self.assertTrue(any("成交额" in r for r in reasons))

    def test_overheated_turnover_rejected(self):
        ok, reasons = check(make(turnover=0.22), self.rule)
        self.assertFalse(ok)
        self.assertTrue(any("换手率" in r for r in reasons))

    def test_yin_candle_rejected(self):
        ok, reasons = check(make(open=10.60, close=10.40, high=10.62), self.rule)
        self.assertFalse(ok)
        self.assertTrue(any("阴线" in r for r in reasons))


class TestScore(unittest.TestCase):
    def test_score_within_range(self):
        sc = score(make(), Rule())
        self.assertGreaterEqual(sc, 0)
        self.assertLessEqual(sc, 100)

    def test_near_high_scores_higher(self):
        rule = Rule()
        near = score(make(close=10.59, high=10.60), rule)
        far = score(make(close=10.54, high=10.60), rule)
        self.assertGreater(near, far)


class TestSampleData(unittest.TestCase):
    def test_load_sample(self):
        candles = load_candles(str(ROOT / "data" / "sample_watchlist.csv"))
        self.assertEqual(len(candles), 12)

    def test_sample_hits(self):
        candles = load_candles(str(ROOT / "data" / "sample_watchlist.csv"))
        hits, rejected = screen(candles, Rule())
        self.assertEqual(len(hits), 3)
        self.assertEqual(len(rejected), 9)
        self.assertEqual(hits[0][1].code, "900008")


class TestJsonPayload(unittest.TestCase):
    def test_payload_carries_rejected_reasons(self):
        candles = load_candles(str(ROOT / "data" / "sample_watchlist.csv"))
        hits, rejected = screen(candles, Rule())
        payload = build_payload(candles, hits, rejected, Rule())
        self.assertEqual(payload["total"], 12)
        self.assertEqual(payload["passed"], 3)
        self.assertEqual(payload["rejected_total"], 9)
        self.assertEqual(len(payload["rejected"]), 9)
        self.assertTrue(all(item["reasons"] for item in payload["rejected"]))
        self.assertEqual(payload["hits"][0]["code"], "900008")


if __name__ == "__main__":
    unittest.main()
