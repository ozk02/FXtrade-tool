"""CSV からヒストリカルデータを読み込むフィード。

2つの形式を自動判別する。

1) ヘッダ行あり（このツールの標準）::

    timestamp,open,high,low,close,volume
    2024-01-01T00:00:00,148.10,148.30,148.00,148.25,1000

   timestamp は ISO 8601 など。volume 列は省略可能。

2) MT4 のヒストリーセンターから書き出したCSV（ヘッダ行なし）::

    2024.01.01,00:00,148.10,148.30,148.00,148.25,1000

   MT4 の [ツール]→[ヒストリーセンター]→[エクスポート] で作ったファイルをそのまま読める。
"""

from __future__ import annotations

import csv
import re
from datetime import datetime
from decimal import Decimal
from typing import Iterator, List

from ..models import Candle

_MT4_ROW = re.compile(r"^\d{4}\.\d{2}\.\d{2},\d{1,2}:\d{2}")


class CSVFeed:
    def __init__(self, path: str):
        self.path = path
        self._candles: List[Candle] = self._load()

    def _load(self) -> List[Candle]:
        # utf-8-sig: 先頭にBOMが付いていても読める（Windowsで保存したCSV対策）。
        with open(self.path, "r", encoding="utf-8-sig", newline="") as f:
            lines = [ln for ln in f.read().splitlines() if ln.strip()]
        if not lines:
            return []
        out = self._load_mt4(lines) if _MT4_ROW.match(lines[0].strip()) else self._load_standard(lines)
        out.sort(key=lambda c: c.timestamp)
        return out

    @staticmethod
    def _load_standard(lines: List[str]) -> List[Candle]:
        out: List[Candle] = []
        reader = csv.DictReader(lines)
        missing = {"timestamp", "open", "high", "low", "close"} - set(reader.fieldnames or [])
        if missing:
            raise ValueError(
                "CSVの1行目に列名 timestamp,open,high,low,close が必要です"
                f"（足りない列: {', '.join(sorted(missing))}）。"
            )
        for row in reader:
            out.append(
                Candle.from_row(
                    _parse_ts(row["timestamp"]),
                    row["open"], row["high"], row["low"], row["close"],
                    row.get("volume") or "0",
                )
            )
        return out

    @staticmethod
    def _load_mt4(lines: List[str]) -> List[Candle]:
        out: List[Candle] = []
        for n, line in enumerate(lines, 1):
            cols = [c.strip() for c in line.split(",")]
            if len(cols) < 6:
                raise ValueError(f"MT4形式のCSVとして読めません（{n}行目の列が足りません）。")
            ts = datetime.strptime(f"{cols[0]} {cols[1]}", "%Y.%m.%d %H:%M")
            vol = cols[6] if len(cols) > 6 and cols[6] else "0"
            out.append(Candle.from_row(ts, cols[2], cols[3], cols[4], cols[5], vol))
        return out

    def candles(self) -> Iterator[Candle]:
        return iter(self._candles)

    def __len__(self) -> int:
        return len(self._candles)


def _parse_ts(value: str) -> datetime:
    value = value.strip()
    # よくある形式を順に試す。
    for fmt in ("%Y-%m-%dT%H:%M:%S", "%Y-%m-%d %H:%M:%S", "%Y-%m-%d", "%Y/%m/%d %H:%M", "%Y/%m/%d"):
        try:
            return datetime.strptime(value, fmt)
        except ValueError:
            continue
    # ISO 8601 のフォールバック（タイムゾーン付きなど）。
    return datetime.fromisoformat(value)


def write_csv(path: str, candles: List[Candle]) -> None:
    """Candle のリストを CSV に書き出す（サンプルデータ生成用）。"""
    with open(path, "w", encoding="utf-8", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(["timestamp", "open", "high", "low", "close", "volume"])
        for c in candles:
            writer.writerow(
                [
                    c.timestamp.isoformat(),
                    c.open,
                    c.high,
                    c.low,
                    c.close,
                    c.volume,
                ]
            )
