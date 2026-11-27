import os, sys; sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import numpy as np, pandas as pd
from decimal import Decimal
from fxtrade.data.csv_feed import CSVFeed
from fxtrade.backtest import Backtester
from fxtrade.risk import RiskManager
from fxtrade.config import RiskConfig
from fxtrade.strategies import build_strategy
from fxtrade.indicators import ADX
H1_CSV = os.environ.get("FXTRADE_H1_CSV", os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "data", "USDJPY_H1.csv"))
candles = list(CSVFeed(H1_CSV).candles())
ts = pd.DatetimeIndex([c.timestamp for c in candles])
PP = {"entry_drop_pct":0.5,"take_profit_pct":1.0,"stop_loss_pct":2.0,"trailing_enabled":False}
MA = {"fast_period":20,"slow_period":50,"ma_type":"ema","allow_short":True,"stop_loss_pct":1.0,"take_profit_pct":0.0,"trailing_enabled":False}
SPECS = {"逆張り": ("price_percent", PP), "順張り": ("ma_cross", MA),
         "自動切替": ("regime", {"adx_period":14,"adx_threshold":25,"trend":{"name":"ma_cross","params":MA},"ranging":{"name":"price_percent","params":PP}})}
def run(name, params, spread=0.5):
    bt = Backtester("USD_JPY", build_strategy(name, params), RiskManager(RiskConfig(risk_per_trade_pct=Decimal("1"), max_units=Decimal("100000000"))),
                    initial_cash=1_000_000, spread_pips=spread)
    return bt.run(candles)
# 各足のADX（その足を含む時点の値）と、200本移動平均に対する位置、値動きの大きさ(ATR%)
adx = ADX(14); adx_v = []
for c in candles: adx_v.append(adx.update(c.high, c.low, c.close))
close = pd.Series([float(c.close) for c in candles], index=ts)
hl = pd.Series([float(c.high - c.low) for c in candles], index=ts)
feat = pd.DataFrame({"adx": [float(v) if v is not None else np.nan for v in adx_v],
                     "trend": np.where(close > close.rolling(200).mean(), "上昇(200本平均より上)", "下降(200本平均より下)"),
                     "atrpct": (hl.rolling(24).mean() / close * 100)}, index=ts)
feat["vol"] = pd.qcut(feat.atrpct, 3, labels=["値動き小", "値動き中", "値動き大"])
feat = feat.shift(1)   # エントリーの判断に使えるのは1本前までの情報
def yearly(res):
    eq = pd.Series([float(e) for e in res.equity_curve], index=ts)
    ye = eq.groupby(eq.index.year).last(); prev = ye.shift(1).fillna(1_000_000)
    return (ye / prev - 1) * 100
results = {k: run(*v) for k, v in SPECS.items()}
print("=== 年ごとの損益(%)  ※1トレードのリスク1%・スプレッド0.5pips")
yt = pd.DataFrame({k: yearly(r) for k, r in results.items()}).round(1)
print(yt.T.to_string())
print("\n  プラスの年数:", {k: f"{(yt[k]>0).sum()}/{len(yt)}" for k in yt})
print("  年ごとの損益の相関（逆張り×順張り）: %.2f" % yt["逆張り"].corr(yt["順張り"]))
yt.to_csv("yearly.csv")
print("\n=== 相場の状態ごとの成績（エントリー時点の状態で分類, PF=総利益÷総損失, 1より大=プラス）")
def table(res, label):
    tr = pd.DataFrame([{"t": pd.Timestamp(t.opened_at), "pnl": float(t.pnl), "side": t.side.value} for t in res.trades])
    tr = tr.join(feat, on="t")
    tr["ADX"] = np.where(tr.adx >= 25, "ADX25以上(トレンド)", "ADX25未満(レンジ)")
    out = []
    for col in ("ADX", "trend", "vol"):
        for k, g in tr.groupby(col, observed=True):
            gp, gl = g.pnl[g.pnl > 0].sum(), -g.pnl[g.pnl < 0].sum()
            out.append((label, col, k, len(g), round(g.pnl.sum() / 1e4, 1), round(gp / gl if gl else np.nan, 2), round((g.pnl > 0).mean() * 100, 1)))
    return out
rows = []
for k in ("逆張り", "順張り"): rows += table(results[k], k)
df = pd.DataFrame(rows, columns=["ロジック", "分け方", "状態", "取引数", "損益(初期資金比%)", "PF", "勝率%"])
pd.set_option("display.width", 200); print(df.drop(columns="分け方").to_string(index=False))
