import numpy as np, pandas as pd, matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib import font_manager
_have = {f.name for f in font_manager.fontManager.ttflist}
# 日本語フォントを、入っているものから選ぶ（Windows: Yu Gothic / MS Gothic, Mac: Hiragino, Linux: IPA / Noto）
plt.rcParams["font.family"] = next((f for f in ("Yu Gothic", "MS Gothic", "Hiragino Sans", "IPAGothic", "Noto Sans CJK JP") if f in _have), "sans-serif"); plt.rcParams["axes.unicode_minus"] = False
import os; os.makedirs("charts", exist_ok=True)
A, B = "#4C78A8", "#F58518"   # 前半 / 後半
def style(ax, title):
    ax.set_title(title, fontsize=12, loc="left"); ax.spines[["top", "right"]].set_visible(False); ax.grid(axis="y", alpha=.3)
# 1) 時間帯ごとの平均変化
t = pd.read_csv("tod.csv")
fig, ax = plt.subplots(figsize=(10, 3.8)); x = np.arange(24); w = .4
ax.bar(x - w/2, t["平均変化pips(2000-15)"], w, color=A, label="2000〜2015年")
ax.bar(x + w/2, t["平均変化pips(2016-26)"], w, color=B, label="2016〜2026年")
ax.axhline(0, color="#333", lw=.8); ax.set_xticks(x, [f"{h}" for h in range(24)]); ax.set_xlabel("日本時間（時）"); ax.set_ylabel("1時間の平均変化 (pips)")
ax.set_ylim(-0.95, 1.4)
ax.annotate("仲値の後は下がる", xy=(10.2, -0.66), xytext=(12.4, -0.86), arrowprops=dict(arrowstyle="->"), fontsize=9)
ax.annotate("NYの日付切り替え後", xy=(7.2, 1.16), xytext=(9.0, 1.2), arrowprops=dict(arrowstyle="->"), fontsize=9)
style(ax, "時間帯ごとの平均の値動き（平日）"); ax.legend(frameon=False, fontsize=9); fig.tight_layout(); fig.savefig("charts/1_time_of_day.png", dpi=150)
# 2) ごとうびの仲値後の下げ（年ごと）
fx = pd.read_csv("fix.csv", index_col=0, parse_dates=True)
g = fx[fx.gotobi].post.dropna(); by = g.groupby(g.index.year).mean()
fig, ax = plt.subplots(figsize=(10, 3.4))
ax.bar(by.index, by.values, color=[A if y < 2016 else B for y in by.index])
ax.axhline(0, color="#333", lw=.8); ax.set_ylabel("9:55→10:30 の平均 (pips)")
style(ax, "ごとうびの仲値（9:55）の後の値動き：27年中26年で下げ"); fig.tight_layout(); fig.savefig("charts/2_gotobi_fix.png", dpi=150)
# 3) 年ごとの損益
yt = pd.read_csv("yearly.csv", index_col=0)
fig, ax = plt.subplots(figsize=(10, 3.8)); x = np.arange(len(yt)); w = .27
for k, (col, cc) in enumerate((("逆張り", "#9D755D"), ("順張り", "#54A24B"), ("自動切替", "#B279A2"))):
    ax.bar(x + (k - 1) * w, yt[col], w, color=cc, label=col)
ax.axhline(0, color="#333", lw=.8); ax.set_xticks(x, yt.index, rotation=90, fontsize=8); ax.set_ylabel("年間損益 (%)")
style(ax, "年ごとの損益（1トレードのリスク1%・スプレッド0.5pips）"); ax.legend(frameon=False, fontsize=9, ncol=3); fig.tight_layout(); fig.savefig("charts/3_yearly.png", dpi=150)
# 4) 順張り × 値動きの大きさ
pf = pd.DataFrame({"2000〜2015年": [1.34, 0.97, 0.80], "2016〜2026年": [1.16, 1.60, 0.70]}, index=["値動き 小", "値動き 中", "値動き 大"])
fig, ax = plt.subplots(figsize=(6.5, 3.4)); x = np.arange(3); w = .38
ax.bar(x - w/2, pf.iloc[:, 0], w, color=A, label=pf.columns[0]); ax.bar(x + w/2, pf.iloc[:, 1], w, color=B, label=pf.columns[1])
ax.axhline(1, color="#c00", lw=1, ls="--"); ax.text(2.45, 1.02, "トントン(PF=1)", color="#c00", fontsize=8, ha="right")
ax.set_xticks(x, pf.index); ax.set_ylabel("プロフィットファクター")
style(ax, "順張りは値動きが大きい時期に負ける"); ax.legend(frameon=False, fontsize=9); fig.tight_layout(); fig.savefig("charts/4_trend_by_vol.png", dpi=150)
print("ok")
