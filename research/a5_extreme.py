import numpy as np, pandas as pd
from common import m1_with_jst, IS_END
m = m1_with_jst(); PIP = 0.01
idx = m.index; jst = pd.DatetimeIndex(m.jst.values)
o, h, l, c = (m[k].values for k in "ohlc")
dt = np.diff(idx.values).astype("timedelta64[s]").astype(np.int64)
# --- 1分間の急変（連続した足の中） ---
consec = np.r_[False, dt == 60]
move = np.full(len(c), np.nan); move[1:] = (c[1:] - c[:-1]) / c[:-1] * 100
rng = (h - l) / l * 100
print("=== 1分足1本の値幅が大きかった上位8回（日本時間）")
top = np.argsort(-rng)[:40]; seen = []
for i in top:
    if any(abs((jst[i] - s).total_seconds()) < 86400 for s in seen): continue
    seen.append(jst[i]); print(f"  {jst[i]:%Y-%m-%d %H:%M}  1分間で {rng[i]:.2f}% ({(h[i]-l[i])/PIP:.0f}pips)  {l[i]:.3f}〜{h[i]:.3f}")
    if len(seen) == 8: break
# --- 週末の窓（金曜の最後の値 → 月曜の最初の値） ---
wk = np.flatnonzero(dt > 36 * 3600) + 1
gaps = pd.Series((o[wk] - c[wk - 1]) / c[wk - 1] * 100, index=jst[wk])
print(f"\n=== 週末の窓  {len(gaps)}週")
for th in (0.2, 0.5, 1.0):
    print(f"  {th}%以上 開いた週: {(gaps.abs() >= th).sum()}回 ({(gaps.abs() >= th).mean()*100:.1f}%)")
print("  大きかった上位5回:", ", ".join(f"{t:%Y-%m-%d} {v:+.2f}%" for t, v in gaps.reindex(gaps.abs().sort_values(ascending=False).index).head(5).items()))
# --- 損切りの滑り: 逆張りEAのルールで入り、-2%の損切りが「どの価格で」約定したか ---
roll_max = pd.Series(c).rolling(24 * 60, min_periods=60).max().values
drop = c <= roll_max * 0.995
sig = np.flatnonzero(drop & np.r_[False, ~drop[:-1]])
slips = []; both = 0; n = 0; nxt = 0
for i in sig:
    if i < nxt: continue
    p = c[i]; up = p * 1.01; dn = p * 0.98; end = min(len(c), i + 1 + 60 * 24 * 90)
    hh = h[i+1:end] >= up; ll = l[i+1:end] <= dn
    ih = np.argmax(hh) if hh.any() else 10**9; il = np.argmax(ll) if ll.any() else 10**9
    if ih == il == 10**9: break
    n += 1; j = i + 1 + min(ih, il); nxt = j + 1
    if ih == il: both += 1
    if il <= ih:   # 損切り: その足の始値がすでに損切り価格より下なら、始値で約定（滑り）
        fill = min(o[j], dn); slips.append(((dn - fill) / PIP, (p - fill) / (p - dn), jst[j]))
s = pd.DataFrame(slips, columns=["slip_pips", "loss_x", "t"])
print(f"\n=== 逆張りEA(-0.5%で買い, +1%/-2%)の損切り {len(s)}回 のうち、損切り価格より不利に決まった回数")
print(f"  滑った回数: {(s.slip_pips > 0.05).sum()}回 ({(s.slip_pips > 0.05).mean()*100:.1f}%)  滑った時の平均 {s.slip_pips[s.slip_pips>0.05].mean():.1f}pips  最大 {s.slip_pips.max():.1f}pips")
print(f"  最悪の回: 想定損失の {s.loss_x.max():.2f}倍  ({s.loc[s.slip_pips.idxmax(),'t']:%Y-%m-%d %H:%M})")
print(f"  同じ1分の中で利確と損切りの両方に届いた回数: {both}/{n}（1時間足のバックテストでは判定があいまいになる回数の目安）")
# --- 2019-01-03 のフラッシュクラッシュの1分ごとの動き ---
w = (jst >= pd.Timestamp("2019-01-03 07:25")) & (jst <= pd.Timestamp("2019-01-03 07:50"))
seg = m[w]; segj = jst[w]
print("\n=== 2019年1月3日 朝の急落（日本時間, 1分足の安値）")
print("  " + "  ".join(f"{t:%H:%M} {lo_:.2f}" for t, lo_ in zip(segj[::3], seg.l.values[::3])))
