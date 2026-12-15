"""Periodic watchlist digest, relative to the first observed sample in each session."""
from ...config import decimal
from ...scenarios.common import Notice, only
from ...scenarios.market import seconds_between


class Rule:
    def __init__(self, opts, cfg):
        only(opts, {"interval_seconds", "min_symbols", "top"})
        if any(m.all for m in cfg.markets.values()):
            raise ValueError("自选快报需要明确列出 symbols，不使用全市场模式")
        self.interval = decimal(opts.get("interval_seconds", 1800), "interval_seconds", max(30, cfg.poll), 21600)
        self.minimum = decimal(opts.get("min_symbols", 1), "min_symbols", 1, 5000)
        self.top = int(decimal(opts.get("top", 3), "top", 1, 5))
        self.base = {}
        self.then = None

    def evaluate(self, market, ticks, now, error):
        if not ticks:
            return
        self.then = self.then or now
        for sym, tick in ticks.items():
            self.base.setdefault(sym, tick.price)
        if len(ticks) < self.minimum or seconds_between(now, self.then) < self.interval:
            return
        self.then = now
        changes = [(sym, (q.price / self.base[sym] - 1) * 100) for sym, q in ticks.items()]
        up = sum(pct > 1e-9 for _, pct in changes)
        down = sum(pct < -1e-9 for _, pct in changes)
        top = sorted(changes, key=lambda item: (-abs(item[1]), item[0]))[:self.top]
        clock = market.local(now).strftime("%H:%M %Z")
        brief = "、".join(f"{sym} {change:+.2f}%" for sym, change in top)
        yield Notice(f"{market.name}｜自选快报",
                     f"{clock} {market.name} 自选快报：有效 {len(ticks)}/{len(market.symbols)}；"
                     f"{up} 涨/{down} 跌/{len(ticks) - up - down} 平；较本时段首次有效采样：{brief}")
