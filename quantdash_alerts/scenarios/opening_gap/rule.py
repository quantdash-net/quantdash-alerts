"""Gap versus a user-supplied previous-close reference near the morning open."""
from datetime import datetime
from ...config import decimal
from ...scenarios.common import configured_symbols, for_quote, only
from ...scenarios.market import exact_date, seconds_between


class Rule:
    def __init__(self, opts, cfg):
        only(opts, {"references", "gap_pct", "opening_window_seconds"})
        refs = opts.get("references")
        if not isinstance(refs, dict) or not refs:
            raise ValueError("开盘跳空提醒需要带日期的参考价")
        configured_symbols(cfg, refs)
        self.references = {}
        for sym, item in refs.items():
            if not isinstance(item, dict):
                raise ValueError("每项参考价须指定 target_session_date 和 previous_close")
            only(item, {"target_session_date", "previous_close"})
            self.references[sym] = (exact_date(item.get("target_session_date")),
                                    decimal(item.get("previous_close"), "previous_close", 0.000001, 1e12))
        self.threshold = decimal(opts.get("gap_pct", 2), "gap_pct", 0.01, 1000)
        self.window = decimal(opts.get("opening_window_seconds", 180), "opening_window_seconds", 5, 600)
        self.seen = set()

    def evaluate(self, market, ticks, now, error):
        for sym, tick in ticks.items():
            if sym not in self.references or sym in self.seen:
                continue
            day, ref = self.references[sym]
            if market.session(tick.stamp) != (day, 0):
                continue
            opening = datetime.combine(day, market.hours[0][0], tzinfo=market.zone)
            if not 0 <= seconds_between(tick.stamp, opening) <= self.window:
                continue
            self.seen.add(sym)
            move = (tick.price / ref - 1) * 100
            if abs(move) >= self.threshold - 1e-9:
                yield for_quote(market, tick, f"开盘后首笔采样较手填昨收 {move:+.2f}%（非精确开盘价）")
