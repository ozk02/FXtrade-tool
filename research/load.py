import os, sys, time
import numpy as np, pandas as pd
HERE = os.path.dirname(os.path.abspath(__file__))
# 1分足CSVの場所（merge-data で作ったもの）。環境変数 FXTRADE_M1_CSV で変更できる
M1_CSV = os.environ.get("FXTRADE_M1_CSV", os.path.join(HERE, "..", "data", "USDJPY_M1.csv"))
CACHE = os.path.splitext(M1_CSV)[0] + ".parquet"   # 2回目以降の読み込みを速くするためのキャッシュ
def load_m1():
    if os.path.exists(CACHE):
        return pd.read_parquet(CACHE)
    t = time.time()
    df = pd.read_csv(M1_CSV, header=None, names=["d","t","o","h","l","c","v"],
                     dtype={"d":str,"t":str,"o":float,"h":float,"l":float,"c":float,"v":float})
    # ファイルの時刻は ニューヨーク時間(夏時間あり)+7時間 = 冬GMT+2/夏GMT+3。日本時間への変換は common.py。
    ts = pd.to_datetime(df["d"] + " " + df["t"], format="%Y.%m.%d %H:%M")
    out = pd.DataFrame({"o":df.o.values,"h":df.h.values,"l":df.l.values,"c":df.c.values}, index=pd.DatetimeIndex(ts.values, name="t_file"))
    out.to_parquet(CACHE)
    print(f"cached {len(out):,} rows in {time.time()-t:.0f}s", file=sys.stderr)
    return out
