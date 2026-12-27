"""Command line entry points for offline demo, setup, and monitoring."""
import argparse
from datetime import datetime, timedelta
import logging
import os
import sys
import time

from .config import CHANNELS, Config
from .model import CN, Quote, Rules, session
from .notify import alert_message, deliver, make_notifier


class SourceError(Exception):
    pass


class _AlertsParser(argparse.ArgumentParser):
    def error(self, message):
        # A misplaced webhook or key must not be echoed to a scheduled task's log.
        if self.prog.endswith(" recap") or getattr(self, "_redact_recap", False):
            message = "复盘参数无效，请查看 recap --help。凭据仅通过环境变量提供。"
        super().error(message)


class SDKSource:
    def __init__(self, cfg):
        if not os.environ.get("QUANTDASH_API_KEY", "").strip():
            raise ValueError("请设置环境变量 QUANTDASH_API_KEY")
        try:
            from quantdash import QuantDash
        except ImportError:
            raise ValueError("请运行 python -m pip install -r requirements.txt 安装 QuantDash SDK") from None
        try:
            self.client = QuantDash()
        except Exception:
            raise ValueError("QuantDash SDK 初始化失败，请检查 API Key 与 SDK 安装") from None
        self.params = {"universes": "CN_Stock"} if cfg.scope == "all" else {"symbols": list(cfg.symbols)}

    def quotes(self):
        try:
            frame = self.client.quotes.get(**self.params, to_dataframe=True)
            rows = frame.to_dict("records")
        except Exception as exc:
            status = getattr(getattr(exc, "response", None), "status_code", None)
            status = status if type(status) is int and 400 <= status <= 599 else None
            raise SourceError(f"行情请求失败（HTTP {status}）" if status else "行情请求失败，请检查网络与 API 权限") from None
        quotes = [quote for row in rows if (quote := Quote.from_row(row)) is not None]
        if rows and not quotes:
            raise SourceError("行情缺少有效的标的、价格或时间戳；本轮跳过")
        return quotes, len(rows) - len(quotes)


def poll(source, rules, notifiers, now_fn):
    quotes, invalid = source.quotes()
    now = now_fn()
    cfg = rules.config
    if now.date() in cfg.closed_dates or session(now) is None:
        return True
    if invalid:
        logging.warning("跳过 %d 条缺少必要字段的行情", invalid)
    current = session(now)
    fresh = [quote for quote in quotes if session(quote.stamp) == current
             and -3 <= (now - quote.stamp).total_seconds() <= cfg.max_quote_age_seconds]
    if not fresh:
        logging.warning("没有符合时段和新鲜度要求的行情；本轮无推送")
        return False
    if cfg.scope == "watchlist":
        expected = set(cfg.symbols)
        fresh = [quote for quote in fresh if quote.symbol in expected]
        missing = expected - {quote.symbol for quote in fresh}
        if missing:
            logging.warning("%d 只自选股本轮无新鲜行情", len(missing))
    alerts = rules.scan(fresh, now)
    for alert in alerts:
        logging.info("%s", alert.line())
    if not alerts:
        logging.debug("本轮检查 %d 条行情，无新提醒", len(fresh))
        return bool(fresh)
    return deliver(notifiers, *alert_message(alerts))


def run(config, source, notifiers, once=False, now_fn=lambda: datetime.now(CN), sleep=time.sleep):
    rules, failures = Rules(config), 0
    while True:
        now = now_fn()
        wait = config.poll_seconds
        if now.date() in config.closed_dates or session(now) is None:
            if once:
                logging.info("当前不在配置的监控时段，未请求行情")
                return 0
            wait = min(60, max(5, wait))
        else:
            try:
                ok = poll(source, rules, notifiers, now_fn)
                failures = 0
                if once:
                    return 0 if ok else 1
            except SourceError as exc:
                logging.warning("%s", exc)
                if once:
                    return 1
                failures = min(failures + 1, 5)
                wait = max(wait, min(300, config.poll_seconds * 2 ** failures))
        sleep(wait)


def demo():
    config = Config.from_dict({"symbols": ["600000.SH"], "window_minutes": 1,
                              "targets": {"600000.SH": {"above": 10.4}}})
    rules = Rules(config)
    start = datetime(2026, 6, 30, 9, 30, tzinfo=CN)
    alerts = []
    for offset, price, volume in ((0, 10, 1000), (30, 10, 1150), (60, 10, 1300),
                                  (90, 10.1, 1600), (120, 10.5, 2400)):
        now = start + timedelta(seconds=offset)
        alerts.extend(rules.scan([Quote("600000.SH", "示例股份", price, now, volume)], now))
    print("离线演示：以下行情为模拟数据，不调用 API 或发消息。")
    for alert in alerts:
        print(alert.line())
    return 0 if len(alerts) == 3 else 1


def main(argv=None):
    parser = _AlertsParser(prog="quantdash-alerts", description="QuantDash A 股盘中异动提醒")
    parser._redact_recap = "recap" in (sys.argv[1:] if argv is None else argv)
    sub = parser.add_subparsers(required=True, dest="action")
    sub.add_parser("demo", help="离线演示，不调用任何外部接口")
    wizard = sub.add_parser("setup", help="A 股、港股、美股单股到价提醒向导")
    wizard.add_argument("--preview", action="store_true", help="只预览模拟提醒；不读取密钥、不联网")
    notify = sub.add_parser("test", help="发送一条测试通知，不消耗行情 API 调用")
    notify.add_argument("channel", choices=CHANNELS)
    recap = sub.add_parser("recap", allow_abbrev=False, help="预览或定时推送正式复盘摘要，明确加 --send 才发送")
    recap.add_argument("--dir", required=True, help="market-report 正式 Markdown 所在的本机目录")
    recap.add_argument("--channel", required=True, choices=("weixin", "wecom", "feishu"))
    recap.add_argument("--at", metavar="HH:MM", help="保持前台运行，周一至周五北京时间 15:10 至 23:59，默认只检查一次")
    recap.add_argument("--send", action="store_true", help="通过选定渠道尝试发送一次，默认仅本机预览")
    monitor = sub.add_parser("run", help="运行盘中监控")
    monitor.add_argument("--config", default="config.json", help="非密钥 JSON 配置路径")
    monitor.add_argument("--dry-run", action="store_true", help="查询真实行情，但仅记录日志，不发送通知")
    monitor.add_argument("--once", action="store_true", help="只轮询一次；不足以积累窗口类规则的历史数据")
    monitor.add_argument("--debug", action="store_true", help="显示每轮处理条数，不打印凭据")
    args = parser.parse_args(argv)

    logging.basicConfig(level=logging.DEBUG if getattr(args, "debug", False) else logging.INFO,
                        format="%(asctime)s %(levelname)s %(message)s")
    try:
        if args.action == "demo":
            return demo()
        if args.action == "setup":
            from .setup import setup
            try:
                return setup(preview_only=args.preview)
            except EOFError:
                raise ValueError("输入已结束，未启动监控。") from None
        if args.action == "test":
            return 0 if deliver([make_notifier(args.channel)], "QuantDash｜测试通知", "这是一条接入测试，不含行情。") else 1
        if args.action == "recap":
            from .recap import run_recap, schedule
            if args.at is not None:
                return schedule(args.dir, args.channel, args.at, send=args.send)
            return run_recap(args.dir, args.channel, send=args.send)
        config = Config.from_file(args.config)
        if not args.dry_run and not config.channels:
            raise ValueError("请在 channels 选择通知渠道，或加 --dry-run 只看日志")
        notifiers = [] if args.dry_run else [make_notifier(name) for name in config.channels]
        logging.info("监控已启动：%s，轮询间隔 %g 秒；%s",
                     "全 A 股" if config.scope == "all" else f"{len(config.symbols)} 只自选股",
                     config.poll_seconds, "只记日志" if args.dry_run else "、".join(config.channels))
        return run(config, SDKSource(config), notifiers, args.once)
    except ValueError as exc:
        logging.error("%s", exc)
        return 2
    except KeyboardInterrupt:
        logging.info("监控已停止")
        return 130
