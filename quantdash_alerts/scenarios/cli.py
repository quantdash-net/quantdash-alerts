"""Run individual examples using a shared polling and notification runtime."""
import argparse
from datetime import datetime, time, timedelta, timezone
import importlib
import logging
from pathlib import Path
import time as sleeper

from ..notify import make_notifier
from .common import ProjectConfig, SourceFailure, fetch, now_utc, publish, read_config, sdk_client
from .market import Market, fresh_quotes

PROJECTS = {
    "intraday_moves": "多市场急涨急跌／放量",
    "price_levels": "单股买入/卖出观察价",
    "local_positions": "本地持仓浮盈／浮亏",
    "opening_gap": "开盘跳空（手填昨收）",
    "watchlist_digest": "自选池定时快报",
    "feed_health": "行情失联与恢复提醒",
}
EXAMPLES = Path(__file__).resolve().parent
SMOKE_SYMBOLS = {"CN": "600000.SH", "HK": "00700.HK", "US": "AAPL.US"}


def load_rule(name):
    return importlib.import_module(f".{name}.rule", package=__package__).Rule


class Sessions:
    def __init__(self, rule_cls, cfg):
        self.rule_cls, self.cfg = rule_cls, cfg
        self.instances = {}
        rule_cls(cfg.rule, cfg)  # Validate before looking up any live data.

    def evaluate(self, market, now, rows, error=None):
        current = market.session(now)
        if current is None:
            self.instances.pop(market.name, None)
            return []
        if market.name not in self.instances or self.instances[market.name][0] != current:
            self.instances[market.name] = (current, self.rule_cls(self.cfg.rule, self.cfg))
        rule = self.instances[market.name][1]
        ticks = fresh_quotes(market, rows, now, self.cfg.max_age)
        return list(rule.evaluate(market, ticks, now, error))


def demo(project):
    raw = read_config(EXAMPLES / project / "config.example.json")
    if project == "intraday_moves":
        # The synthetic fixture is known to carry cumulative session volume.
        raw["rule"]["volume_multiple"] = 3
    config = ProjectConfig(raw)
    session = Sessions(load_rule(project), config)
    print("以下为合成行情，仅本机预览，不请求行情接口、不发送通知。")
    all_notices = []
    for market in config.markets.values():
        base = datetime.combine(datetime(2026, 6, 30).date(), time(9, 30), tzinfo=market.zone)
        for i, (price, volume) in enumerate(zip((100, 97, 100, 106, 105, 103), (1000, 1100, 1200, 1600, 2100, 2700))):
            now = base + timedelta(seconds=30 * i)
            broken = project == "feed_health" and 1 <= i <= 3
            rows = [{"symbol": sym, "last_price": price, "timestamp": now.astimezone(timezone.utc).isoformat(),
                     "volume": volume} for sym in sorted(market.symbols)]
            all_notices.extend(session.evaluate(market, now, [] if broken else rows,
                                                "模拟接口不可用" if broken else None))
    publish(all_notices, ())
    return 0 if all_notices else 1


def monitor(project, cfg, send=False, once=False, source=None, clock=now_utc, sleep=sleeper.sleep,
            notifiers=None, status=False):
    sessions = Sessions(load_rule(project), cfg)
    if send and not cfg.channels:
        raise ValueError("发送前须在 channels 里明确选择通知目的地")
    channels = (tuple(notifiers) if notifiers is not None else tuple(make_notifier(ch) for ch in cfg.channels)) if send else ()
    source = source or sdk_client()
    failures = {}
    next_poll = {}
    last_status = {}

    def report(name, state):
        if status and last_status.get(name) != state:
            print(f"{name}：{state}", flush=True)
            last_status[name] = state

    while True:
        any_active = False
        notices = []
        had_error = False
        for name, market in cfg.markets.items():
            now = clock()
            if market.session(now) is None:
                report(name, "不在配置的交易时段；暂不请求行情。")
                sessions.evaluate(market, now, ())
                failures.pop(name, None)
                next_poll.pop(name, None)
                continue
            any_active = True
            if now.timestamp() < next_poll.get(name, 0):
                continue
            error = None
            try:
                rows = fetch(source, market)
                failures.pop(name, None)
                next_poll.pop(name, None)
            except SourceFailure as exc:
                rows, error = [], str(exc)
                had_error = True
                logging.warning("%s：%s", name, error)
                failures[name] = min(5, failures.get(name, 0) + 1)
                next_poll[name] = now.timestamp() + min(300, cfg.poll * 2 ** failures[name])
            received = clock()
            if (once or status) and not error:
                count = len(fresh_quotes(market, rows, received, cfg.max_age))
                if once:
                    print(f"{name} 本轮新鲜行情：{count} 只（一次轮询不足以验证窗口规则）")
                report(name, "已收到新鲜行情，等待符合规则的穿越。" if count else
                       "未收到可核验的新鲜行情；本轮不会触发到价提醒。")
            elif error:
                report(name, "行情请求失败，稍后再试；本轮不触发到价提醒。")
            notices.extend(sessions.evaluate(market, received, rows, error))
        if not any_active and once:
            print("当前不在配置的市场时段，没有请求行情。")
        delivery_result = publish(notices, channels)
        if once:
            return int(had_error or not delivery_result)
        sleep(cfg.poll)


def smoke(source=None):
    """One equity per market, no raw rows, credentials, prices or notifications in output."""
    source = source or sdk_client()
    bad = False
    for region, sym in SMOKE_SYMBOLS.items():
        market = Market(region, {"symbols": [sym]})
        try:
            rows = fetch(source, market)
            same = [r for r in rows if isinstance(r, dict) and r.get("symbol") == sym]
            aux = Market(region, {"symbols": [sym], "source_timezone": "market"})
            absolute = any(market.normalize(r) is not None for r in same)
            configured = any(aux.normalize(r) is not None for r in same)
            print(f"{region} {sym}：匹配行={len(same)}，含可解析绝对时间的有效快照={'有' if absolute else '无'}，"
                  f"以市场时区解析无时区字段={'有有效快照' if configured else '无有效快照'}")
            bad = bad or not configured
        except SourceFailure as exc:
            print(f"{region} {sym}：{exc}")
            bad = True
    return int(bad)


def main(argv=None):
    parser = argparse.ArgumentParser(description="QuantDash Alerts 独立场景")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("list", help="列出独立场景")
    demo_parser = commands.add_parser("demo", help="合成数据预览，不使用网络")
    demo_parser.add_argument("project", choices=PROJECTS)
    run = commands.add_parser("run", help="读取真实行情；默认只预览")
    run.add_argument("project", choices=PROJECTS)
    run.add_argument("--config", required=True)
    run.add_argument("--once", action="store_true")
    run.add_argument("--send", action="store_true", help="确认通过所配置渠道发送提醒")
    commands.add_parser("smoke", help="最小只读行情检查：三市场各一只，不发送通知")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    try:
        if args.command == "list":
            for name, title in PROJECTS.items():
                print(f"{name}\t{title}")
            return 0
        if args.command == "demo":
            return demo(args.project)
        if args.command == "smoke":
            return smoke()
        config = ProjectConfig(read_config(args.config))
        return monitor(args.project, config, args.send, args.once)
    except ValueError as exc:
        logging.error("%s", exc)
        return 2
    except KeyboardInterrupt:
        return 130
