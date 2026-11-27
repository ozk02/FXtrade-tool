"""ダウンロードしたヒストリカルデータを1本のCSVにまとめる。

HistData.com などで年ごと・月ごとに配られている1分足のファイル（zipのままでよい）を
まとめて読み、時刻順に並べ、重複を除いて、MT4 で読み込める1本のCSVにする。

読める形式（1行目で自動判別。ヘッダ行や読めない行は数えて飛ばす）:
  * MetaTrader形式   2000.05.30,17:27,105.23,105.24,105.22,105.23,0
  * HistData ASCII形式 20000530 172700;105.23;105.24;105.22;105.23;0
  * このツールの形式   2000-05-30T17:27:00,105.23,105.24,105.22,105.23,0

zip の中は .csv だけを読む（HistData の zip に入っている .txt は欠損レポートでデータではない）。

メモリを食わないよう、まず各ファイルの先頭時刻だけを調べて順番を決め、次にファイルを
1つずつ読んで並べて書き出す（メモリに載るのは常に1ファイル分）。年ごとのファイル同士が
重なっていても、すでに書いた時刻以前の行は捨てるので二重にはならない。
"""

from __future__ import annotations

import io
import os
import re
import zipfile
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Callable, Iterable, Iterator, List, Optional, TextIO, Tuple

# (時刻キー YYYYMMDDHHMM, open, high, low, close, volume)
Row = Tuple[int, str, str, str, str, str]

_MT4 = re.compile(r"^(\d{4})\.(\d{2})\.(\d{2}),(\d{1,2}):(\d{2}),([^,]+),([^,]+),([^,]+),([^,]+)(?:,([^,]*))?")
_HISTDATA_ASCII = re.compile(r"^(\d{4})(\d{2})(\d{2}) (\d{2})(\d{2})\d{2};([^;]+);([^;]+);([^;]+);([^;]+)(?:;([^;]*))?")
_ISO = re.compile(r"^(\d{4})-(\d{2})-(\d{2})[T ](\d{2}):(\d{2})(?::\d{2})?,([^,]+),([^,]+),([^,]+),([^,]+)(?:,([^,]*))?")
_PATTERNS = (_MT4, _HISTDATA_ASCII, _ISO)


@dataclass
class MergeStats:
    sources: int = 0
    rows_in: int = 0
    rows_out: int = 0
    skipped: int = 0        # 読めない行・値がおかしい行
    duplicates: int = 0     # 重なっていて捨てた行
    first: Optional[str] = None
    last: Optional[str] = None
    notes: List[str] = field(default_factory=list)


def _parse_line(line: str) -> Optional[Row]:
    line = line.strip()
    if not line:
        return None
    for pat in _PATTERNS:
        m = pat.match(line)
        if not m:
            continue
        y, mo, d, hh, mi = (int(x) for x in m.group(1, 2, 3, 4, 5))
        o, h, l, c = (x.strip() for x in m.group(6, 7, 8, 9))
        v = (m.group(10) or "0").strip() or "0"
        try:
            fo, fh, fl, fc = float(o), float(h), float(l), float(c)
            float(v)
        except ValueError:
            return None
        if fh < max(fo, fc) or fl > min(fo, fc) or fl <= 0:
            return None   # 高値/安値が始値・終値と矛盾する行は捨てる
        if not (1 <= mo <= 12 and 1 <= d <= 31 and hh <= 23 and mi <= 59):
            return None
        return (((y * 100 + mo) * 100 + d) * 100 + hh) * 100 + mi, o, h, l, c, v
    return None


def _iter_sources(paths: Iterable[str]) -> Iterator[Tuple[str, Callable[[], TextIO]]]:
    """ファイル/フォルダ/zip を、(表示名, 開く関数) の列にする。

    中身はまだ読まない。必要になった時に1つずつ開くため（全年分を一度にメモリに載せない）。
    """
    expanded: List[str] = []
    for p in paths:
        if os.path.isdir(p):
            for name in sorted(os.listdir(p)):
                full = os.path.join(p, name)
                if os.path.isfile(full) and name.lower().endswith((".zip", ".csv")):
                    expanded.append(full)
        else:
            expanded.append(p)
    for path in expanded:
        if path.lower().endswith(".zip"):
            with zipfile.ZipFile(path) as zf:
                members = [m for m in sorted(zf.namelist()) if m.lower().endswith(".csv")]
            for member in members:
                def opener(path=path, member=member) -> TextIO:
                    zf = zipfile.ZipFile(path)
                    return io.TextIOWrapper(zf.open(member), encoding="utf-8-sig", errors="replace")
                yield f"{os.path.basename(path)}:{member}", opener
        else:
            yield os.path.basename(path), (lambda path=path: open(path, "r", encoding="utf-8-sig", errors="replace"))


def _read_rows(opener: Callable[[], TextIO], shift_hours: int, stats: Optional["MergeStats"]) -> List[Row]:
    rows: List[Row] = []
    with opener() as stream:
        for line in stream:
            if stats is not None:
                stats.rows_in += 1
            r = _parse_line(line)
            if r is None:
                if stats is not None:
                    stats.skipped += 1
                continue
            if shift_hours:
                r = (_shift_key(r[0], shift_hours),) + r[1:]
            rows.append(r)
    return rows


def _shift_key(key: int, hours: int) -> int:
    if not hours:
        return key
    dt = datetime.strptime(str(key), "%Y%m%d%H%M") + timedelta(hours=hours)
    return int(dt.strftime("%Y%m%d%H%M"))


def _fmt_key(key: int) -> Tuple[str, str]:
    s = str(key)
    return f"{s[0:4]}.{s[4:6]}.{s[6:8]}", f"{s[8:10]}:{s[10:12]}"


class _H1Writer:
    """1分足を順に受け取り、1時間足に集計して書き出す。"""

    def __init__(self, out: TextIO):
        self.out = out
        self.bucket: Optional[int] = None
        self.o = self.h = self.l = self.c = None
        self.v = 0.0
        self.count = 0

    def add(self, row: Row) -> None:
        key, o, h, l, c, v = row
        bucket = key // 100   # YYYYMMDDHH
        if bucket != self.bucket:
            self.flush()
            self.bucket, self.o, self.h, self.l, self.c, self.v = bucket, o, h, l, c, float(v)
            return
        if float(h) > float(self.h):
            self.h = h
        if float(l) < float(self.l):
            self.l = l
        self.c = c
        self.v += float(v)

    def flush(self) -> None:
        if self.bucket is None:
            return
        date, time = _fmt_key(self.bucket * 100)
        vol = int(self.v) if self.v == int(self.v) else self.v
        self.out.write(f"{date},{time},{self.o},{self.h},{self.l},{self.c},{vol}\n")
        self.count += 1
        self.bucket = None


def merge_files(paths: Iterable[str], out_path: str, shift_hours: int = 0,
                h1_out_path: Optional[str] = None, progress=None) -> MergeStats:
    """paths のデータを時刻順に1本へまとめ、MetaTrader形式(1分足)で out_path に書く。

    shift_hours: 時刻を何時間ずらすか（HistData はNY時間(夏時間あり)。+7 で多くのMT4業者と同じ 冬GMT+2/夏GMT+3）
    h1_out_path: 指定すると、同じデータを1時間足に集計したCSVも書く（このツールのデモ画面用）
    """
    stats = MergeStats()
    # 1回目: 各ソースの先頭時刻だけを調べる（行は捨てる）。年ごとのファイルを時刻順に並べるため。
    order: List[Tuple[int, str, Callable[[], TextIO]]] = []
    for name, opener in _iter_sources(paths):
        stats.sources += 1
        first = None
        with opener() as stream:
            for line in stream:
                r = _parse_line(line)
                if r is not None and (first is None or r[0] < first):
                    first = r[0]
        if first is None:
            stats.notes.append(f"{name}: 読めるデータがありませんでした")
            continue
        order.append((_shift_key(first, shift_hours), name, opener))
    order.sort(key=lambda x: x[0])

    os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
    last_key = -1
    h1_file = open(h1_out_path, "w", encoding="utf-8", newline="\n") if h1_out_path else None
    h1 = _H1Writer(h1_file) if h1_file else None
    try:
        with open(out_path, "w", encoding="utf-8", newline="\n") as out:
            for _, name, opener in order:
                # 2回目: 1ソースずつ読み、並べて書き、すぐ捨てる（メモリには常に1ソース分だけ）。
                rows = _read_rows(opener, shift_hours, stats)
                rows.sort(key=lambda x: x[0])
                if progress:
                    progress(f"書き出し {name}: {len(rows):,}行")
                for r in rows:
                    if r[0] <= last_key:
                        stats.duplicates += 1
                        continue
                    date, time = _fmt_key(r[0])
                    out.write(f"{date},{time},{r[1]},{r[2]},{r[3]},{r[4]},{r[5]}\n")
                    if h1:
                        h1.add(r)
                    last_key = r[0]
                    stats.rows_out += 1
                    if stats.first is None:
                        stats.first = f"{date} {time}"
                    stats.last = f"{date} {time}"
                del rows
    finally:
        if h1:
            h1.flush()
        if h1_file:
            h1_file.close()
    return stats
