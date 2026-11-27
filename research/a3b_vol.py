import numpy as np, pandas as pd
exec(open("a3_regime.py").read().split("# 各足のADX")[0])   # 同じ準備(データ・設定・run)を使う
IS_END = pd.Timestamp("2016-01-01")
close = pd.Series([float(c.close) for c in candles], index=ts)
hl = pd.Series([float(c.high - c.low) for c in candles], index=ts)
atrpct = (hl.rolling(24).mean() / close * 100).shift(1)
q1, q2 = atrpct[ts < IS_END].quantile([1/3, 2/3])          # 基準は前半だけで決める
print(f"値動きの区切り(前半で決定): 小 < {q1:.3f}% ≦ 中 < {q2:.3f}% ≦ 大  (24時間平均の1時間足の値幅÷価格)")
vol = pd.Series(np.where(atrpct < q1, "小", np.where(atrpct < q2, "中", "大")), index=ts)
res = run(*SPECS["順張り"])
tr = pd.DataFrame([{"t": pd.Timestamp(t.opened_at), "pnl": float(t.pnl)} for t in res.trades])
tr["vol"] = vol.reindex(tr.t).values; tr["per"] = np.where(tr.t < IS_END, "2000-15", "2016-26")
print("\n順張り: 値動きの大きさ別の成績")
for (per, v), g in tr.groupby(["per", "vol"]):
    gp, gl = g.pnl[g.pnl > 0].sum(), -g.pnl[g.pnl < 0].sum()
    print(f"  {per} 値動き{v}: 取引{len(g):>4}  PF {gp/gl:.2f}  損益 {g.pnl.sum()/1e4:+.1f}%")
share = tr.groupby("per").vol.value_counts(normalize=True).unstack().round(2)
print("\n取引のうち各区分の割合:\n", share.to_string())
