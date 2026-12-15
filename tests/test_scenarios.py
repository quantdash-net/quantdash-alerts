import contextlib
import io
import subprocess
import sys
import unittest
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import patch

from quantdash_alerts.scenarios.cli import PROJECTS, Sessions, load_rule, monitor, smoke
from quantdash_alerts.scenarios.common import ProjectConfig, SourceFailure, fetch
from quantdash_alerts.scenarios.market import Market, fresh_quotes


def when(text):
    return datetime.fromisoformat(text)


def sample(symbol, price, moment, volume=None):
    return {"symbol": symbol, "last_price": price, "timestamp": moment.isoformat(), "volume": volume}


def setup(name, rule, markets=None, **options):
    cfg = ProjectConfig({"markets": markets or {"US": {"symbols": ["AAPL.US"]}}, "rule": rule, **options})
    return cfg, Sessions(load_rule(name), cfg)


NOW = when("2026-06-30T14:00:00+00:00")
HK_NOW = when("2026-06-30T02:00:00+00:00")


class MarketTest(unittest.TestCase):
    def test_us_regular_open_changes_with_dst(self):
        us = Market("US", {"symbols": ["AAPL.US"]})
        self.assertIsNotNone(us.session(when("2026-07-13T13:30:00+00:00")))
        self.assertIsNone(us.session(when("2026-01-12T13:30:00+00:00")))
        self.assertIsNotNone(us.session(when("2026-01-12T14:30:00+00:00")))
        self.assertIsNone(us.session(when("2026-07-13T20:00:00+00:00")))
        self.assertIsNone(us.session(when("2026-07-12T14:00:00+00:00")))

    def test_lunch_and_early_close_and_date(self):
        hk = Market("HK", {"all": True, "closed_dates": ["2026-07-01"],
                           "early_closes": {"2026-06-30": "12:00"}})
        self.assertIsNotNone(hk.session(HK_NOW))
        self.assertIsNone(hk.session(when("2026-06-30T04:30:00+00:00")))
        self.assertIsNone(hk.session(when("2026-06-30T05:30:00+00:00")))
        self.assertIsNone(hk.session(when("2026-07-01T02:00:00+00:00")))
        self.assertEqual(hk.currency("80000.HK"), "原币")
        us = Market("US", {"symbols": ["AAPL.US"], "early_closes": {"2026-11-27": "13:00"}})
        self.assertIsNone(us.session(when("2026-11-27T18:00:00+00:00")))

    def test_aware_epoch_naive_and_old_fields(self):
        strict = Market("US", {"symbols": ["AAPL.US"]})
        market = Market("US", {"symbols": ["AAPL.US"], "source_timezone": "market"})
        raw = {"symbol": "AAPL.US", "last_price": 100, "trade_date": "20260630", "trade_time": 100000}
        self.assertIsNone(strict.normalize(raw))
        self.assertEqual(market.normalize(raw).stamp.astimezone(timezone.utc), NOW)
        self.assertEqual(strict.normalize({**raw, "timestamp": str(int(NOW.timestamp() * 1000))}).stamp, NOW)
        self.assertEqual(strict.normalize({**raw, "timestamp": NOW.isoformat()}).stamp, NOW)
        self.assertIsNone(strict.normalize({**raw, "timestamp": "0000000000"}))

    def test_freshness_and_market_scope(self):
        market = Market("US", {"symbols": ["AAPL.US"]})
        rows = [sample("AAPL.US", 80, NOW - timedelta(seconds=61)), sample("00700.HK", 100, NOW),
                sample("AAPL.US", 200, NOW + timedelta(seconds=4)), sample("AAPL.US", 101, NOW),
                sample("AAPL.US", 99, NOW - timedelta(seconds=1))]
        self.assertEqual(fresh_quotes(market, rows, NOW, 60)["AAPL.US"].price, 101)
        self.assertEqual(fresh_quotes(market, rows[:3], NOW, 60), {})

    def test_sdk_request_universe_or_symbol_and_redacts(self):
        record = {}
        def get(**kwargs):
            record.update(kwargs)
            return SimpleNamespace(to_dict=lambda _: [])
        sdk = SimpleNamespace(quotes=SimpleNamespace(get=get))
        fetch(sdk, Market("HK", {"all": True}))
        self.assertEqual(record, {"universes": "HK_Stock", "to_dataframe": True})
        fetch(sdk, Market("US", {"symbols": ["AAPL.US"]}))
        self.assertEqual(record["symbols"], ["AAPL.US"])
        def leak(**kwargs):
            raise RuntimeError("sensitive content")
        with self.assertRaisesRegex(SourceFailure, "行情接口请求失败") as error:
            fetch(SimpleNamespace(quotes=SimpleNamespace(get=leak)), Market("CN", {"all": True}))
        self.assertNotIn("sensitive", str(error.exception))


class ProjectTest(unittest.TestCase):
    def test_price_crossing_and_missing_gap(self):
        cfg, runner = setup("price_levels", {"targets": {"AAPL.US": {"buy_watch_at_or_below": 98, "sell_watch_at_or_above": 102}},
                                              "max_crossing_gap_seconds": 30})
        us = cfg.markets["US"]
        def observe(offset, v):
            moment = NOW + timedelta(seconds=offset)
            return runner.evaluate(us, moment, [sample("AAPL.US", v, moment)])
        self.assertEqual(observe(0, 97), [])      # Already met before startup is not a crossing.
        self.assertEqual(observe(15, 100), [])
        self.assertEqual(len(observe(30, 98)), 1)
        self.assertEqual(observe(40, 97), [])
        self.assertEqual(observe(150, 106), [])   # No invented crossing across a gap.
        self.assertEqual(observe(160, 100), [])
        self.assertIn("卖出观察价", observe(175, 104)[0].line)

    def test_relative_volume_only_on_configured_monotonic_windows(self):
        params = {"window_seconds": 60, "move_pct": 2, "volume_multiple": 3, "min_base_volume": 10}
        for reset, expected in ((False, True), (True, False)):
            cfg, runner = setup("intraday_moves", params)
            notices = []
            volumes = (100, 120, 140, 20 if reset else 240, 350)
            for i, volume in enumerate(volumes):
                moment = NOW + timedelta(seconds=i * 30)
                price = 102 if i >= 2 else 100
                notices += runner.evaluate(cfg.markets["US"], moment, [sample("AAPL.US", price, moment, volume)])
            self.assertTrue(any("急涨" in n.line for n in notices))
            self.assertEqual(any("成交速率" in n.line for n in notices), expected)

    def test_hk_lunch_does_not_create_price_spike(self):
        hk = {"HK": {"symbols": ["00700.HK"]}}
        cfg, runner = setup("intraday_moves", {"window_seconds": 60}, markets=hk)
        market = cfg.markets["HK"]
        before = when("2026-06-30T03:59:00+00:00")
        after = when("2026-06-30T05:00:00+00:00")
        self.assertFalse(runner.evaluate(market, before, [sample("00700.HK", 10, before)]))
        self.assertFalse(runner.evaluate(market, after, [sample("00700.HK", 20, after)]))

    def test_local_position_no_mixed_currency_or_missing_amount(self):
        cfg, runner = setup("local_positions", {"positions": {"AAPL.US": {"quantity": 100, "unit_cost": 100, "loss_pct": 4}}})
        us = cfg.markets["US"]
        event = runner.evaluate(us, NOW, [sample("AAPL.US", 95, NOW)])
        self.assertIn("-500.00 USD", event[0].line)
        self.assertEqual(runner.evaluate(us, NOW, []), [])
        self.assertEqual(runner.evaluate(us, NOW, [sample("AAPL.US", 95, NOW)]), [])

    def test_opening_only_once_near_open_with_same_date_reference(self):
        rule = {"references": {"AAPL.US": {"target_session_date": "2026-06-30", "previous_close": 100}}}
        cfg, runner = setup("opening_gap", rule)
        market = cfg.markets["US"]
        start = when("2026-06-30T13:30:20+00:00")
        self.assertEqual(len(runner.evaluate(market, start, [sample("AAPL.US", 103, start)])), 1)
        self.assertEqual(runner.evaluate(market, start, [sample("AAPL.US", 103, start)]), [])
        tomorrow = start + timedelta(days=1)
        self.assertEqual(runner.evaluate(market, tomorrow, [sample("AAPL.US", 103, tomorrow)]), [])

    def test_digest_shows_only_fresh_coverage_and_own_base(self):
        cfg, runner = setup("watchlist_digest", {"interval_seconds": 60}, markets={"US":{"symbols":["AAPL.US","MSFT.US"]}})
        us = cfg.markets["US"]
        self.assertFalse(runner.evaluate(us, NOW, [sample("AAPL.US", 100, NOW), sample("MSFT.US", 10, NOW)]))
        later = NOW + timedelta(seconds=61)
        event = runner.evaluate(us, later, [sample("AAPL.US", 105, later), sample("MSFT.US", 10, NOW)])
        self.assertIn("有效 1/2", event[0].line)
        self.assertIn("AAPL.US +5.00%", event[0].line)
        self.assertNotIn("MSFT", event[0].line)

    def test_health_partial_failure_and_recovery(self):
        cfg, runner = setup("feed_health", {"consecutive_polls": 2}, markets={"US":{"symbols":["AAPL.US", "MSFT.US"]}})
        us = cfg.markets["US"]
        rows = [sample("AAPL.US", 100, NOW)]
        self.assertFalse(runner.evaluate(us, NOW, rows))
        self.assertIn("1 只自选股", runner.evaluate(us, NOW, rows)[0].line)
        self.assertFalse(runner.evaluate(us, NOW, rows))
        self.assertIn("重新获得", runner.evaluate(us, NOW, rows + [sample("MSFT.US", 50, NOW)])[0].line)

    def test_cannot_configure_slash_tickers_or_unknown_symbols(self):
        with self.assertRaises(ValueError):
            Market("US", {"symbols": ["../bad.US"]})
        with self.assertRaises(ValueError):
            setup("price_levels", {"targets": {"MSFT.US": {"buy_watch_at_or_below": 20}}})


class EntrypointTest(unittest.TestCase):
    def test_six_demo_entrypoints(self):
        for name in PROJECTS:
            with self.subTest(project=name):
                result = subprocess.run([sys.executable, "-B", "-m", "quantdash_alerts.scenarios", "demo", name],
                                        capture_output=True, encoding="utf-8", check=True)
                self.assertIn("合成行情", result.stdout)
                self.assertGreaterEqual(len(result.stdout.strip().splitlines()), 4)
                if name == "intraday_moves":
                    self.assertIn("成交速率放大", result.stdout)

    @patch("quantdash_alerts.scenarios.cli.make_notifier")
    def test_monitor_previews_without_constructing_destinations(self, notify):
        cfg, _ = setup("feed_health", {"consecutive_polls": 1}, channels=["weixin"])
        source = SimpleNamespace(quotes=SimpleNamespace(get=lambda **kw: SimpleNamespace(to_dict=lambda _: [])))
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            self.assertEqual(monitor("feed_health", cfg, once=True, source=source, clock=lambda: NOW), 0)
        self.assertIn("1 只自选股缺少新鲜行情", output.getvalue())
        notify.assert_not_called()

    @patch("quantdash_alerts.scenarios.cli.make_notifier")
    def test_smoke_queries_three_symbols_with_no_secret_or_prices(self, notify):
        queries = []
        def get(symbols, to_dataframe):
            queries.extend(symbols)
            return SimpleNamespace(to_dict=lambda _: [sample(symbols[0], 100123.5, NOW)])
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            self.assertEqual(smoke(SimpleNamespace(quotes=SimpleNamespace(get=get))), 0)
        self.assertEqual(queries, ["600000.SH", "00700.HK", "AAPL.US"])
        self.assertIn("匹配行=1", output.getvalue())
        self.assertNotIn("100123", output.getvalue())
        notify.assert_not_called()


if __name__ == "__main__":
    unittest.main()
