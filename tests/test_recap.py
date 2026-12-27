"""Offline fixtures shaped like market-report v0.2.5; no external requests."""
from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime
import io
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from quantdash_alerts.cli import main
from quantdash_alerts.model import CN
from quantdash_alerts.notify import DeliveryError, make_notifier
from quantdash_alerts.recap import next_run, run_recap


NOW = datetime(2026, 12, 25, 19, 15, tzinfo=CN)
NAME = "QuantDash-market-report-2026-12-25.md"
REPORT = """# A 股收盘笔记｜2026-12-25　星期五

market-report v0.2.5

**请勿转发正文 PRIVATE_EDIT**

沪深两市成交 12,345.67 亿元。沪深北 5,423 只有效股票中，1,300 只高开，920 只高开后收跌。个股涨跌幅中位数为 +0.31%。

## 一　指数与日内走势

## 二　成交与市场广度

### 个股涨跌分布

上涨 3000 家，平盘 23 家，下跌 2400 家。990 家收盘低于开盘，1200 家低开后收涨。

## 三　市值风格与成交集中度

## 四　行业与题材

## 五　消息面｜当日要闻与市场影响

[资料](https://private.invalid/news)

## 六　短线情绪

触及涨停 100 家，收盘封住 90 家，炸板 10 家，炸板率 10.0%。跌停 4 家，触及跌停后收回 3 家。

## 七　下个交易日观察｜2026-12-28

## 附录 A　行业逐股记录

## 附录 B　短线梯队与晋级

## 附录 C　昨日涨停的 20 家逐股去向

## 附录 D　触板未封的 10 家

## 附录 E　题材统计

## 附录 F　涨停完整名单 · 90 家

## 附录 G　跌停完整名单 · 4 家

## 数据来源及口径

QuantDash · CN_Stock、标的限价、未复权日线及分钟线。北京时间。数据采样 2026-12-25T16:22:55+08:00。快照 5500 行，有效 5423 家，限价缺失或冲突 0 家。题材核对日 2026-12-25。

## 题材逐股清单

## 标签资料

[〔1〕600001.SH 所属板块](https://private.invalid/tags)
"""


class RecapTest(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.report = self.folder / NAME
        self.report.write_text(REPORT, encoding="utf-8")
        self.output = io.StringIO()
        for ctx in (redirect_stdout(self.output), redirect_stderr(self.output)):
            ctx.__enter__()
            self.addCleanup(ctx.__exit__, None, None, None)
        clock = patch("quantdash_alerts.recap.datetime", wraps=datetime)
        self.clock = clock.start()
        self.clock.now.return_value = NOW
        self.addCleanup(clock.stop)
        factory = patch("quantdash_alerts.recap.make_notifier")
        self.make = factory.start()
        self.addCleanup(factory.stop)
        self.args = ["recap", "--dir", folder.name, "--channel", "weixin"]

    def test_default_preview_uses_no_credentials_or_state(self):
        self.assertEqual(main(self.args), 0)
        self.make.assert_not_called()
        self.assertEqual(list(self.folder.iterdir()), [self.report])
        output = self.output.getvalue()
        self.assertIn("12,345.67 亿元", output)
        self.assertIn("上涨 3000 家", output)
        self.assertIn("16:22", output)
        self.assertNotIn("PRIVATE_EDIT", output)
        self.assertNotIn("https:", output)
        self.assertNotIn("600001", output)

    def test_exact_flag_only_no_credential_echo(self):
        for extra in (["--sen"], ["--channel", "https://private.invalid/SECRET"], ["--send", "SECRET"]):
            with self.assertRaises(SystemExit):
                main(self.args + extra)
        self.assertNotIn("SECRET", self.output.getvalue())
        self.make.assert_not_called()

    def test_three_platform_payloads_and_no_duplicates(self):
        env = {
            "SERVERCHAN_SEND_KEY": "SCT123FAKE",
            "WECOM_WEBHOOK_URL": "https://qyapi.weixin.qq.com/cgi-bin/webhook/send?key=fake",
            "FEISHU_WEBHOOK_URL": "https://open.feishu.cn/open-apis/bot/v2/hook/fake",
        }
        post = Mock(return_value={"code": 0, "errcode": 0})
        self.make.side_effect = lambda channel: make_notifier(channel, env, post)
        for channel in ("weixin", "wecom", "feishu"):
            for _ in range(2):
                self.assertEqual(main(self.args[:-1] + [channel, "--send"]), 0)
        self.assertEqual(post.call_count, 3)
        for args, _ in post.call_args_list:
            payload = str(args[1])
            self.assertIn("涨停 90 家", payload)
            self.assertIn("QuantDash", payload)
            self.assertNotIn("PRIVATE_EDIT", payload)
            self.assertNotIn("https:", payload)
            self.assertLess(len(payload.encode()), 2048)
        self.assertEqual(len(list(self.folder.glob("*.lock"))), 3)
        for value in env.values():
            self.assertNotIn(value, self.output.getvalue())

    def test_timeout_does_not_retry_or_leak_and_blocks_later_run(self):
        send = self.make.return_value.send_once
        send.side_effect = DeliveryError("https://private.invalid/SECRET", retry_after=1)
        self.assertEqual(main(self.args + ["--send"]), 1)
        self.assertEqual(main(self.args + ["--send"]), 0)
        send.assert_called_once()
        self.assertNotIn("SECRET", self.output.getvalue())

    def test_invalid_webhook_never_reserves_or_posts(self):
        post = Mock()
        env = {"WECOM_WEBHOOK_URL": "https://private.invalid/SECRET"}
        self.make.side_effect = lambda channel: make_notifier(channel, env, post)
        self.assertEqual(run_recap(self.folder, "wecom", send=True), 2)
        self.assertEqual(list(self.folder.iterdir()), [self.report])
        self.assertNotIn("SECRET", self.output.getvalue())
        post.assert_not_called()

    def test_no_fallback_to_drafts_yesterday_or_html(self):
        self.report.rename(self.folder / NAME.replace(".md", "-draft.md"))
        for alt in (NAME.replace("25", "24"), NAME.replace(".md", ".html")):
            (self.folder / alt).write_text(REPORT, encoding="utf-8")
        self.assertEqual(main(self.args + ["--send"]), 0)
        self.make.assert_not_called()

    def test_stale_conflicting_or_untrusted_markdown_is_rejected(self):
        for old, new in (
            ("星期五", "星期六"), ("v0.2.5", "v0.2.6"), ("PRIVATE_EDIT", "**草稿**"),
            ("PRIVATE_EDIT", "演示版"), ("PRIVATE_EDIT", "模拟行情"), ("PRIVATE_EDIT", "DEMO"),
            ("12-25T16", "12-24T16"), ("12-25T16", "12-25T14"), ("12-25T16", "12-25T20"),
            ("上涨 3000", "上涨 2999"), ("炸板 10", "炸板 11"),
            ("12,345.67", "https://private.invalid/SECRET"), ("## 标签资料", "缺失"),
        ):
            with self.subTest(old=old, new=new):
                self.report.write_text(REPORT.replace(old, new), encoding="utf-8")
                self.assertEqual(main(self.args + ["--send"]), 2)
        self.make.assert_not_called()
        self.assertNotIn("SECRET", self.output.getvalue())

    def test_closed_hours_and_weekend(self):
        for now in (NOW.replace(hour=14), NOW.replace(day=26)):
            self.clock.now.return_value = now
            self.assertEqual(main(self.args + ["--send"]), 0)
        self.make.assert_not_called()

    def test_schedule_rejects_ambiguous_times_and_skips_weekend(self):
        with patch("quantdash_alerts.recap.time.sleep") as sleep:
            for at in ("", "15:09", "15:60", "15:1", "24:00", "18:30:00", "18:30+08:00"):
                self.assertEqual(main(self.args + ["--at", at, "--send"]), 2)
            sleep.assert_not_called()
        self.make.assert_not_called()
        self.assertEqual(next_run(NOW, "23:59"), NOW.replace(hour=23, minute=59))
        self.assertEqual(next_run(NOW, "19:15"), NOW.replace(day=28))
        self.assertEqual(next_run(NOW, "15:10"), NOW.replace(day=28, hour=15, minute=10))
        self.assertEqual(next_run(NOW.replace(day=26), "19:15"), NOW.replace(day=28))

    def test_schedule_waits_previews_and_stops_without_notification_access(self):
        start = NOW.replace(minute=14, second=58)
        self.clock.now.side_effect = [start, start, NOW, NOW, NOW, NOW]
        with patch("quantdash_alerts.recap.time.sleep", side_effect=[None, KeyboardInterrupt]) as sleep:
            self.assertEqual(main(self.args + ["--at", "19:15"]), 130)
        self.assertEqual(sleep.call_args_list[0].args, (2.0,))
        self.assertIn("2026-12-28 19:15", self.output.getvalue())
        self.assertEqual(self.output.getvalue().count("本机预览"), 1)
        self.make.assert_not_called()

    def test_schedule_explicit_send_once_then_waits_for_next_day(self):
        start = NOW.replace(minute=14, second=30)
        self.clock.now.side_effect = [start, start, NOW, NOW, NOW, NOW]
        with patch("quantdash_alerts.recap.time.sleep", side_effect=[None, KeyboardInterrupt]):
            self.assertEqual(main(self.args + ["--at", "19:15", "--send"]), 130)
        self.make.return_value.send_once.assert_called_once()
        self.assertIn("2026-12-28 19:15", self.output.getvalue())

    def test_no_catch_up_when_started_late_or_awakened_after_slot(self):
        before, late = NOW.replace(minute=14), NOW.replace(minute=16)
        self.clock.now.side_effect = [before, before, late, late, late]
        with patch("quantdash_alerts.recap.time.sleep", side_effect=[None, KeyboardInterrupt]):
            self.assertEqual(main(self.args + ["--at", "19:15", "--send"]), 130)
        self.clock.now.side_effect = [late, late]
        with patch("quantdash_alerts.recap.time.sleep", side_effect=KeyboardInterrupt):
            self.assertEqual(main(self.args + ["--at", "19:15", "--send"]), 130)
        self.make.assert_not_called()

    def test_no_web_input_or_symlink(self):
        self.assertEqual(run_recap("https://private.invalid/SECRET", "weixin", send=True), 2)
        self.assertNotIn("SECRET", self.output.getvalue())
        target = self.report.rename(self.folder / "other.md")
        try:
            self.report.symlink_to(target)
        except OSError:
            self.skipTest("symlinks unavailable")
        self.assertEqual(main(self.args + ["--send"]), 2)
        self.make.assert_not_called()
