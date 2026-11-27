"""分析共通の部品。

データの時計: ファイル時刻 = ニューヨーク現地時刻(夏時間あり) + 7時間（= 冬GMT+2 / 夏GMT+3）。
日本時間 = ファイル時刻 + 7時間（冬） / + 6時間（米国夏時間中）。
"""
import numpy as np, pandas as pd
from load import load_m1

IS_END = pd.Timestamp("2016-01-01")   # これより前: 傾向を探す期間 / 以降: 確かめる期間

def us_dst_mask(ny_local: pd.DatetimeIndex) -> np.ndarray:
    m = np.zeros(len(ny_local), bool)
    for y in range(ny_local.year.min(), ny_local.year.max() + 1):
        if y < 2007:   # 2006年までは 4月第1日曜〜10月最終日曜
            s = pd.Timestamp(y, 4, 1); s += pd.Timedelta(days=(6 - s.dayofweek) % 7)
            e = pd.Timestamp(y, 10, 31); e -= pd.Timedelta(days=(e.dayofweek + 1) % 7)
        else:          # 2007年から 3月第2日曜〜11月第1日曜
            s = pd.Timestamp(y, 3, 8); s += pd.Timedelta(days=(6 - s.dayofweek) % 7)
            e = pd.Timestamp(y, 11, 1); e += pd.Timedelta(days=(6 - e.dayofweek) % 7)
        m |= (ny_local >= s + pd.Timedelta(hours=2)) & (ny_local < e + pd.Timedelta(hours=2))
    return m

def m1_with_jst():
    m = load_m1()
    ny = m.index - pd.Timedelta(hours=7)
    dst = us_dst_mask(ny)
    jst = m.index + pd.to_timedelta(np.where(dst, 6, 7), unit="h")
    m = m.copy(); m["jst"] = jst; m["dst"] = dst
    return m

def bars(m, rule, on="file"):
    """1分足から rule('1h','D' など)の足を作る。on='file' はファイル時刻(日足の区切り=NY17時)。"""
    s = m.set_index("jst") if on == "jst" else m
    g = s.resample(rule, label="left", closed="left")
    out = pd.DataFrame({"o": g.o.first(), "h": g.h.max(), "l": g.l.min(), "c": g.c.last()}).dropna()
    return out

def tstat(x):
    x = np.asarray(x, float); x = x[~np.isnan(x)]
    return (x.mean() / (x.std(ddof=1) / np.sqrt(len(x)))) if len(x) > 2 else np.nan

def split(df, col=None):
    idx = df.index if col is None else df[col]
    return df[idx < IS_END], df[idx >= IS_END]
