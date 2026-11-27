# USD/JPY 26年分の1分足の分析スクリプト

結果のまとめは [docs/analysis-usdjpy-2000-2026.md](../docs/analysis-usdjpy-2000-2026.md)。

このフォルダのスクリプトは分析専用で、ツール本体とは違い外部ライブラリが必要です。

```bash
pip install numpy pandas pyarrow matplotlib
```

`data/USDJPY_M1.csv` と `data/USDJPY_H1.csv`（`python -m fxtrade merge-data ... --shift-hours 7` で作ったもの）を
置いてから、このフォルダで実行します。場所を変えたい場合は環境変数 `FXTRADE_M1_CSV` / `FXTRADE_H1_CSV` で指定できます。

| スクリプト | 内容 |
|---|---|
| `a1_reversion.py` | 分析1: 下げた後・上げた後に何が起きるか（分散比、イベント分析、逆張りEAの勝率と理論値の比較） |
| `a2_time.py` / `a2b_check.py` | 分析2: 時間帯・曜日・東京仲値（ごとうび）の癖と、その検証 |
| `a3_regime.py` / `a3b_vol.py` | 分析3: ロジックの成績を年ごと・相場の状態ごとに分解 |
| `a4_cost.py` / `a4b_swap.py` | 分析4: スプレッドとスワップの影響 |
| `a5_extreme.py` | 分析5: 急変・週末の窓・損切りの滑り |
| `charts.py` | グラフ作成（`a2_time.py` と `a3_regime.py` の出力を使う） |

初回は1分足の読み込みに約20秒かかり、`data/USDJPY_M1.parquet` が作られます（2回目から高速）。
