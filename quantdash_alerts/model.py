"""Normalize SDK rows and independently evaluate each alert rule."""
from collections import defaultdict, deque
from dataclasses import dataclass
from datetime import datetime, time, timedelta, timezone
import math
from typing import Iterable, Optional

CN = timezone(timedelta(hours=8), "Asia/Shanghai")
SESSIONS = ((time(9, 30), time(11, 30)), (time(13), time(15)))


def session(stamp):
    local = stamp.astimezone(CN)
    if local.weekday() < 5:
        for index, (start, end) in enumerate(SESSIONS):
            if start <= local.time() <= end:
                return local.date(), index
    return None


def number(value):
    if isinstance(value, bool):
        return None
    try:
        result = float(value)
        return result if math.isfinite(result) else None
    except (ValueError, TypeError, OverflowError):
        return None


def parse_timestamp(value):
    if str(value).strip().lower() in ("", "none", "nat", "nan", "<na>"):
        return None
    if isinstance(value, datetime):
        stamp = value
    else:
        text = str(value).strip()
        try:
            if len(text) == 14 and text.isdigit():
                stamp = datetime.strptime(text, "%Y%m%d%H%M%S")
            else:
                stamp = datetime.fromisoformat(
                    text[:-1] + "+00:00" if text.endswith("Z") else text
                )
        except ValueError:
            epoch = number(value)
            if epoch is None or epoch < 946684800:
                return None
            while epoch >= 1e11:
                epoch /= 1000
            try:
                stamp = datetime.fromtimestamp(epoch, timezone.utc)
            except (OverflowError, ValueError, OSError):
                return None
    try:
        return stamp.replace(tzinfo=CN) if stamp.tzinfo is None else stamp.astimezone(CN)
    except (ValueError, OverflowError):
        return None


def quote_timestamp(row):
    date_text = str(row.get("trade_date", "")).strip().split(" ")[0].removesuffix(".0")
    if len(date_text) == 8 and date_text.isdigit():
        date_text = f"{date_text[:4]}-{date_text[4:6]}-{date_text[6:]}"
    clock_text = str(row.get("trade_time", "")).strip()
    if date_text:
        compact = clock_text.removesuffix(".0")
        if compact.isdigit() and len(compact) in (5, 6):
            compact = compact.zfill(6)
            clock_text = f"{compact[:2]}:{compact[2:4]}:{compact[4:]}"
        elif compact.isdigit() and len(compact) in (8, 9):
            compact = compact.zfill(9)
            clock_text = f"{compact[:2]}:{compact[2:4]}:{compact[4:6]}.{compact[6:]}"
        if ":" in clock_text and " " not in clock_text and "T" not in clock_text:
            stamp = parse_timestamp(f"{date_text}T{clock_text}")
            if stamp is not None:
                return stamp
    for field in ("quote_time", "timestamp", "trade_time"):
        stamp = parse_timestamp(row.get(field))
        if stamp is not None:
            return stamp
    return None


@dataclass(frozen=True)
class Quote:
    symbol: str
    name: str
    price: float
    stamp: datetime
    volume: Optional[float] = None

    @classmethod
    def from_row(cls, row):
        if not isinstance(row, dict):
            return None
        symbol = str(row.get("symbol", "")).strip().upper()
        price, volume = number(row.get("last_price")), number(row.get("volume"))
        stamp = quote_timestamp(row)
        if not is_symbol(symbol) or price is None or price <= 0 or stamp is None:
            return None
        raw_name = row.get("ext.name")
        if str(raw_name).strip().lower() in ("", "nan", "none", "<na>", "nat"):
            raw_name = row.get("name", symbol)
        name = " ".join(str(raw_name).split())[:30]
        if name.lower() in ("", "nan", "none", "<na>", "nat"):
            name = symbol
        return cls(symbol, name, price, stamp, volume if volume is not None and volume >= 0 else None)


def is_symbol(text):
    code, _, market = text.partition(".")
    return len(code) == 6 and code.isascii() and code.isdigit() and market in ("SH", "SZ", "BJ")


@dataclass(frozen=True)
class Alert:
    quote: Quote
    reason: str

    def title(self):
        return f"{self.quote.name}｜{self.reason}"

    def line(self):
        quote = self.quote
        return (f"{quote.stamp.astimezone(CN):%H:%M:%S} "
                f"{quote.symbol} {quote.name}｜{self.reason}｜现价 {quote.price:.2f}")


class Rules:
    def __init__(self, config):
        self.config = config
        self.current_session = None
        self.history = defaultdict(deque)
        self.latest = {}
        self.active = {}
        self.last_alert = {}
        self.window = timedelta(minutes=config.window_minutes)
        self.tolerance = timedelta(seconds=config.alignment_seconds)

    def scan(self, quotes: Iterable[Quote], now):
        current = session(now)
        if current != self.current_session:
            self.current_session = current
            self.history.clear()
            self.latest.clear()
            self.active.clear()
            self.last_alert.clear()
        if not current:
            return []
        by_symbol = {}
        for quote in quotes:
            age = (now - quote.stamp).total_seconds()
            if session(quote.stamp) != current or age < -3 or age > self.config.max_quote_age_seconds:
                continue
            previous = by_symbol.get(quote.symbol)
            if previous is None or quote.stamp > previous.stamp:
                by_symbol[quote.symbol] = quote
        alerts = []
        for quote in by_symbol.values():
            latest = self.latest.get(quote.symbol)
            if latest is not None and quote.stamp <= latest:
                continue
            self.latest[quote.symbol] = quote.stamp
            alerts.extend(self._tick(quote))
        return alerts

    def _tick(self, quote):
        config = self.config
        history = self.history[quote.symbol]
        stop = quote.stamp - self.window * 2 - self.tolerance
        while history and history[0].stamp < stop:
            history.popleft()
        previous = next((x for x in reversed(history) if x.stamp <= quote.stamp - self.window), None)
        earlier = next((x for x in reversed(history) if x.stamp <= quote.stamp - self.window * 2), None)
        if history and history[-1].volume is not None and quote.volume is not None:
            if quote.volume < history[-1].volume:
                history.clear()
                previous = earlier = None
        history.append(quote)
        if previous and quote.stamp - self.window - previous.stamp > self.tolerance:
            previous = None
        if earlier and quote.stamp - self.window * 2 - earlier.stamp > self.tolerance:
            earlier = None

        window = config.window_minutes
        conditions = []
        if previous:
            move = (quote.price / previous.price - 1) * 100
            if config.rise_pct is not None:
                conditions.append(("rise", move + 1e-9 >= config.rise_pct, f"{window:g}分钟上涨 {move:.2f}%"))
            if config.fall_pct is not None:
                conditions.append(("fall", move - 1e-9 <= -config.fall_pct, f"{window:g}分钟下跌 {abs(move):.2f}%"))
        if config.volume_ratio is not None and earlier and previous:
            if all(x.volume is not None for x in (earlier, previous, quote)):
                baseline = previous.volume - earlier.volume
                recent = quote.volume - previous.volume
                if baseline >= config.min_baseline_volume and recent >= 0:
                    old_seconds = (previous.stamp - earlier.stamp).total_seconds()
                    new_seconds = (quote.stamp - previous.stamp).total_seconds()
                    ratio = (recent / new_seconds) / (baseline / old_seconds)
                    conditions.append(("volume", ratio >= config.volume_ratio, f"{window:g}分钟成交速率为前一窗口 {ratio:.2f} 倍"))
        for direction, op in (("above", ">="), ("below", "<=")):
            target = config.targets.get(quote.symbol, {}).get(direction)
            if target is not None:
                matched = quote.price >= target if direction == "above" else quote.price <= target
                conditions.append((direction, matched, f"到价 {op} {target:g} 元"))

        alerts = []
        for rule, matched, reason in conditions:
            key = (quote.symbol, rule)
            if not matched:
                self.active.pop(key, None)
            elif not self.active.get(key):
                last = self.last_alert.get(key)
                if last is None or (quote.stamp - last).total_seconds() >= config.cooldown_seconds:
                    self.active[key] = True
                    self.last_alert[key] = quote.stamp
                    alerts.append(Alert(quote, reason))
        return alerts
