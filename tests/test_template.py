"""模板 CSV 与代码列定义的测试。

运行：python -m unittest discover -s tests -v
"""

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from screener import COLUMNS  # noqa: E402


class TestTemplate(unittest.TestCase):
    def test_header_matches_columns(self):
        # 模板表头必须与代码要求的列完全一致，否则照着模板填也会报缺列
        text = (ROOT / "data" / "template.csv").read_text(encoding="utf-8-sig")
        first_line = text.splitlines()[0]
        self.assertEqual([c.strip() for c in first_line.split(",")], COLUMNS)

    def test_no_data_rows(self):
        # 模板只给表头，不带任何示例数据，避免被误当成真实行情
        text = (ROOT / "data" / "template.csv").read_text(encoding="utf-8-sig")
        self.assertEqual(len([line for line in text.splitlines() if line.strip()]), 1)


if __name__ == "__main__":
    unittest.main()
