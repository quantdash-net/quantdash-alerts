"""Local long position thresholds using individual security currency."""
from ...config import decimal
from ...scenarios.common import Threshold, configured_symbols, for_quote, only


class Rule:
    def __init__(self, opts, cfg):
        only(opts, {"positions", "cooldown_seconds"})
        raw = opts.get("positions")
        if not isinstance(raw, dict) or not raw:
            raise ValueError("模拟持仓提醒需要 positions")
        configured_symbols(cfg, raw)
        self.positions = {}
        for sym, p in raw.items():
            if not isinstance(p, dict):
                raise ValueError("持仓需指定 quantity、unit_cost 和阈值")
            only(p, {"quantity", "unit_cost", "loss_pct", "gain_pct"})
            values = tuple(decimal(p.get(field), field, low, high, nullable=nullable)
                           for field, low, high, nullable in (
                ("quantity", 0.000001, 1e12, False), ("unit_cost", 0.000001, 1e12, False),
                ("loss_pct", 0.01, 100, True), ("gain_pct", 0.01, 1e5, True)))
            if values[2:] == (None, None):
                raise ValueError("每个持仓至少指定一个浮盈/浮亏阈值")
            self.positions[sym] = values
        self.fired = Threshold(decimal(opts.get("cooldown_seconds", 300), "cooldown_seconds", 0, 86400))

    def evaluate(self, market, ticks, now, error):
        for sym, (size, cost, loss, gain) in self.positions.items():
            tick = ticks.get(sym)
            if tick is None:
                continue
            amount, change = (tick.price - cost) * size, (tick.price / cost - 1) * 100
            for name, threshold, sign in (("浮亏", loss, -1), ("浮盈", gain, 1)):
                if threshold is not None and self.fired.check((sym, name), change * sign >= threshold - 1e-9, tick.stamp):
                    info = f"本地持仓{name} {change:+.2f}%（{amount:+,.2f} {market.currency(sym)}，不含费用）"
                    yield for_quote(market, tick, info)
