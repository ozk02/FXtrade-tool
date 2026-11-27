import numpy as np, pandas as pd
exec(open("a3_regime.py").read().split("# 各足のADX")[0])
rows = []; gross = {}
for k, spec in SPECS.items():
    for sp in (0.0, 0.2, 0.5, 1.0, 2.0):
        r = run(*spec, spread=sp)
        rows.append((k, sp, r.num_trades, round(float(r.total_return_pct), 1), round(float(r.profit_factor), 3)))
        if sp == 0.0:
            pips = [float((t.exit_price - t.entry_price) * t.side.sign) / 0.01 for t in r.trades]
            gross[k] = (np.mean(pips), np.median(pips), len(pips))
df = pd.DataFrame(rows, columns=["ロジック", "スプレッドpips", "取引数", "26年の損益%", "PF"])
print(df.pivot(index="ロジック", columns="スプレッドpips", values="26年の損益%").to_string())
print()
print(df.pivot(index="ロジック", columns="スプレッドpips", values="PF").to_string())
print("\nコストなしでの1回あたりの平均の取り分(pips)と、トントンになるスプレッド:")
for k, (mean, med, n) in gross.items():
    print(f"  {k}: 平均 {mean:+.2f}pips / 1回 (n={n})  → スプレッドがこれを超えると赤字")
