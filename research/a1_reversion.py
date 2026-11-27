import numpy as np, pandas as pd
from common import m1_with_jst, bars, tstat, IS_END
m = m1_with_jst()

def vr_table(close: pd.Series, qs, label):
    """分散比 VR(q) = q期間リターンの分散 / (q × 1期間リターンの分散)。
    1より小さい=戻りやすい(逆張り向き)、1より大きい=続きやすい(順張り向き)。重なりなしの区間で計算。"""
    r = np.log(close).diff().dropna()
    out = {}
    for q in qs:
        n = len(r) // q
        rq = r.values[: n * q].reshape(n, q).sum(axis=1)
        vr = rq.var(ddof=1) / (q * r.var(ddof=1))
        se = np.sqrt(2 * (q - 1) / (n * q))   # 独立なら VR-1 の標準誤差(近似)
        out[q] = (vr, (vr - 1) / se)
    return out

print("=== (a) 値動きの「戻りやすさ／続きやすさ」（分散比 VR。1未満=戻りやすい、1超=続きやすい）")
d1 = bars(m, "D"); h1 = bars(m, "1h")
for name, s, qs, unit in (("1時間足", h1.c, [4, 24, 120], "時間"), ("日足", d1.c, [5, 20, 60], "日")):
    for per, sub in (("2000-15", s[s.index < IS_END]), ("2016-26", s[s.index >= IS_END])):
        t = vr_table(sub, qs, name)
        print(f"  {name} {per}: " + "  ".join(f"{q}{unit}: {v:.3f}(z={z:+.1f})" for q, (v, z) in t.items()))

print("\n=== (b) 大きく動いた直後、その後どう動いたか（1時間足・重なりなし）")
c = h1.c.values; ts = h1.index
logc = np.log(c)
def event_study(L, X, H, sign):
    past = np.full(len(c), np.nan); past[L:] = logc[L:] - logc[:-L]
    fwd = np.full(len(c), np.nan); fwd[:-H] = logc[H:] - logc[:-H]
    hit = (past <= -X / 100) if sign < 0 else (past >= X / 100)
    res = {"IS": [], "OOS": []}; last = -10**9
    for i in np.flatnonzero(hit):
        if i - last < H or np.isnan(fwd[i]): continue
        last = i; res["IS" if ts[i] < IS_END else "OOS"].append(fwd[i] * 1e4)   # bp(0.01%)
    return res
rows = []
for L, X in ((4, 0.5), (24, 1.0), (24, 2.0), (120, 3.0)):
    for sign in (-1, 1):
        for H in (4, 24, 120):
            r = event_study(L, X, H, sign)
            rows.append((f"{L}時間で{'-' if sign<0 else '+'}{X}%", f"{H}時間後", len(r["IS"]), np.mean(r["IS"]), tstat(r["IS"]),
                         len(r["OOS"]), np.mean(r["OOS"]) if r["OOS"] else np.nan, tstat(r["OOS"])))
df = pd.DataFrame(rows, columns=["きっかけ", "見る先", "件数(前半)", "平均(前半)bp", "t(前半)", "件数(後半)", "平均(後半)bp", "t(後半)"])
pd.set_option("display.width", 200); print(df.round(1).to_string(index=False))

print("\n=== (c) 逆張りEAのルールの勝率 vs 偶然の場合の理論値（1分足で厳密に判定）")
# 偶然(値動きが完全にランダム)なら「+a%に先に届く確率」= b/(a+b)。+1%/-2% なら 2/3 = 66.7%
hi = m.h.values; lo = m.l.values; cl = m.c.values; t1 = m.index
roll_max = pd.Series(cl).rolling(24 * 60, min_periods=60).max().values   # 直近24時間の最高値
def first_passage(i, tp, sl, max_bars=60 * 24 * 60):
    p = cl[i]; up = p * (1 + tp); dn = p * (1 - sl)
    j_end = min(len(cl), i + 1 + max_bars)
    h = hi[i + 1:j_end] >= up; l = lo[i + 1:j_end] <= dn
    ih = np.argmax(h) if h.any() else 10**9; il = np.argmax(l) if l.any() else 10**9
    if ih == il == 10**9: return None, None
    if il <= ih: return 0, i + 1 + il   # 同じ足で両方なら損切りを先とみなす
    return 1, i + 1 + ih
def run(entries):
    out = {"IS": [], "OOS": []}; nxt = 0
    for i in entries:
        if i < nxt: continue
        w, j = first_passage(i, 0.01, 0.02)
        if w is None: continue
        out["IS" if t1[i] < IS_END else "OOS"].append(w); nxt = j + 1
    return out
drop = (cl <= roll_max * (1 - 0.005))
sig = np.flatnonzero(drop & np.r_[False, ~drop[:-1]])   # 0.5%下げに「なった瞬間」
rng = np.random.default_rng(0)
rand = np.sort(rng.choice(np.arange(24 * 60, len(cl) - 1), size=len(sig) * 3, replace=False))
for label, ent in (("EAのルール(24時間高値から-0.5%で買い)", sig), ("ランダムな時刻に買い(比較用)", rand)):
    r = run(ent)
    for per in ("IS", "OOS"):
        w = np.array(r[per]); p = w.mean(); se = np.sqrt(p * (1 - p) / len(w))
        print(f"  {label} {'2000-15' if per=='IS' else '2016-26'}: 勝率 {p*100:.1f}% ±{1.96*se*100:.1f} (n={len(w)})  理論値 66.7%")
