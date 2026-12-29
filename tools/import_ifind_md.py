"""把 iFinD 返回的 markdown 表格整理成 dataset.py 能直接吃的长表 CSV。

用法：
    python tools/import_ifind_md.py tools/_raw_ifind.md data/panel_watchlist.csv

特点：
- 每个表格按表头名字取列，不怕列顺序变化。
- 成交量/成交额带「万」「亿」表头单位的自动换算成 股 / 元。
- 只有收盘价、没有开高低量的行（周末/停牌占位）自动丢掉。
"""

from __future__ import annotations

import csv
import sys
from pathlib import Path

NAME_MAP = {
    "证券代码": "code",
    "代码": "code",
    "证券简称": "name",
    "名称": "name",
    "日期": "date",
    "开盘价": "open",
    "最高价": "high",
    "最低价": "low",
    "收盘价": "close",
    "成交量": "volume",
    "成交额": "amount",
    "换手率": "turnover",
}


def canon(header: str) -> str | None:
    bare = header.split("（")[0].split("(")[0].strip()
    return NAME_MAP.get(bare)


def unit_scale(header: str) -> float:
    if "亿" in header:
        return 1e8
    if "万" in header:
        return 1e4
    return 1.0


def parse(path: Path) -> list[dict[str, str]]:
    rows: list[dict[str, str]] = []
    headers: list[str] = []
    scales: dict[str, float] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        text = line.strip()
        if not text.startswith("|"):
            if headers:
                headers = []
            continue
        cells = [c.strip() for c in text.strip("|").split("|")]
        if all(set(c) <= set("-: ") for c in cells if c):
            continue
        if canon(cells[0]) == "code":
            headers = cells
            scales = {canon(h) or h: unit_scale(h) for h in cells}
            continue
        if not headers or len(cells) != len(headers):
            continue
        record: dict[str, str] = {}
        for header, value in zip(headers, cells):
            key = canon(header)
            if key is None:
                continue
            record[key] = value.replace("\t", "")
        if not record.get("code") or not record.get("date"):
            continue
        if not all(record.get(k) for k in ("open", "high", "low", "close", "volume", "amount", "turnover")):
            continue
        for key in ("volume", "amount"):
            record[key] = repr(float(record[key]) * scales.get(key, 1.0))
        record["turnover"] = record["turnover"] + "%"
        rows.append(record)
    rows.sort(key=lambda r: (r["code"], r["date"]))
    return rows


def main(argv: list[str]) -> int:
    if len(argv) != 3:
        print(__doc__)
        return 2
    src, dst = Path(argv[1]), Path(argv[2])
    rows = parse(src)
    if not rows:
        print("没有解析到有效数据行")
        return 1
    dst.parent.mkdir(parents=True, exist_ok=True)
    with dst.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.writer(fh)
        writer.writerow(["代码", "名称", "日期", "开盘价", "最高价", "最低价", "收盘价", "成交量", "成交额", "换手率"])
        for r in rows:
            writer.writerow([r["code"], r.get("name", ""), r["date"], r["open"], r["high"], r["low"],
                             r["close"], r["volume"], r["amount"], r["turnover"]])
    codes = sorted({r["code"] for r in rows})
    days = len({r["date"] for r in rows})
    print(f"写出 {len(rows)} 行 -> {dst}")
    print(f"股票 {len(codes)} 只：{', '.join(codes)}；交易日 {days} 个")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
