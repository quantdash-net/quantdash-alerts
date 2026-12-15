"""Data health, not broker account activity or claims of exchange outages."""
from ...config import decimal
from ...scenarios.common import Notice, only


class Rule:
    def __init__(self, opts, cfg):
        only(opts, {"consecutive_polls"})
        threshold = decimal(opts.get("consecutive_polls", 3), "consecutive_polls", 1, 20)
        if threshold != int(threshold):
            raise ValueError("consecutive_polls 必须是整数")
        self.threshold = int(threshold)
        self.count = 0
        self.alerting = False

    def evaluate(self, market, ticks, now, error):
        missing = len(market.symbols - set(ticks))
        if error or not ticks or missing:
            self.count += 1
            if self.count >= self.threshold and not self.alerting:
                self.alerting = True
                label = error or (f"{missing} 只自选股缺少新鲜行情" if missing else "无新鲜行情")
                yield Notice(f"{market.name}｜行情数据异常",
                             f"{market.name} 连续 {self.count} 次检查异常：{label}；不是停牌或交易所故障判定。")
        else:
            if self.alerting:
                yield Notice(f"{market.name}｜行情数据恢复", f"{market.name} 已重新获得配置要求的新鲜行情。")
            self.alerting = False
            self.count = 0
