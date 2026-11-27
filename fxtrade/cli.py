"""コマンドラインインターフェース。

サブコマンド:
  gen-data   検証用の合成データ(CSV)を生成
  backtest   ヒストリカル/合成データで戦略をバックテスト
  paper      ペーパートレード(デモ)を実行
"""

from __future__ import annotations

import argparse
import logging
import os
import sys
from decimal import Decimal

from .backtest import Backtester
from .brokers import build_broker
from .config import Config
from .data.csv_feed import CSVFeed, write_csv
from .data.sample import generate_random_walk
from .engine import TradingEngine
from .risk import RiskManager
from .strategies import build_strategy


def _load_config(path: str | None) -> Config:
    if path:
        return Config.load(path)
    return Config()


def _candles_from_args(args):
    if getattr(args, "csv", None):
        return list(CSVFeed(args.csv).candles())
    return generate_random_walk(n=args.n, seed=args.seed)


def _warn_if_not_jpy_quoted(symbol: str) -> None:
    """損益は「値幅×通貨数」をそのまま口座通貨(円)として計算する。円建て以外は換算されない。"""
    if not symbol.upper().replace("/", "_").endswith("JPY"):
        print(
            f"注意: {symbol} は円建ての通貨ペアではありません。損益は決済通貨のまま計算され、"
            "円には換算されません（金額は参考になりません）。",
            file=sys.stderr,
        )


def _paper_cost_params(cfg: Config) -> dict:
    """設定ファイルの broker.params から、バックテストに使うスプレッド設定を取り出す。"""
    params = cfg.broker.params or {}
    out = {}
    if params.get("spread_pips") is not None:
        out["spread_pips"] = float(params["spread_pips"])
    if params.get("pip_size") is not None:
        out["pip_size"] = float(params["pip_size"])
    return out


def cmd_gen_data(args) -> int:
    candles = generate_random_walk(n=args.n, start_price=args.start_price, seed=args.seed)
    write_csv(args.out, candles)
    print(f"{len(candles)} 本のローソク足を生成しました -> {args.out}")
    return 0


def cmd_backtest(args) -> int:
    cfg = _load_config(args.config)
    if args.symbol:
        cfg.symbol = args.symbol
    strategy = build_strategy(cfg.strategy.name, cfg.strategy.params)
    risk = RiskManager(cfg.risk)
    candles = _candles_from_args(args)
    if not candles:
        print("データが空です。--csv か --n を確認してください。", file=sys.stderr)
        return 1

    _warn_if_not_jpy_quoted(cfg.symbol)
    bt = Backtester(
        symbol=cfg.symbol,
        strategy=strategy,
        risk=risk,
        initial_cash=cfg.initial_cash,
        **_paper_cost_params(cfg),   # 設定ファイルのスプレッドを反映する
    )
    result = bt.run(candles)
    print(f"=== バックテスト結果 [{cfg.symbol}] / {cfg.strategy.name} ===")
    print(result.summary())
    if args.show_trades:
        print("\n--- トレード明細 ---")
        for t in result.trades:
            print(
                f"{t.opened_at:%Y-%m-%d %H:%M} {t.side.value:4} "
                f"{t.units} {t.entry_price}->{t.exit_price} "
                f"pnl={t.pnl:.2f} ({t.return_pct:.2f}%) {t.reason}"
            )
    return 0


def cmd_paper(args) -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    cfg = _load_config(args.config)
    if args.symbol:
        cfg.symbol = args.symbol

    strategy = build_strategy(cfg.strategy.name, cfg.strategy.params)
    risk = RiskManager(cfg.risk)
    broker_params = dict(cfg.broker.params)
    broker_params.setdefault("initial_cash", cfg.initial_cash)
    broker = build_broker(cfg.broker.name, broker_params)

    # paper は過去データ/合成データを一気に流す検証用コマンドで、実際の相場は見ていない。
    # 実発注できるブローカーをここに繋ぐと、偽の相場をもとに本物の注文が出てしまうので止める。
    if cfg.broker.name.lower() != "paper" and not getattr(broker, "dry_run", False):
        print(
            "エラー: paper コマンドは検証用で、実際の相場ではなく過去データ/合成データを流します。\n"
            f"  ブローカー '{cfg.broker.name}' が実発注モード(dry_run: false)のため、実行を中止しました。\n"
            "  設定ファイルで dry_run: true にしてください。\n"
            "  （実際の相場を受け取って発注する機能は、Python側にはまだありません。実売買は MT4 のEAを使ってください）",
            file=sys.stderr,
        )
        return 1
    _warn_if_not_jpy_quoted(cfg.symbol)

    engine = TradingEngine(cfg.symbol, strategy, broker, risk)
    candles = _candles_from_args(args)
    engine.run(candles)

    last = candles[-1].close if candles else Decimal("0")
    print("\n=== ペーパートレード終了 ===")
    print(f"現金       : {broker.cash:,.2f}")
    print(f"有効証拠金 : {broker.equity({cfg.symbol: last}):,.2f}")
    open_pos = broker.get_position(cfg.symbol)
    if open_pos:
        print(f"建玉       : {open_pos.side.value} {open_pos.units} @ {open_pos.entry_price}")
    trades = getattr(broker, "trades", [])
    print(f"約定トレード数: {len(trades)}")
    return 0


def cmd_merge_data(args) -> int:
    from .data.merge import merge_files

    missing = [p for p in args.inputs if not os.path.exists(p)]
    if missing:
        print(f"エラー: 見つかりません: {', '.join(missing)}", file=sys.stderr)
        return 1
    stats = merge_files(args.inputs, args.out, shift_hours=args.shift_hours,
                        h1_out_path=args.h1_out, progress=print)
    print()
    print(f"まとめた本数 : {stats.rows_out:,} 本（1分足）")
    print(f"期間         : {stats.first} 〜 {stats.last}")
    print(f"重複で除外   : {stats.duplicates:,} 行 / 読めず除外: {stats.skipped:,} 行")
    for n in stats.notes:
        print(f"注意: {n}")
    print(f"書き出し先   : {args.out}")
    if args.h1_out:
        print(f"1時間足      : {args.h1_out}")
    return 0 if stats.rows_out else 1


def cmd_ui(args) -> int:
    from .webui import serve

    serve(host=args.host, port=args.port, open_browser=not args.no_browser)
    return 0


SNS_ENV = {
    "line": "FXTRADE_LINE_URL",
    "x": "FXTRADE_X_URL",
    "facebook": "FXTRADE_FACEBOOK_URL",
    "instagram": "FXTRADE_INSTAGRAM_URL",
}


def _collect_links(args) -> dict:
    """--line-url 等の引数を優先し、無ければ環境変数から公式SNSのURLを集める。"""
    return {key: (getattr(args, f"{key}_url", None) or os.environ.get(env, ""))
            for key, env in SNS_ENV.items()}


def _add_sns_args(parser) -> None:
    parser.add_argument("--line-url", dest="line_url", default=None, help="公式LINEのURL (https://lin.ee/... 等)")
    parser.add_argument("--x-url", dest="x_url", default=None, help="公式XのURL (https://x.com/...)")
    parser.add_argument("--facebook-url", dest="facebook_url", default=None, help="公式FacebookのURL")
    parser.add_argument("--instagram-url", dest="instagram_url", default=None, help="公式InstagramのURL")


def cmd_sns_links(args) -> int:
    """他のホームページに貼り付けるための、公式SNSボタンのHTMLを出力する。"""
    from .livesite import render_social_icons, render_social_links

    render = render_social_icons if args.style == "icons" else render_social_links
    try:
        html = render(_collect_links(args))
    except ValueError as exc:
        print(f"エラー: {exc}", file=sys.stderr)
        return 1
    if not html:
        print("エラー: SNSのURLが1つも指定されていません。--line-url などを指定してください。", file=sys.stderr)
        return 1
    if args.out:
        with open(args.out, "w", encoding="utf-8") as f:
            f.write(html + "\n")
        print(f"公式SNSボタンのHTMLを書き出しました -> {args.out}")
    else:
        print(html)
    return 0


def cmd_live(args) -> int:
    from .livesite import serve as serve_live

    token = args.token or os.environ.get("FXTRADE_LIVE_TOKEN", "")
    if not token:
        print(
            "エラー: 公開トークンが必要です。\n"
            "  例) python3 -m fxtrade live --token あなたの秘密の文字列\n"
            "  または環境変数 FXTRADE_LIVE_TOKEN に設定してください。",
            file=sys.stderr,
        )
        return 1
    try:
        serve_live(host=args.host, port=args.port, token=token, title=args.title,
                   links=_collect_links(args))
    except ValueError as exc:
        print(f"エラー: {exc}", file=sys.stderr)
        return 1
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="fxtrade", description="価格と％で売買するFX自動売買ツール")
    sub = p.add_subparsers(dest="command", required=True)

    g = sub.add_parser("gen-data", help="検証用の合成データ(CSV)を生成")
    g.add_argument("--out", default="data/sample.csv")
    g.add_argument("--n", type=int, default=500)
    g.add_argument("--start-price", dest="start_price", type=float, default=148.0)
    g.add_argument("--seed", type=int, default=42)
    g.set_defaults(func=cmd_gen_data)

    b = sub.add_parser("backtest", help="戦略をバックテスト")
    b.add_argument("--config", default=None, help="設定ファイル(.yaml/.json)")
    b.add_argument("--csv", default=None, help="ヒストリカルCSV。未指定なら合成データ")
    b.add_argument("--symbol", default=None)
    b.add_argument("--n", type=int, default=500, help="合成データの本数")
    b.add_argument("--seed", type=int, default=42)
    b.add_argument("--show-trades", action="store_true")
    b.set_defaults(func=cmd_backtest)

    pp = sub.add_parser("paper", help="ペーパートレード(デモ)を実行")
    pp.add_argument("--config", default=None)
    pp.add_argument("--csv", default=None)
    pp.add_argument("--symbol", default=None)
    pp.add_argument("--n", type=int, default=500)
    pp.add_argument("--seed", type=int, default=42)
    pp.set_defaults(func=cmd_paper)

    md = sub.add_parser("merge-data", help="ダウンロードした1分足ファイル(zip/csv)を1本のCSVにまとめる")
    md.add_argument("inputs", nargs="+", help="zip/csv ファイル、またはそれらを入れたフォルダ")
    md.add_argument("--out", default="data/USDJPY_M1.csv", help="書き出す1分足CSV (MT4形式)")
    md.add_argument("--h1-out", dest="h1_out", default=None, help="1時間足に集計したCSVも書く (デモ画面用)")
    md.add_argument("--shift-hours", dest="shift_hours", type=int, default=0,
                    help="時刻を何時間ずらすか (HistDataはNY時間。+7で冬GMT+2/夏GMT+3=多くのMT4業者と同じ)")
    md.set_defaults(func=cmd_merge_data)

    ui = sub.add_parser("ui", help="ブラウザで使うデモトレードUIを起動")
    ui.add_argument("--host", default="127.0.0.1")
    ui.add_argument("--port", type=int, default=8000)
    ui.add_argument("--no-browser", action="store_true", help="ブラウザを自動で開かない")
    ui.set_defaults(func=cmd_ui)

    lv = sub.add_parser("live", help="ライブ配信サイトを起動 (MT4のEAから状況を受信して公開)")
    lv.add_argument("--host", default="0.0.0.0")
    lv.add_argument("--port", type=int, default=8080)
    lv.add_argument("--token", default=None, help="EAからの送信を認証する秘密の文字列(必須)")
    lv.add_argument("--title", default="FX ライブ配信", help="ページのタイトル")
    _add_sns_args(lv)
    lv.set_defaults(func=cmd_live)

    sn = sub.add_parser("sns-links", help="公式SNSボタンのHTMLを出力 (他のホームページに貼り付け用)")
    _add_sns_args(sn)
    sn.add_argument("--out", default=None, help="書き出すファイル名 (省略時は画面に表示)")
    sn.add_argument("--style", choices=["buttons", "icons"], default="buttons",
                    help="buttons=文字入りボタン / icons=ロゴだけの丸アイコン(フッター向け)")
    sn.set_defaults(func=cmd_sns_links)

    return p


def main(argv=None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
