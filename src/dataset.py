#!/usr/bin/env python3
"""真实日线数据导入。

把行情软件导出的 CSV 整理成统一结构，供 screener.py（单日筛选）和
backtest.py（历史回测）使用。

支持的情况：
- 编码：UTF-8（含 BOM）、GBK/GB18030、UTF-16，自动识别
- 分隔符：逗号、制表符、分号
- 表头：中文或英文，带单位、带括号、带百分号都能认
- 数值：带千分位逗号、"3.2亿"、"5600万"、"5.2%" 这类写法
- 日期："20261226"、"2026-12-26"、"2026/12/26"、"2026年12月26日" 等

不内置任何行情接口，也不帮你下载数据：你需要从客户端导出，
导出格式见 docs/data-format.md。
"""

from __future__ import annotations

import csv
import io
import re
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path

# 需要的字段（canonical 名）与导出文件里可能出现的各种表头
COLUMN_ALIASES: dict[str, tuple[str, ...]] = {
    "date": ("date", "day", "trade_date", "日期", "交易日期", "时间", "交易日"),
    "code": ("code", "symbol", "代码", "股票代码", "证券代码", "合约代码"),
    "name": ("name", "名称", "股票名称", "证券名称", "简称", "股票简称"),
    "open": ("open", "开盘", "开盘价", "今开"),
    "high": ("high", "最高", "最高价"),
    "low": ("low", "最低", "最低价"),
    "close": ("close", "收盘", "收盘价", "最新价", "现价"),
    "volume": ("volume", "vol", "成交量", "成交量手", "总量"),
    "amount": ("amount", "成交额", "成交金额", "金额", "成交额元", "额"),
    "turnover": ("turnover", "换手率", "换手", "换手率%"),
    "prev_close": ("prev_close", "昨收", "昨收盘", "前收盘"),
}

REQUIRED = ("date", "code", "open", "high", "low", "close", "volume", "amount", "turnover")

_NUM_CLEAN = re.compile(r"[,\s，]")
_DATE_YMD = re.compile(r"^(\d{4})\D?(\d{1,2})\D?(\d{1,2})")


@dataclass(frozen=True)
class Bar:
    """原始一根日线（未经任何计算）。"""

    code: str
    name: str
    day: date
    open: float
    high: float
    low: float
    close: float
    volume: float
    amount: float
    turnover: float
    prev_close: float | None = None


@dataclass(frozen=True)
class Snapshot:
    """带派生指标的日线，字段与 screener.Candle 对齐。"""

    code: str
    name: str
    day: date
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
        """当日涨幅（相对昨收）。"""
        return self.close / self.prev_close - 1 if self.prev_close else 0.0

    @property
    def pullback(self) -> float:
        """收盘价距当日最高价的回落比例。"""
        return (self.high - self.close) / self.high if self.high else 0.0

    @property
    def volume_ratio(self) -> float:
        """量比：当日成交量 / 前 5 日均量。"""
        return self.volume / self.avg_volume5 if self.avg_volume5 else 0.0

    def to_kwargs(self) -> dict:
        """转成 screener.Candle 的构造参数。"""
        return {
            "code": self.code,
            "name": self.name,
            "open": self.open,
            "high": self.high,
            "low": self.low,
            "close": self.close,
            "prev_close": self.prev_close,
            "volume": self.volume,
            "avg_volume5": self.avg_volume5,
            "amount": self.amount,
            "turnover": self.turnover,
        }


def _read_text(path: str | Path) -> str:
    """按 UTF-8 / GB18030 / UTF-16 顺序尝试解码。"""
    raw = Path(path).read_bytes()
    for encoding in ("utf-8-sig", "utf-16", "gb18030"):
        try:
            return raw.decode(encoding)
        except UnicodeDecodeError:
            continue
    raise ValueError(f"无法识别文件编码：{path}（试过 UTF-8 / UTF-16 / GB18030）")


def _sniff_delimiter(text: str) -> str:
    """看表头里哪个分隔符出现得多。"""
    header = text.splitlines()[0] if text.splitlines() else ""
    counts = {d: header.count(d) for d in (",", "\t", ";")}
    best = max(counts, key=counts.get)
    return best if counts[best] else ","


def _strip_units(header: str) -> str:
    """去掉表头里的括号、单位、空格，并统一小写。"""
    text = str(header).strip()
    for left, right in (("（", "）"), ("(", ")"), ("[", "]")):
        text = re.sub(re.escape(left) + r".*?" + re.escape(right), "", text)
    text = text.replace("%", "").replace("％", "")
    return re.sub(r"\s+", "", text).lower()


def _map_columns(fieldnames: list[str]) -> dict[str, str]:
    """canonical 名 → 文件里的真实表头。"""
    normalized = {_strip_units(f): f for f in fieldnames if f}
    mapping: dict[str, str] = {}
    for canon, aliases in COLUMN_ALIASES.items():
        for alias in aliases:
            key = _strip_units(alias)
            if key in normalized:
                mapping[canon] = normalized[key]
                break
    return mapping


def _header_unit_scale(header: str) -> float | None:
    """表头自带单位时返回换算系数，例如 成交额(万元)。"""
    text = str(header)
    if "亿" in text:
        return 1e8
    if "万" in text:
        return 1e4
    return None


def _parse_number(text: str | None) -> float | None:
    """解析带千分位、亿/万/手后缀的数字。"""
    if text is None:
        return None
    raw = _NUM_CLEAN.sub("", str(text).strip())
    if not raw or raw in {"-", "--", "—", "None", "nan", "NaN"}:
        return None
    scale = 1.0
    if raw.endswith("%") or raw.endswith("％"):
        return float(raw[:-1]) / 100
    if raw.endswith("亿"):
        scale, raw = 1e8, raw[:-1]
    elif raw.endswith("万"):
        scale, raw = 1e4, raw[:-1]
    elif raw.endswith("手"):
        raw = raw[:-1]
    try:
        return float(raw) * scale
    except ValueError:
        return None


def _parse_ratio(text: str | None) -> float | None:
    """解析换手率：带 % 直接除 100，不带 % 且大于 1 视为百分数（东财导出多为 5.32）。"""
    if text is None:
        return None
    raw = _NUM_CLEAN.sub("", str(text).strip())
    if not raw or raw in {"-", "--", "—"}:
        return None
    has_percent = raw.endswith("%") or raw.endswith("％")
    value = _parse_number(raw)
    if value is None:
        return None
    if has_percent:
        return value
    return value / 100 if value > 1 else value


def _parse_date(text: str | None) -> date | None:
    """解析常见日期写法。"""
    if text is None:
        return None
    raw = str(text).strip()
    if not raw:
        return None
    raw = raw.replace("年", "-").replace("月", "-").replace("日", "").replace("/", "-")
    raw = raw.split(" ")[0]
    digits = raw.replace("-", "").replace(".", "")
    if digits.isdigit():
        if len(digits) == 8:
            return datetime.strptime(digits, "%Y%m%d").date()
        if len(digits) == 14:
            return datetime.strptime(digits, "%Y%m%d%H%M%S").date()
    match = _DATE_YMD.match(raw)
    if match:
        year, month, day = (int(g) for g in match.groups())
        return date(year, month, day)
    return None


def _normalize_code(text: str) -> str:
    """去掉 .SH/.SZ 后缀，补齐 6 位。"""
    code = str(text).strip().split(".")[0].split(" ")[0]
    if code.isdigit():
        return code.zfill(6)
    return code


def load_bars(path: str | Path, *, amount_unit: str = "yuan") -> list[Bar]:
    """读一个导出文件，返回按文件顺序排列的原始日线。

    amount_unit: "yuan" | "wan"，成交额列没写单位时用它兜底。
    """
    text = _read_text(path)
    if not text.strip():
        raise ValueError(f"文件是空的：{path}")

    delimiter = _sniff_delimiter(text)
    reader = csv.DictReader(io.StringIO(text), delimiter=delimiter)
    fieldnames = reader.fieldnames or []
    mapping = _map_columns(fieldnames)

    missing = [c for c in REQUIRED if c not in mapping]
    if missing:
        hint = {
            "turnover": "缺少换手率列；东财/同花顺导出时请勾选换手率",
            "amount": "缺少成交额列",
            "prev_close": "缺少昨收列（可自动用前一日收盘推算，不算缺列）",
        }
        detail = "；".join(hint.get(c, f"缺少 {c} 列") for c in missing)
        raise ValueError(f"CSV 表头缺字段（{detail}）。现有表头：{fieldnames}")

    amount_scale = _header_unit_scale(mapping["amount"]) or (
        1e4 if amount_unit == "wan" else 1.0
    )

    bars: list[Bar] = []
    for raw in reader:
        code_text = raw.get(mapping["code"]) or ""
        day = _parse_date(raw.get(mapping["date"]))
        if not code_text.strip() or day is None:
            continue
        close = _parse_number(raw.get(mapping["close"]))
        if close is None:
            continue
        open_ = _parse_number(raw.get(mapping["open"]))
        high = _parse_number(raw.get(mapping["high"]))
        low = _parse_number(raw.get(mapping["low"]))
        volume = _parse_number(raw.get(mapping["volume"]))
        amount = _parse_number(raw.get(mapping["amount"]))
        turnover = _parse_ratio(raw.get(mapping["turnover"]))
        prev_close = None
        if "prev_close" in mapping:
            prev_close = _parse_number(raw.get(mapping["prev_close"]))
        if None in (open_, high, low, volume, amount, turnover):
            continue
        bars.append(
            Bar(
                code=_normalize_code(code_text),
                name=str(raw.get(mapping.get("name", ""), "") or "").strip(),
                day=day,
                open=float(open_),
                high=float(high),
                low=float(low),
                close=float(close),
                volume=float(volume),
                amount=float(amount) * amount_scale,
                turnover=float(turnover),
                prev_close=prev_close,
            )
        )
    if not bars:
        raise ValueError(f"没有读到有效数据行：{path}")
    return bars


def build_series(bars: list[Bar], *, min_history: int = 5) -> dict[str, list[Snapshot]]:
    """按股票聚合，算出昨收与近 5 日均量。

    前 min_history 个交易日数据不足，直接丢掉（量比算不准，不参与筛选）。
    同一天出现重复行时保留最后一条。
    """
    grouped: dict[str, dict[date, Bar]] = {}
    for bar in bars:
        grouped.setdefault(bar.code, {})[bar.day] = bar

    series: dict[str, list[Snapshot]] = {}
    for code, by_day in grouped.items():
        rows = [by_day[d] for d in sorted(by_day)]
        snapshots: list[Snapshot] = []
        for idx, bar in enumerate(rows):
            if idx < min_history:
                continue
            prev_close = bar.prev_close or rows[idx - 1].close
            if not prev_close:
                continue
            window = rows[max(0, idx - 5) : idx]
            avg_volume = sum(b.volume for b in window) / len(window) if window else 0.0
            snapshots.append(
                Snapshot(
                    code=code,
                    name=bar.name or rows[-1].name,
                    day=bar.day,
                    open=bar.open,
                    high=bar.high,
                    low=bar.low,
                    close=bar.close,
                    prev_close=prev_close,
                    volume=bar.volume,
                    avg_volume5=avg_volume,
                    amount=bar.amount,
                    turnover=bar.turnover,
                )
            )
        if snapshots:
            series[code] = snapshots
    return series


def trading_days(series: dict[str, list[Snapshot]]) -> list[date]:
    """所有出现过的交易日，升序。"""
    return sorted({snap.day for rows in series.values() for snap in rows})
