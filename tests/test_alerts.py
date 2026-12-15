import os
import subprocess
import sys
import unittest
from datetime import datetime, timedelta
from types import SimpleNamespace
from unittest.mock import patch
from urllib.error import HTTPError

from quantdash_alerts.cli import SDKSource, run
from quantdash_alerts.config import Config
from quantdash_alerts.model import CN, Quote, Rules, session
from quantdash_alerts.notify import DeliveryError, alert_message, make_notifier, post_json

BASE = datetime(2026, 6, 30, 9, 30, tzinfo=CN)


def quote(offset, price=10, volume=1000):
    return Quote("600000.SH", "示例股份", price, BASE + timedelta(seconds=offset), volume)


def config(**options):
    return Config.from_dict({"symbols": ["600000.SH"], "window_minutes": 1, **options})


class RulesTest(unittest.TestCase):
    def test_three_rule_types_and_fall(self):
        rules = Rules(config(targets={"600000.SH": {"above": 10.4, "below": 9.9}}))
        alerts = []
        for offset, price, volume in [(0, 10, 1000), (60, 10, 1300), (120, 10.5, 2400), (180, 9.8, 2450)]:
            tick = quote(offset, price, volume)
            alerts.extend(rules.scan([tick], tick.stamp))
        for label in ("上涨", "下跌", "成交速率", "到价 >=", "到价 <="):
            self.assertTrue(any(label in item.reason for item in alerts), label)

    def test_no_repeat_until_rearmed_and_cooled(self):
        rules = Rules(config(rise_pct=None, fall_pct=None, volume_ratio=None, cooldown_seconds=60,
                             targets={"600000.SH": {"above": 10}}))
        for offset, price, expected in [(0, 10, 1), (15, 11, 0), (30, 9, 0), (50, 11, 0), (60, 11, 1)]:
            tick = quote(offset, price)
            self.assertEqual(len(rules.scan([tick], tick.stamp)), expected)

    def test_stale_future_and_duplicate_are_skipped(self):
        rules = Rules(config(targets={"600000.SH": {"above": 10}}))
        tick = quote(0)
        self.assertFalse(rules.scan([tick], tick.stamp + timedelta(minutes=2)))
        self.assertFalse(rules.scan([quote(5)], tick.stamp))
        self.assertEqual(len(rules.scan([tick, tick], tick.stamp)), 1)
        self.assertFalse(rules.scan([tick], tick.stamp + timedelta(seconds=5)))

    def test_lunch_resets_window(self):
        morning = quote(7200, 10)
        afternoon = quote(12600, 20)
        rules = Rules(config())
        rules.scan([morning], morning.stamp)
        self.assertIsNone(session(BASE + timedelta(hours=3)))
        self.assertFalse(rules.scan([afternoon], afternoon.stamp))

    def test_no_price_alert_without_aligned_baseline(self):
        rules = Rules(config())
        for offset, price in [(0, 10), (120, 20)]:
            tick = quote(offset, price)
            self.assertFalse(rules.scan([tick], tick.stamp))

    def test_no_volume_alert_after_cumulative_counter_reset(self):
        rules = Rules(config(rise_pct=None, fall_pct=None))
        for offset, volume in [(0, 1000), (60, 1100), (80, 10), (120, 5000)]:
            tick = quote(offset, volume=volume)
            self.assertFalse(rules.scan([tick], tick.stamp))

    def test_market_quote_field_parsing(self):
        row = {"symbol":"600000.SH", "last_price":10, "volume":100, "ext.name":"示例股份",
               "trade_date":"20260630", "trade_time":93000}
        expected = Quote("600000.SH", "示例股份", 10, BASE, 100)
        self.assertEqual(Quote.from_row(row), expected)
        self.assertEqual(Quote.from_row({**row, "trade_time": 93000000}), expected)
        for stamp in (BASE.isoformat(), "2026-06-30T01:30:00Z", int(BASE.timestamp() * 1000)):
            q = Quote.from_row({**row, "trade_date": None, "trade_time": None, "timestamp": stamp})
            self.assertEqual(q, expected)
        self.assertIsNone(Quote.from_row({**row, "last_price": float("nan")}))
        self.assertIsNone(Quote.from_row({**row, "trade_time": None}))

    def test_config_rejects_unknown_and_invalid_fields(self):
        for overrides in [{"api_key": "never-store-a-key"}, {"poll_seconds": 0},
                          {"channels": ["other"]}, {"symbols": ["AAPL.US"]},
                          {"targets": {"000001.SZ": {"above": 10}}}]:
            with self.assertRaises(ValueError):
                config(**overrides)


class NotifyTest(unittest.TestCase):
    env = {"SERVERCHAN_SEND_KEY":"SCTdemo", "FEISHU_WEBHOOK_URL":"https://open.feishu.cn/open-apis/bot/v2/hook/demo",
           "FEISHU_SIGNING_SECRET":"example-secret", "WECOM_WEBHOOK_URL":"https://qyapi.weixin.qq.com/cgi-bin/webhook/send?key=demo",
           "TELEGRAM_BOT_TOKEN":"123:demo", "TELEGRAM_CHAT_ID":"-42"}

    def test_adapters_send_platform_specific_payload_and_signature(self):
        cases = {"weixin": ({"code": 0}, "title"), "wecom": ({"errcode": 0}, "msgtype"),
                 "feishu": ({"code": 0}, "msg_type"), "telegram": ({"ok": True}, "chat_id")}
        for channel, (response, field) in cases.items():
            with self.subTest(channel=channel), patch("quantdash_alerts.notify.time.time", return_value=1700000000):
                calls = []
                def post(url, payload):
                    calls.append((url, payload))
                    return response
                make_notifier(channel, self.env, post=post).send("测试标题", "正文")
                self.assertEqual(len(calls), 1)
                self.assertIn(field, calls[0][1])
                if channel == "feishu":
                    self.assertEqual(calls[0][1]["timestamp"], "1700000000")
                    self.assertEqual(calls[0][1]["sign"], "Gs3YRutIJpVN2FvEXKXHU6bEj2pVdSriQ0niig9EbUk=")

    def test_no_secret_in_errors(self):
        def post(_, __):
            return {"code": 19021, "msg": self.env["FEISHU_WEBHOOK_URL"]}
        bot = make_notifier("feishu", self.env, post=post)
        with self.assertRaisesRegex(DeliveryError, r"代码 19021") as bad:
            bot.send("标题", "内容")
        self.assertNotIn("demo", str(bad.exception))
        bad_url = "https://unrelated.invalid/custom?token=private"
        with self.assertRaisesRegex(ValueError, r"FEISHU_WEBHOOK_URL") as bad:
            make_notifier("feishu", {**self.env, "FEISHU_WEBHOOK_URL": bad_url})
        self.assertNotIn("private", str(bad.exception))

    def test_retry_once_for_transient_failure(self):
        attempts = []
        def post(url, payload):
            attempts.append(payload)
            if len(attempts) == 1:
                raise DeliveryError("HTTP 429", 0)
            return {"ok": True}
        make_notifier("telegram", self.env, post=post).send("标题", "内容")
        self.assertEqual(len(attempts), 2)

    @patch("quantdash_alerts.notify.build_opener")
    def test_http_errors_redact_url(self, opener):
        private = "https://api.telegram.org/botPRIVATE/sendMessage"
        opener.return_value.open.side_effect = HTTPError(private, 429, "Private", {"Retry-After": "2"}, None)
        with self.assertRaisesRegex(DeliveryError, r"^HTTP 429$") as err:
            post_json(private, {"text": "example"})
        self.assertEqual(err.exception.retry_after, 2)

    def test_overflow_summary(self):
        from quantdash_alerts.model import Alert
        alerts = [Alert(quote(0), "示例提醒") for _ in range(11)]
        title, body = alert_message(alerts)
        self.assertIn("11 条", title)
        self.assertIn("另外 3 条", body)
        self.assertLessEqual(len((title + "\n" + body).encode()), 2048)


class IntegrationTest(unittest.TestCase):
    def test_live_sdk_call_shape_without_using_network(self):
        frame = SimpleNamespace(to_dict=lambda orientation: [
            {"symbol": "600000.SH", "last_price": 10, "timestamp": BASE.isoformat()}
        ])
        for cfg, expected in ((config(scope="all"), {"universes": "CN_Stock"}),
                              (config(), {"symbols": ["600000.SH"]})):
            with patch.dict(os.environ, {"QUANTDASH_API_KEY": "fake"}):
                calls = []
                def get(**kwargs):
                    calls.append(kwargs)
                    return frame
                sdk = SimpleNamespace(QuantDash=lambda: SimpleNamespace(quotes=SimpleNamespace(get=get)))
                with patch.dict(sys.modules, {"quantdash": sdk}):
                    self.assertEqual(SDKSource(cfg).quotes()[0][0].price, 10)
                self.assertEqual(calls, [{**expected, "to_dataframe": True}])

    def test_closed_date_not_called(self):
        source = SimpleNamespace(quotes=lambda: self.fail("closed day requested quotes"))
        self.assertEqual(run(config(closed_dates=["2026-06-30"]), source, [], once=True, now_fn=lambda: BASE), 0)

    def test_cli_offline_demo(self):
        output = subprocess.run([sys.executable, "-m", "quantdash_alerts", "demo"],
                                capture_output=True, text=True, encoding="utf-8", check=True).stdout
        for message in ("离线演示", "上涨", "成交速率", "到价"):
            self.assertIn(message, output)


if __name__ == "__main__":
    unittest.main()
