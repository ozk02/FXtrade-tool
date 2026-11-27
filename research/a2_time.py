import numpy as np, pandas as pd
from common import m1_with_jst, tstat, IS_END
m = m1_with_jst()
j = m.set_index("jst")
PIP = 0.01

# --- 日本時間の1時間ごと: 値動きの大きさと、上げ下げの平均 ---
h = j.resample("1h", label="left", closed="left").agg({"o": "first", "c": "last", "h": "max", "l": "min"}).dropna()
h = h[h.index.dayofweek < 5]
h["ret_pips"] = (h.c - h.o) / PIP
h["range_pips"] = (h.h - h.l) / PIP
h["per"] = np.where(h.index < IS_END, "2000-15", "2016-26")
rows = []
for hr in range(24):
    s = h[h.index.hour == hr]; row = {"日本時間": f"{hr:02d}時"}
    for per in ("2000-15", "2016-26"):
        x = s[s.per == per]
        row[f"値幅pips({per})"] = x.range_pips.median()
        row[f"平均変化pips({per})"] = x.ret_pips.mean()
        row[f"t({per})"] = tstat(x.ret_pips)
    rows.append(row)
tod = pd.DataFrame(rows)
pd.set_option("display.width", 220)
print("=== 日本時間の時間帯ごと（平日）: 値幅の中央値 / 平均の上げ下げ / t値(|t|>2で偶然とは言いにくい)")
print(tod.round(2).to_string(index=False))
tod.to_csv("tod.csv", index=False)

# --- 曜日 (日足: NY17時区切り。日本時間で翌朝7時/6時まで) ---
d = m.resample("D").agg({"o": "first", "c": "last"}).dropna()
d["ret_pips"] = (d.c - d.o) / PIP
print("\n=== 曜日ごとの1日の平均変化(pips)とt値  ※曜日はNY基準(日本時間の翌朝まで)")
names = ["月", "火", "水", "木", "金"]
for per, sub in (("2000-15", d[d.index < IS_END]), ("2016-26", d[d.index >= IS_END])):
    print("  " + per + ": " + "  ".join(f"{names[k]} {sub[sub.index.dayofweek==k].ret_pips.mean():+.1f}(t={tstat(sub[sub.index.dayofweek==k].ret_pips):+.1f})" for k in range(5)))

# --- 仲値(9:55)とごとうび ---
def price_at(day_index, hh, mm):
    """各日の日本時間 hh:mm 時点の価格（その分の足の始値）。無ければ NaN。"""
    key = day_index + pd.Timedelta(hours=hh, minutes=mm)
    return j.o.reindex(key).values
days = pd.DatetimeIndex(sorted(set(j.index.normalize())))
days = days[days.dayofweek < 5]
p0900 = price_at(days, 9, 0); p0955 = price_at(days, 9, 55); p1030 = price_at(days, 10, 30); p0800 = price_at(days, 8, 0)
def is_gotobi(ts):
    last = (ts + pd.offsets.MonthEnd(0)).day
    targets = []
    for dd in (5, 10, 15, 20, 25, last):
        t = pd.Timestamp(ts.year, ts.month, min(dd, last))
        while t.dayofweek >= 5: t -= pd.Timedelta(days=1)   # 土日なら前の金曜
        targets.append(t)
    return ts in targets
gb = np.array([is_gotobi(t) for t in days])
fx = pd.DataFrame({"gotobi": gb, "pre": (p0955 - p0900) / PIP, "pre8": (p0955 - p0800) / PIP, "post": (p1030 - p0955) / PIP}, index=days)
print("\n=== 東京仲値: 9:00→9:55 の変化 と 9:55→10:30 の変化（pips）  ※ごとうび=5,10,15,20,25日と月末(土日なら前の金曜)")
for per, sub in (("2000-15", fx[fx.index < IS_END]), ("2016-26", fx[fx.index >= IS_END])):
    for g, name in ((True, "ごとうび"), (False, "それ以外")):
        x = sub[sub.gotobi == g]
        print(f"  {per} {name:<5} n={len(x.pre.dropna()):>4}  9:00→9:55 平均{x.pre.mean():+.2f} (t={tstat(x.pre):+.1f}, 上昇{(x.pre>0).mean()*100:.0f}%)"
              f"   9:55→10:30 平均{x.post.mean():+.2f} (t={tstat(x.post):+.1f})")
print("\n  ごとうびの 9:00→9:55 を年ごとに（pips）:")
y = fx[fx.gotobi].groupby(fx[fx.gotobi].index.year).pre.agg(["mean", "count"])
print("  " + "  ".join(f"{yr}:{r['mean']:+.1f}" for yr, r in y.iterrows()))
fx.to_csv("fix.csv")
