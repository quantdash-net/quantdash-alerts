"""Cross-market rapid moves and optional relative volume alerts."""
from collections import defaultdict, deque

from ...config import decimal
from ...scenarios.common import Threshold, for_quote, only
from ...scenarios.market import seconds_between


class Rule:
    def __init__(self, opts, cfg):
        only(opts, {"window_seconds", "move_pct", "volume_multiple", "min_base_volume", "cooldown_seconds"})
        self.window = decimal(opts.get("window_seconds", 180), "window_seconds", cfg.poll * 2, 3600)
        self.slack = min(cfg.poll * 2, self.window / 2)
        self.change = decimal(opts.get("move_pct", 2), "move_pct", 0.01, 100)
        self.multiple = decimal(opts.get("volume_multiple"), "volume_multiple", 1.01, 1000, nullable=True)
        self.volume_min = decimal(opts.get("min_base_volume", 100), "min_base_volume", 1, 1e18)
        self.fired = Threshold(decimal(opts.get("cooldown_seconds", 300), "cooldown_seconds", 0, 86400))
        self.points = defaultdict(deque)

    def evaluate(self, market, ticks, now, error):
        for tick in ticks.values():
            data = self.points[tick.symbol]
            if data and seconds_between(tick.stamp, data[-1].stamp) <= 0:
                continue
            while data and seconds_between(tick.stamp, data[0].stamp) > self.window * 2 + self.slack:
                data.popleft()
            data.append(tick)
            points = list(data)
            match = lambda target: next((i for i in range(len(points) - 2, -1, -1)
                                         if target <= seconds_between(tick.stamp, points[i].stamp) <= target + self.slack), None)
            previous = match(self.window)
            if previous is None:
                continue
            prior = points[previous]
            move = (tick.price / prior.price - 1) * 100
            for direction, condition in (("急涨", move >= self.change - 1e-9), ("急跌", move <= -self.change + 1e-9)):
                if self.fired.check((tick.symbol, direction), condition, tick.stamp):
                    yield for_quote(market, tick, f"{direction} {move:+.2f}%（约 {self.window:g} 秒）")
            earlier = match(self.window * 2)
            if self.multiple is None or earlier is None:
                continue
            oldest = points[earlier]
            volume = [q.volume for q in points[earlier:]]
            if not all(v is not None for v in volume) or any(a > b for a, b in zip(volume, volume[1:])):
                continue
            base = prior.volume - oldest.volume
            if base < self.volume_min:
                continue
            rate = (tick.volume - prior.volume) / seconds_between(tick.stamp, prior.stamp)
            older_rate = base / seconds_between(prior.stamp, oldest.stamp)
            multiple = rate / older_rate
            if self.fired.check((tick.symbol, "volume"), multiple >= self.multiple, tick.stamp):
                yield for_quote(market, tick, f"成交速率放大 {multiple:.2f} 倍（累计量差分）")
