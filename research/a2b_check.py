import numpy as np, pandas as pd
from common import m1_with_jst, tstat, IS_END
m = m1_with_jst(); PIP = 0.01
# (1) 7時台の上昇は「NY17時の日付切り替え直後」の見かけか？ → NYの切り替え(ファイル00:00)からの経過時間で並べ直す
f = m.resample("1h").agg({"o": "first", "c": "last"}).dropna()
f = f[f.index.dayofweek < 5]; f["ret"] = (f.c - f.o) / PIP
print("(1) NYの日付切り替え(=ファイル時刻0時。日本時間 冬7時/夏6時)からの経過時間ごとの平均変化(pips)")
for per, sub in (("2000-15", f[f.index < IS_END]), ("2016-26", f[f.index >= IS_END])):
    print("  " + per + ": " + "  ".join(f"{h}時間目 {sub[sub.index.hour==h].ret.mean():+.2f}(t={tstat(sub[sub.index.hour==h].ret):+.1f})" for h in range(0, 3)))
# 切り替え直後の15分を除くとどうなるか
j0 = m[(m.index.hour == 0)]
g = j0.groupby(j0.index.normalize())
first15 = g.apply(lambda x: x.c[x.index.minute < 15].iloc[-1] - x.o.iloc[0] if (x.index.minute < 15).any() else np.nan) / PIP
rest = g.apply(lambda x: x.c.iloc[-1] - x.o[x.index.minute >= 15].iloc[0] if (x.index.minute >= 15).any() else np.nan) / PIP
print(f"  切り替え後の最初の15分: 平均{first15.mean():+.2f}pips (t={tstat(first15):+.1f}) / 残り45分: 平均{rest.mean():+.2f}pips (t={tstat(rest):+.1f})")

# (2) 仲値後の下げ: 年ごとの安定性・外れ値の影響・コスト控除
fx = pd.read_csv("fix.csv", index_col=0, parse_dates=True)
print("\n(2) ごとうびの 9:55→10:30 の変化（pips）を年ごとに  ※マイナス=下げ")
g = fx[fx.gotobi].post.dropna()
by = g.groupby(g.index.year).agg(["mean", "median", "count"])
print("  " + "  ".join(f"{y}:{r['mean']:+.1f}" for y, r in by.iterrows()))
print(f"  マイナスの年: {(by['mean']<0).sum()}/{len(by)}年")
for per, sub in (("2000-15", g[g.index < IS_END]), ("2016-26", g[g.index >= IS_END])):
    lo, hi = sub.quantile([0.01, 0.99]); trimmed = sub[(sub > lo) & (sub < hi)]
    print(f"  {per}: 平均{sub.mean():+.2f} 中央値{sub.median():+.2f} 下げた日{(sub<0).mean()*100:.0f}%  上下1%の極端な日を除いた平均{trimmed.mean():+.2f}(t={tstat(trimmed):+.1f})  1回あたりのばらつき(標準偏差){sub.std():.1f}")
    for spread in (0.3, 0.5, 1.0):
        net = -sub - spread
        print(f"     9:55に売り→10:30に買い戻し スプレッド{spread}pips込み: 1回平均{net.mean():+.2f}pips, 1年あたり約{net.mean()*len(sub)/(sub.index.year.nunique()):+.0f}pips(1万通貨なら約{net.mean()*len(sub)/(sub.index.year.nunique())*100:+,.0f}円)")
# 窓の取り方を変えても残るか（9:55 起点、終わりを変える）
j = m.set_index("jst")
days = fx[fx.gotobi].index
p955 = j.o.reindex(days + pd.Timedelta(hours=9, minutes=55)).values
print("\n  終わりの時刻を変えた場合（ごとうび, 9:55起点, 平均pips / t値）:")
for end in ((10, 0), (10, 15), (10, 30), (11, 0), (12, 0)):
    pe = j.o.reindex(days + pd.Timedelta(hours=end[0], minutes=end[1])).values
    d = pd.Series((pe - p955) / PIP, index=days).dropna()
    a, b = d[d.index < IS_END], d[d.index >= IS_END]
    print(f"   〜{end[0]}:{end[1]:02d}  2000-15: {a.mean():+.2f}(t={tstat(a):+.1f})   2016-26: {b.mean():+.2f}(t={tstat(b):+.1f})")
