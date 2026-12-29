"""真实日线导入的单元测试：编码、表头、单位、派生指标。

运行：python -m unittest discover -s tests -v
"""

import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from dataset import build_series, load_bars, trading_days  # noqa: E402

CHINESE_HEADER = "日期,代码,股票名称,开盘,最高,最低,收盘,成交量,成交额(万元),换手率,昨收"
DAYS = [
    "20261201",
    "20261202",
    "20261203",
    "20261204",
    "20261205",
    "20261208",
    "20261209",
]


def write_temp(tmpdir: str, name: str, text: str, encoding: str) -> str:
    path = Path(tmpdir) / name
    path.write_bytes(text.encode(encoding))
    return str(path)


def chinese_csv(rows: list[str]) -> str:
    return "\n".join([CHINESE_HEADER, *rows]) + "\n"


class TestLoadBars(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.rows = [
            f"{d},600001.SH,测试股,10.00,10.40,9.90,10.30,50000,{15000 + i},6.5%,10.00"
            for i, d in enumerate(DAYS)
        ]

    def tearDown(self):
        self.tmp.cleanup()

    def test_gbk_chinese_headers(self):
        path = write_temp(self.tmp.name, "a.csv", chinese_csv(self.rows), "gb18030")
        bars = load_bars(path)
        self.assertEqual(len(bars), 7)
        self.assertEqual(bars[0].day.isoformat(), "2026-12-01")
        self.assertEqual(bars[0].code, "600001")
        self.assertAlmostEqual(bars[0].turnover, 0.065)
        # 表头写着 (万元)，1.5 万万元 = 1.5 亿元
        self.assertAlmostEqual(bars[0].amount, 1.5e8)
        self.assertAlmostEqual(bars[0].prev_close or 0, 10.00)

    def test_utf8_bom_and_tab_delimiter(self):
        header = "date\tcode\tname\topen\thigh\tlow\tclose\tvolume\tamount\tturnover"
        row = "2026/12/01\t000002\t测试\t1.0\t1.1\t0.9\t1.05\t1000\t4.2e7\t8.0"
        path = write_temp(self.tmp.name, "b.csv", "\n".join([header, row]) + "\n", "utf-8-sig")
        bars = load_bars(path)
        self.assertEqual(len(bars), 1)
        self.assertEqual(bars[0].code, "000002")
        self.assertAlmostEqual(bars[0].turnover, 0.08)  # 不带 %，大于 1 视为百分数

    def test_chinese_date_and_suffix_units(self):
        header = "日期,代码,名称,开盘,最高,最低,收盘,成交量,成交额,换手率"
        row = "2026年12月01日,300001,测试,1,1,1,1,1000,3.2亿,5.2"
        path = write_temp(self.tmp.name, "c.csv", "\n".join([header, row]) + "\n", "utf-8")
        bars = load_bars(path)
        self.assertEqual(bars[0].day.isoformat(), "2026-12-01")
        self.assertAlmostEqual(bars[0].amount, 3.2e8)
        self.assertAlmostEqual(bars[0].turnover, 0.052)

    def test_missing_turnover_raises(self):
        header = "日期,代码,开盘,最高,最低,收盘,成交量,成交额"
        row = "20261201,600001,10,11,9,10.5,1000,1e8"
        path = write_temp(self.tmp.name, "d.csv", "\n".join([header, row]) + "\n", "utf-8")
        with self.assertRaises(ValueError) as ctx:
            load_bars(path)
        self.assertIn("换手率", str(ctx.exception))


class TestBuildSeries(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        volumes = [10000, 12000, 8000, 9000, 11000, 60000, 30000]
        rows = [
            f"{d},600001,测试股,10.00,10.40,9.90,10.30,{v},1.5,6.5%"
            for d, v in zip(DAYS, volumes)
        ]
        head = "日期,代码,股票名称,开盘,最高,最低,收盘,成交量,成交额,换手率"
        self.path = write_temp(self.tmp.name, "e.csv", "\n".join([head, *rows]) + "\n", "gb18030")

    def tearDown(self):
        self.tmp.cleanup()

    def test_warmup_drops_first_five_days(self):
        series = build_series(load_bars(self.path), min_history=5)
        rows = series["600001"]
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0].day.isoformat(), "2026-12-08")
        self.assertAlmostEqual(rows[0].avg_volume5, 10000)  # (10000+12000+8000+9000+11000)/5

    def test_prev_close_comes_from_previous_bar(self):
        series = build_series(load_bars(self.path), min_history=5)
        self.assertAlmostEqual(series["600001"][0].prev_close, 10.30)

    def test_not_enough_history_returns_empty(self):
        series = build_series(load_bars(self.path), min_history=7)
        self.assertEqual(series, {})

    def test_trading_days_sorted(self):
        series = build_series(load_bars(self.path), min_history=5)
        days = trading_days(series)
        self.assertEqual([d.isoformat() for d in days], ["2026-12-08", "2026-12-09"])


class TestPanelTemplate(unittest.TestCase):
    def test_panel_template_covers_required_columns(self):
        from dataset import REQUIRED

        text = (ROOT / "data" / "panel_template.csv").read_text(encoding="utf-8-sig")
        header = [c.strip() for c in text.splitlines()[0].split(",")]
        self.assertTrue(set(REQUIRED).issubset(header), f"模板缺列: {set(REQUIRED) - set(header)}")

    def test_panel_template_has_no_rows(self):
        text = (ROOT / "data" / "panel_template.csv").read_text(encoding="utf-8-sig")
        self.assertEqual(len([line for line in text.splitlines() if line.strip()]), 1)


if __name__ == "__main__":
    unittest.main()
