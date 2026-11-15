"""レビューで見つかった不具合の再発防止テスト。"""

import contextlib
import http.client
import io
import json
import os
import tempfile
import threading
import unittest
import urllib.request
from datetime import datetime, timedelta
from decimal import Decimal
from unittest import mock

from fxtrade.backtest import Backtester
from fxtrade.cli import main
from fxtrade.config import RiskConfig
from fxtrade.data.csv_feed import CSVFeed
from fxtrade.data.datasets import list_datasets, resolve_dataset
from fxtrade.livesite import make_server, validate_token
from fxtrade.livestore import normalize
from fxtrade.models import Candle, Position, Side
from fxtrade.risk import RiskManager
from fxtrade.strategies.base import SignalType, intrabar_exit
from fxtrade.strategies.ma_cross import MACrossStrategy
from fxtrade.strategies.price_percent import PricePercentStrategy
from fxtrade.strategies.regime import RegimeFilterStrategy
from fxtrade.webui import run_backtest

D = lambda x: Decimal(str(x))
T0 = datetime(2024, 1, 1)


def bar(o, h, l, c, i=0):
    return Candle(T0 + timedelta(hours=i), D(o), D(h), D(l), D(c))


def long_pos(entry, units=1000):
    return Position("USD_JPY", Side.BUY, D(units), D(entry), T0)


def short_pos(entry, units=1000):
    return Position("USD_JPY", Side.SELL, D(units), D(entry), T0)


def run_cli(argv):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = main(argv)
    return code, out.getvalue(), err.getvalue()


def write_json(obj):
    f = tempfile.NamedTemporaryFile("w", suffix=".json", delete=False, encoding="utf-8")
    json.dump(obj, f)
    f.close()
    return f.name


class TestIntrabarStops(unittest.TestCase):
    """損切り・利確は足の途中（高値/安値）で届いた時点で約定する。"""

    def test_long_stop_fills_at_stop_level_not_close(self):
        kind, price = intrabar_exit(bar(99.4, 99.5, 94.0, 99.3), long_pos(100), 2.0, 0)
        self.assertEqual(kind, "stop loss")
        self.assertEqual(price, D("98"))          # 終値99.3でも安値94でもなく、損切り水準

    def test_gap_through_stop_fills_at_open(self):
        kind, price = intrabar_exit(bar(95, 95.5, 94, 95.2), long_pos(100), 2.0, 0)
        self.assertEqual((kind, price), ("stop loss", D("95")))   # 窓開けは始値で約定

    def test_short_stop_and_take_profit(self):
        self.assertEqual(intrabar_exit(bar(100, 103, 99.9, 100.1), short_pos(100), 2.0, 0), ("stop loss", D("102")))
        self.assertEqual(intrabar_exit(bar(100, 100.1, 98.5, 99.9), short_pos(100), 5.0, 1.0), ("take profit", D("99")))

    def test_long_take_profit_intrabar(self):
        self.assertEqual(intrabar_exit(bar(100, 101.5, 99.9, 100.2), long_pos(100), 2.0, 1.0), ("take profit", D("101")))

    def test_both_hit_in_one_bar_assumes_stop_first(self):
        kind, _ = intrabar_exit(bar(100, 102, 97, 100), long_pos(100), 2.0, 1.0)
        self.assertEqual(kind, "stop loss")

    def test_zero_percent_disables(self):
        self.assertIsNone(intrabar_exit(bar(100, 110, 90, 100), long_pos(100), 0, 0))

    def test_backtest_loss_is_capped_near_stop(self):
        candles = [bar(100, 100, 100, 100, 0), bar(99.4, 99.4, 99.4, 99.4, 1),
                   bar(99.4, 99.5, 94.0, 99.3, 2), bar(99.3, 99.3, 95.0, 95.0, 3)]
        s = PricePercentStrategy(anchor_price=100, trail_anchor=False, entry_drop_pct=0.5,
                                 take_profit_pct=50, stop_loss_pct=2.0)
        r = Backtester("USD_JPY", s, RiskManager(RiskConfig(max_units=D(10_000_000))),
                       initial_cash=1_000_000, spread_pips=0).run(candles)
        t = r.trades[0]
        self.assertAlmostEqual(float(t.return_pct), -2.0, places=2)
        self.assertEqual(t.closed_at, candles[2].timestamp)   # 急落した足で決済されている

    def test_ma_cross_uses_intrabar_stop(self):
        s = MACrossStrategy(fast_period=2, slow_period=4, stop_loss_pct=1.0)
        sig = s.on_candle(bar(100, 100.2, 98.0, 99.8), long_pos(100))
        self.assertEqual(sig.type, SignalType.EXIT)
        self.assertEqual(sig.price, D("99"))


class TestNanpinRisk(unittest.TestCase):
    """ナンピンを使っても、損切り時の損失が設定リスクの数倍にならない。"""

    def _loss_pct(self, nanpin):
        candles, p = [], 100.0
        for i in range(80):
            p = 100.0 if i == 0 else p * (1 - 0.002)
            candles.append(bar(round(p, 4), round(p, 4), round(p, 4), round(p, 4), i))
        s = PricePercentStrategy(anchor_price=100, trail_anchor=False, entry_drop_pct=0.5, take_profit_pct=50,
                                 stop_loss_pct=2.0, nanpin_enabled=nanpin, nanpin_step_pct=0.5, max_nanpin=3)
        r = Backtester("USD_JPY", s, RiskManager(RiskConfig(risk_per_trade_pct=D(1), max_units=D(10_000_000))),
                       initial_cash=1_000_000, spread_pips=0).run(candles)
        return -float(r.trades[0].pnl) / 10000

    def test_nanpin_loss_stays_near_configured_risk(self):
        plain, nanpin = self._loss_pct(False), self._loss_pct(True)
        self.assertLess(nanpin, plain * 1.3)     # 以前は約4倍だった
        self.assertLess(nanpin, 1.5)

    def test_risk_divisor(self):
        self.assertEqual(PricePercentStrategy().risk_divisor, D(1))
        self.assertEqual(PricePercentStrategy(nanpin_enabled=True, max_nanpin=3).risk_divisor, D(4))
        self.assertEqual(PricePercentStrategy(nanpin_enabled=True, max_nanpin=2, nanpin_size_mult=2).risk_divisor, D(7))

    def test_regime_passes_divisor_of_active_strategy(self):
        r = RegimeFilterStrategy(ranging=PricePercentStrategy(nanpin_enabled=True, max_nanpin=3))
        self.assertEqual(r.risk_divisor, D(4))   # 起動直後の担当は逆張り側


class TestPaperRefusesLiveBroker(unittest.TestCase):
    """paper は合成/過去データを流す検証用。実発注モードのブローカーでは動かさない。"""

    def test_refuses_rakuten_without_dry_run(self):
        cfg = write_json({"broker": {"name": "rakuten", "params": {"dry_run": False}}})
        try:
            code, _, err = run_cli(["paper", "--config", cfg, "--n", "60"])
        finally:
            os.unlink(cfg)
        self.assertEqual(code, 1)
        self.assertIn("dry_run", err)

    def test_allows_rakuten_dry_run(self):
        cfg = write_json({"broker": {"name": "rakuten", "params": {"dry_run": True}}})
        try:
            with self.assertLogs("fxtrade.broker.rakuten", level="WARNING"):
                code, out, _ = run_cli(["paper", "--config", cfg, "--n", "300", "--seed", "1"])
        finally:
            os.unlink(cfg)
        self.assertEqual(code, 0)
        self.assertIn("ペーパートレード終了", out)


class TestBacktestUsesConfiguredSpread(unittest.TestCase):
    def _final(self, spread):
        cfg = write_json({"strategy": {"name": "price_percent"},
                          "broker": {"name": "paper", "params": {"spread_pips": spread, "pip_size": 0.01}}})
        try:
            _, out, _ = run_cli(["backtest", "--config", cfg, "--n", "400", "--seed", "4"])
        finally:
            os.unlink(cfg)
        return [l for l in out.splitlines() if "最終評価額" in l][0]

    def test_wider_spread_changes_result(self):
        self.assertNotEqual(self._final(0.2), self._final(50))

    def test_non_jpy_symbol_warns(self):
        cfg = write_json({"symbol": "EUR_USD"})
        try:
            _, _, err = run_cli(["backtest", "--config", cfg, "--n", "60"])
        finally:
            os.unlink(cfg)
        self.assertIn("円建て", err)


class TestDatasets(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        patcher = mock.patch.dict(os.environ, {"FXTRADE_DATA_DIR": self.dir.name})
        patcher.start()
        self.addCleanup(patcher.stop)

    def _write(self, name, text):
        with open(os.path.join(self.dir.name, name), "w", encoding="utf-8") as f:
            f.write(text)

    def _mt4_rows(self, n=120):
        rows, p = [], 148.0
        for i in range(n):
            p += 0.3 if (i // 10) % 2 == 0 else -0.3
            ts = T0 + timedelta(hours=i)
            rows.append(f"{ts:%Y.%m.%d},{ts:%H:%M},{p:.3f},{p + 0.1:.3f},{p - 0.1:.3f},{p:.3f},100")
        return "\n".join(rows) + "\n"

    def test_reads_mt4_history_export(self):
        self._write("usdjpy_h1.csv", self._mt4_rows(5))
        candles = list(CSVFeed(os.path.join(self.dir.name, "usdjpy_h1.csv")).candles())
        self.assertEqual(len(candles), 5)
        self.assertEqual(candles[0].timestamp, T0)
        self.assertEqual(candles[0].high - candles[0].low, D("0.2"))

    def test_standard_csv_missing_columns_is_clear_error(self):
        self._write("bad.csv", "a,b,c\n1,2,3\n")
        with self.assertRaises(ValueError) as ctx:
            CSVFeed(os.path.join(self.dir.name, "bad.csv"))
        self.assertIn("timestamp", str(ctx.exception))

    def test_list_and_resolve(self):
        self._write("a.csv", self._mt4_rows(3))
        self._write("note.txt", "x")
        self.assertEqual(list_datasets(), ["a.csv"])
        self.assertTrue(str(resolve_dataset("a.csv")).endswith("a.csv"))

    def test_resolve_rejects_paths_outside_data_dir(self):
        for bad in ("/etc/passwd", "../a.csv", "sub/a.csv", "a.txt", "", "..", "missing.csv"):
            with self.subTest(name=bad):
                with self.assertRaises(ValueError):
                    resolve_dataset(bad)

    def test_ui_backtest_on_real_data_by_name(self):
        self._write("usdjpy_h1.csv", self._mt4_rows(120))
        out = run_backtest({"csv": "usdjpy_h1.csv", "strategy_type": "price_percent"})
        self.assertEqual(len(out["prices"]), 120)
        self.assertIn("実データ", out["data_label"])
        self.assertFalse(out["truncated"])

    def test_ui_rejects_arbitrary_path(self):
        with self.assertRaises(ValueError):
            run_backtest({"csv": "/etc/passwd"})


class TestUiSymbols(unittest.TestCase):
    def test_each_symbol_gets_its_own_market(self):
        a = run_backtest({"symbol": "USD_JPY", "n": 200, "seed": 4})
        b = run_backtest({"symbol": "GBP_JPY", "n": 200, "seed": 4})
        self.assertNotEqual(a["prices"], b["prices"])
        self.assertLess(a["prices"][0], 160)
        self.assertGreater(b["prices"][0], 180)

    def test_non_jpy_symbol_rejected(self):
        with self.assertRaises(ValueError):
            run_backtest({"symbol": "EUR_USD"})


class TestLiveToken(unittest.TestCase):
    def test_non_ascii_or_blank_tokens_rejected_at_startup(self):
        for bad in ("秘密の文字列", "ａｂｃ", "has space", "tab\tx", ""):
            with self.subTest(token=bad):
                with self.assertRaises(ValueError):
                    validate_token(bad)
        self.assertEqual(validate_token("abc-DEF_123"), "abc-DEF_123")

    def test_bad_header_gets_401_not_a_dropped_connection(self):
        srv = make_server("127.0.0.1", 0, token="abc-DEF_123")
        port = srv.server_address[1]
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)

        def post(token_bytes, path="/api/live"):
            c = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
            body = b'{"equity":1}'
            c.putrequest("POST", path)
            c.putheader("Content-Length", str(len(body)))
            if token_bytes is not None:
                c.putheader("X-Auth-Token", token_bytes)
            c.endheaders(body)
            r = c.getresponse()
            r.read()
            return r.status

        self.assertEqual(post("秘密".encode("utf-8")), 401)          # 以前は例外で接続が切れた
        self.assertEqual(post(b"abc-DEF_123"), 200)
        self.assertEqual(post(None, "/api/live?token=abc-DEF_123"), 401)  # URLのトークンは受け付けない


class TestLivePageInjection(unittest.TestCase):
    def test_symbol_is_stripped_to_safe_characters(self):
        d = normalize({"symbol": "USD<b>JPY", "positions": [{"side": "BUY", "symbol": "<svg onload=a()>"}]})
        self.assertEqual(d["symbol"], "USDbJPY")
        self.assertNotIn("<", d["positions"][0]["symbol"])
        self.assertEqual(normalize({"symbol": "USDJPY.m#"})["symbol"], "USDJPY.m#")   # 業者の接尾辞は残す

    def test_page_escapes_values_from_the_ea(self):
        srv = make_server("127.0.0.1", 0, token="abc-DEF_123")
        port = srv.server_address[1]
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/") as r:
            html = r.read().decode()
        self.assertIn("esc(p.symbol", html)
        self.assertNotIn("<td>${p.symbol", html)


class TestEaSource(unittest.TestCase):
    """EAはここではコンパイルできないので、ソース上で最低限の約束事を確認する。"""

    @classmethod
    def setUpClass(cls):
        path = os.path.join(os.path.dirname(__file__), "..", "mt4", "PricePercentEA.mq4")
        with open(path, "rb") as f:
            cls.raw = f.read()
        cls.src = cls.raw.decode("utf-8-sig")

    def test_has_bom_for_metaeditor(self):
        self.assertTrue(self.raw.startswith(b"\xef\xbb\xbf"))

    def test_server_side_stop_is_placed(self):
        self.assertIn("void SyncServerStops", self.src)
        self.assertIn("OrderModify(", self.src)

    def test_does_not_round_up_to_min_lot(self):
        self.assertNotIn("lots = minL", self.src)

    def test_json_length_comes_from_utf8_conversion(self):
        self.assertIn("StringToCharArray(json, post, 0, WHOLE_ARRAY, CP_UTF8)", self.src)
        self.assertNotIn("StringLen(json)", self.src)

    def test_state_is_persisted(self):
        for name in ("GlobalVariableSet", "void SaveState", "void LoadState"):
            self.assertIn(name, self.src)

    def test_has_all_three_strategies(self):
        for name in ("StrategyMode", "iMA(", "iADX("):
            self.assertIn(name, self.src)


if __name__ == "__main__":
    unittest.main()
