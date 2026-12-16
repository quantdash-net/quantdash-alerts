from contextlib import redirect_stdout
import getpass
import io
import os
import subprocess
import sys
import unittest
import warnings
from types import SimpleNamespace
from unittest.mock import Mock, patch
from urllib.error import HTTPError

from quantdash_alerts import setup as wizard
from quantdash_alerts.cli import main
from quantdash_alerts.notify import DeliveryError, RejectRedirects, make_notifier, post_json, weixin_url
from quantdash_alerts.scenarios.common import Notice, ProjectConfig, publish

CHANNEL_FIXTURES = {
    "weixin": {"SERVERCHAN_SEND_KEY": "SCT123TA-Synthetic_Test"},
    "feishu": {"FEISHU_WEBHOOK_URL": "https://open.feishu.cn/open-apis/bot/v2/hook/fake-feishu",
               "FEISHU_SIGNING_SECRET": "private-sign-shape"},
    "wecom": {"WECOM_WEBHOOK_URL": "https://qyapi.weixin.qq.com/cgi-bin/webhook/send?key=fake-wecom"},
    "telegram": {"TELEGRAM_BOT_TOKEN": "123:fake-telegram", "TELEGRAM_CHAT_ID": "42"},
}


class SetupTest(unittest.TestCase):
    def entry(self, replies, name="weixin", *, success=True):
        output = io.StringIO()
        delivered = []
        case = CHANNEL_FIXTURES[name]
        data = {"weixin": {"code": 0}, "wecom": {"errcode": 0},
                "feishu": {"code": 0}, "telegram": {"ok": True}}
        def post(url, payload):
            delivered.append((url, payload))
            if not success:
                raise DeliveryError("Fail " + url, retry_after=0)
            return data[name]
        def make(n, env):
            return make_notifier(n, env, post=post)
        with (patch("sys.stdin.isatty", return_value=True), patch.object(output, "isatty", return_value=True),
              patch("builtins.input", side_effect=replies), patch.dict(os.environ, clear=True),
              patch("getpass.getpass", side_effect=lambda p: next(case[k] for k in case if k in p)
                    if "QUANTDASH_API_KEY" not in p else "synthetic-qd-key"),
              patch("quantdash_alerts.setup.make_notifier", side_effect=make),
              patch("quantdash_alerts.setup.sdk_client") as client,
              patch("quantdash_alerts.setup.monitor", return_value=0) as mon,
              patch("socket.create_connection", side_effect=AssertionError("forbidden network")),
              redirect_stdout(output)):
            code = main(["setup"])
        return code, output.getvalue(), delivered, client, mon

    def test_all_channels_use_real_adapter_in_one_shot_and_only_then_monitor(self):
        for index, name in enumerate(wizard.CHANNELS, 1):
            with self.subTest(name=name):
                c, log, sent, sdk, monitor = self.entry([str(index), "3", "aapl.us", "2", "200", "y", "y", "y"], name)
                self.assertEqual((c, len(sent)), (0, 1))
                self.assertIn("接口已受理 1 条，尚不能证明送达", log)
                self.assertIn("仅触发一次", log)
                self.assertIn("前台监控", log)
                sdk.assert_called_once_with(api_key="synthetic-qd-key")
                monitor.assert_called_once()
                self.assertEqual(monitor.call_args.args[0], "price_levels")
                self.assertTrue(monitor.call_args.kwargs["send"])
                self.assertEqual(monitor.call_args.kwargs["notifiers"][0].name, name)
                self.assertNotIn("200", str(sent[0][1]))
                self.assertNotIn("AAPL", str(sent[0][1]))
                for v in CHANNEL_FIXTURES[name].values():
                    self.assertNotIn(v, log)

    def test_default_no_test_means_zero_credentials_and_zero_network(self):
        code, log, sent, sdk, runner = self.entry(["1", "1", "600000.SH", "1", "12", ""])
        self.assertEqual((code, sent), (0, []))
        self.assertIn("未发送，也未启动", log)
        sdk.assert_not_called()
        runner.assert_not_called()

    def test_no_handset_confirmation_does_not_monitor(self):
        code, log, sent, sdk, runner = self.entry(["1", "1", "600000.SH", "1", "12", "y", ""])
        self.assertEqual((code, len(sent)), (0, 1))
        self.assertIn("未确认送达，未启动", log)
        sdk.assert_not_called()
        runner.assert_not_called()

    def test_handset_confirmation_without_monitor_consent_stops(self):
        code, log, sent, sdk, runner = self.entry(["1", "3", "AAPL.US", "1", "12", "y", "y", ""])
        self.assertEqual((code, len(sent)), (0, 1))
        self.assertIn("测试完成，未启动", log)
        sdk.assert_not_called()
        runner.assert_not_called()

    def test_timeout_does_not_retry_or_echo_private_destination(self):
        code, log, sent, sdk, runner = self.entry(["2", "3", "AAPL.US", "2", "12", "y"], name="feishu", success=False)
        self.assertEqual((code, len(sent)), (1, 1))
        self.assertNotIn("fake-feishu", log)
        self.assertIn("不自动重试", log)
        sdk.assert_not_called()
        runner.assert_not_called()

    def test_preview_never_touches_credentials_or_sends(self):
        out = io.StringIO()
        with (patch("sys.stdin.isatty", return_value=True), patch.object(out, "isatty", return_value=True),
              patch("builtins.input", side_effect=["4", "2", "00700.HK", "1", "99", "HKD"]),
              patch("quantdash_alerts.setup.hidden", side_effect=AssertionError("preview read a credential")),
              patch("socket.create_connection", side_effect=AssertionError("forbidden network")),
              redirect_stdout(out)):
            self.assertEqual(main(["setup", "--preview"]), 0)
        self.assertIn("买入观察价", out.getvalue())
        self.assertIn("HKD", out.getvalue())
        self.assertIn("没有发送", out.getvalue())

    def test_noninteractive_tool_launch_stops_before_input(self):
        output = subprocess.run([sys.executable, "-B", "-m", "quantdash_alerts", "setup"], input="1\ny\n",
                                capture_output=True, encoding="utf-8")
        self.assertEqual(output.returncode, 2)
        self.assertIn("不能用管道代答", output.stderr)
        self.assertNotIn("股票代码", output.stdout)

    def test_invalid_inputs_do_not_reach_secrets(self):
        for market, symbol, price in (("1", "AAPL.US", "12"), ("3", "AAPL.US", "nan"), ("3", "AAPL.US", "0")):
            out = io.StringIO()
            with (patch("sys.stdin.isatty", return_value=True), patch.object(out, "isatty", return_value=True),
                  patch("builtins.input", side_effect=["1", market, symbol, "1", price]),
                  patch("quantdash_alerts.setup.hidden", side_effect=AssertionError("read a credential")),
                  redirect_stdout(out)):
                self.assertEqual(main(["setup"]), 2)

    def test_eof_does_not_show_traceback(self):
        with (patch("sys.stdin.isatty", return_value=True), patch("sys.stdout.isatty", return_value=True),
              patch("builtins.input", side_effect=EOFError)):
            self.assertEqual(main(["setup"]), 2)

    def test_env_is_used_only_without_echo(self):
        out = io.StringIO()
        with (patch.dict(os.environ, {"SERVERCHAN_SEND_KEY": "SCTSynthetic"}, clear=True),
              patch("getpass.getpass", side_effect=AssertionError("do not prompt")),
              redirect_stdout(out)):
            self.assertEqual(wizard.hidden("SERVERCHAN_SEND_KEY"), "SCTSynthetic")
        self.assertEqual(out.getvalue(), "")

    def test_hidden_input_fails_when_masking_is_unavailable(self):
        def fail(*a):
            warnings.warn("don't echo", getpass.GetPassWarning)
        with patch.dict(os.environ, clear=True), patch("getpass.getpass", side_effect=fail):
            with self.assertRaisesRegex(ValueError, "不能隐藏"):
                wizard.hidden("SERVERCHAN_SEND_KEY")


class IntegrationBoundariesTest(unittest.TestCase):
    @patch("quantdash_alerts.setup.confirm", return_value=True)
    def test_telegram_pair_ignores_unrelated_and_nonprivate_updates(self, _):
        def update(msg, kind, chat_id):
            return {"message": {"text": msg, "chat": {"type": kind, "id": chat_id}}}
        batch = [update("/start qd_abc", "group", -999), update("other message", "private", 77),
                 update("/start qd_abc", "private", 42)]
        api = Mock(return_value={"ok": True, "result": batch})
        stream = io.StringIO()
        with redirect_stdout(stream):
            self.assertEqual(wizard.telegram_pair({"TELEGRAM_BOT_TOKEN": "123:synthetic"}, request=api, nonce="abc"), "42")
        api.assert_called_once()
        self.assertEqual(api.call_args.args[0].split("/")[-1], "getUpdates")
        self.assertNotIn("other message", stream.getvalue())
        self.assertNotIn("synthetic", stream.getvalue())

    @patch("quantdash_alerts.setup.confirm", return_value=False)
    def test_telegram_discovery_requires_separate_local_consent(self, _):
        request = Mock()
        with redirect_stdout(io.StringIO()), self.assertRaisesRegex(ValueError, "未同意"):
            wizard.telegram_pair({"TELEGRAM_BOT_TOKEN": "123:synthetic"}, request=request, nonce="abc")
        request.assert_not_called()

    @patch("quantdash_alerts.setup.confirm", return_value=True)
    def test_telegram_pair_rejects_multiple_matching_users(self, _):
        updates = [{"message": {"text": "/start qd_abc", "chat": {"type": "private", "id": i}}} for i in (1, 2)]
        with redirect_stdout(io.StringIO()), self.assertRaisesRegex(ValueError, "唯一匹配"):
            wizard.telegram_pair({"TELEGRAM_BOT_TOKEN": "123:synthetic"}, request=lambda *a: {
                "ok": True, "result": updates}, nonce="abc")

    def test_serverchan_accepts_scoped_key_and_rejects_unrelated_formats(self):
        self.assertIn("/SCT123TA-Synthetic_Test.send", weixin_url("SCT123TA-Synthetic_Test"))
        self.assertIn("/SCTOrdinary.send", weixin_url("SCTOrdinary"))
        for value in ("sctp100tSample", "SCT123TA-/x", "SCT123TA-foo?key=private"):
            with self.assertRaisesRegex(ValueError, "仅支持 Server酱 Turbo") as err:
                weixin_url(value)
            self.assertNotIn(value, str(err.exception))

    def test_webhook_must_belong_to_provider(self):
        for channel, label in (("feishu", "FEISHU_WEBHOOK_URL"), ("wecom", "WECOM_WEBHOOK_URL")):
            for bad in ("http://open.feishu.cn/open-apis/bot/v2/hook/private",
                        "https://open.feishu.cn@invalid.example/hook/private", "https://127.0.0.1/hook/private"):
                with self.assertRaisesRegex(ValueError, label) as err:
                    make_notifier(channel, {label: bad})
                self.assertNotIn("private", str(err.exception))

    @patch("quantdash_alerts.notify.build_opener")
    def test_redirect_is_rejected_and_not_echoed(self, opener):
        url = "https://open.feishu.cn/open-apis/bot/v2/hook/private"
        opener.return_value.open.side_effect = HTTPError(url, 302, "secret diagnostics", {}, None)
        self.assertIsNone(RejectRedirects().redirect_request(None, None, 302, None, {}, "https://invalid.example/"))
        with self.assertRaisesRegex(DeliveryError, "^HTTP 302$"):
            post_json(url, {})
        opener.return_value.open.assert_called_once()

    @patch("quantdash_alerts.scenarios.common.deliver", return_value=True)
    def test_live_alert_keeps_keyword_after_setup_test(self, deliver):
        with redirect_stdout(io.StringIO()):
            publish([Notice("AAPL.US 观察价", "AAPL.US 已到观察价")], ["notifier fixture"])
        self.assertIn("QuantDash", deliver.call_args.args[2])
