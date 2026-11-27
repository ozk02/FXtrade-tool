import numpy as np, pandas as pd
exec(open("a3_regime.py").read().split("# 各足のADX")[0])
for k in ("逆張り", "順張り", "自動切替"):
    r = run(*SPECS[k])
    tr = pd.DataFrame([{"side": t.side.value, "days": (pd.Timestamp(t.closed_at) - pd.Timestamp(t.opened_at)).total_seconds() / 86400,
                        "units": float(t.units), "price": float(t.entry_price), "year": pd.Timestamp(t.opened_at).year, "pnl": float(t.pnl)} for t in r.trades])
    print(f"{k}: 平均保有 {tr.days.mean():.1f}日（中央値 {tr.days.median():.1f}日）  買い{(tr.side=='BUY').sum()}回 / 売り{(tr.side=='SELL').sum()}回")
    # スワップの概算: 日米の金利差 年率 d% として、買いは受け取り・売りは支払い（業者の取り分は無視した楽観的な概算）
    for label, yrs, diff in (("2022-26(金利差 約4.5%)", range(2022, 2027), 4.5), ("2009-21(金利差 約1%)", range(2009, 2022), 1.0)):
        sub = tr[tr.year.isin(yrs)]
        if sub.empty: continue
        swap = (np.where(sub.side == "BUY", 1, -1) * sub.units * sub.price * diff / 100 / 365 * sub.days).sum()
        print(f"   {label}: スワップ合計 約{swap/1e4:+.1f}%（初期資金比） / 同期間の売買損益 {sub.pnl.sum()/1e4:+.1f}%")
