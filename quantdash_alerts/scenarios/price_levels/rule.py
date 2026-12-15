"""User-defined price crossings; never submits orders."""
from ...config import decimal
from ...scenarios.common import Threshold, configured_symbols, for_quote, only
from ...scenarios.market import seconds_between


class Rule:
    def __init__(self, opts, cfg):
        only(opts, {"targets", "notify_if_already_met", "max_crossing_gap_seconds", "cooldown_seconds"})
        raw = opts.get("targets")
        if not isinstance(raw, dict) or not raw:
            raise ValueError("到价提醒需要 targets")
        configured_symbols(cfg, raw)
        self.targets = {}
        for sym, levels in raw.items():
            if not isinstance(levels, dict) or not levels:
                raise ValueError("每个标的至少配置一个观察价")
            only(levels, {"buy_watch_at_or_below", "sell_watch_at_or_above"})
            self.targets[sym] = {key: decimal(value, key, 0.000001, 1e12) for key, value in levels.items()}
        self.starting = opts.get("notify_if_already_met", False)
        if type(self.starting) is not bool:
            raise ValueError("notify_if_already_met 必须为 true 或 false")
        self.gap = decimal(opts.get("max_crossing_gap_seconds", max(60, cfg.poll * 2)), "max_crossing_gap_seconds", cfg.poll, 600)
        self.fired = Threshold(decimal(opts.get("cooldown_seconds", 300), "cooldown_seconds", 0, 86400))
        self.previous = {}

    def evaluate(self, market, ticks, now, error):
        for symbol, targets in self.targets.items():
            tick = ticks.get(symbol)
            if tick is None:
                continue
            old = self.previous.get(symbol)
            age = seconds_between(tick.stamp, old.stamp) if old is not None else None
            if age is not None and age <= 0:
                continue
            self.previous[symbol] = tick
            for key, target in targets.items():
                label, op = ("买入观察价", "≤") if key.startswith("buy") else ("卖出观察价", "≥")
                crosses = lambda price: price <= target if op == "≤" else price >= target
                event = (symbol, key)
                if not crosses(tick.price):
                    self.fired.check(event, False, tick.stamp)
                    continue
                if age is None or age > self.gap:
                    matched = self.starting
                else:
                    matched = not crosses(old.price)
                if matched and self.fired.check(event, True, tick.stamp):
                    yield for_quote(market, tick, f"{label}已到（{op}{target:g}；仅提醒）")
