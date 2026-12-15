"""Market-specific session guard and conservative normalization for SDK quotes."""
from dataclasses import dataclass
from datetime import date, datetime, time, timezone
import re
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from ..model import number, parse_timestamp

SPECS = {
    "CN": ("CN_Stock", "Asia/Shanghai", "CNY",
           ((time(9, 30), time(11, 30)), (time(13), time(15)))),
    "HK": ("HK_Stock", "Asia/Hong_Kong", None,
           ((time(9, 30), time(12)), (time(13), time(16)))),
    "US": ("US_Stock", "America/New_York", "USD", ((time(9, 30), time(16)),)),
}
CODES = {
    "CN": r"[0-9]{6}\.(?:SH|SZ|BJ)",
    "HK": r"[0-9]{5}\.HK",
    "US": r"[A-Z][A-Z0-9-]{0,11}(?:\.[A-Z0-9]{1,5})?\.US",
}


def clean_symbol(symbol, market):
    return isinstance(symbol, str) and re.fullmatch(CODES[market], symbol) is not None


def local_zone(name):
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError, TypeError):
        raise ValueError("时区不可用；核对 IANA 时区名称，Windows 可安装 tzdata") from None


def exact_date(value):
    if not isinstance(value, str) or not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value):
        raise ValueError("日期必须为 YYYY-MM-DD")
    return date.fromisoformat(value)


def seconds_between(new, old):
    return new.timestamp() - old.timestamp()


@dataclass(frozen=True)
class Sample:
    symbol: str
    price: float
    stamp: datetime
    volume: float = None


class Market:
    def __init__(self, name, opts):
        if name not in SPECS or not isinstance(opts, dict):
            raise ValueError("markets 只接受 CN、HK、US 对象")
        if set(opts) - {"symbols", "all", "source_timezone", "closed_dates", "early_closes", "currencies"}:
            raise ValueError(f"{name} 市场配置包含未知字段")
        self.name = name
        self.universe, zone, self.default_currency, self.hours = SPECS[name]
        self.zone = local_zone(zone)
        tz = opts.get("source_timezone")
        self.source_zone = self.zone if tz == "market" else local_zone(tz) if tz is not None else None
        codes = opts.get("symbols", [])
        self.all = opts.get("all", False)
        if (not isinstance(codes, list) or not all(clean_symbol(code, name) for code in codes)
                or type(self.all) is not bool or self.all == bool(codes)):
            raise ValueError(f"{name} 必须配置有效 symbols，或仅设置 all:true")
        self.symbols = frozenset(codes)
        holidays = opts.get("closed_dates", [])
        early = opts.get("early_closes", {})
        if not isinstance(holidays, list) or not isinstance(early, dict):
            raise ValueError("closed_dates 应为列表，early_closes 应为日期和收盘时间的对象")
        self.closed = frozenset(exact_date(day) for day in holidays)
        self.closes = {}
        for day, cutoff in early.items():
            if not isinstance(cutoff, str) or not re.fullmatch(r"[0-9]{2}:[0-9]{2}", cutoff):
                raise ValueError("提前收盘必须为市场当地的 HH:MM")
            self.closes[exact_date(day)] = time.fromisoformat(cutoff)
        self.currencies = opts.get("currencies", {})
        if (not isinstance(self.currencies, dict) or any(not clean_symbol(sym, name)
                or cur not in ("CNY", "HKD", "USD") for sym, cur in self.currencies.items())):
            raise ValueError("currencies 须按股票代码填写 CNY、HKD 或 USD")

    def accepts(self, symbol):
        return clean_symbol(symbol, self.name) and (self.all or symbol in self.symbols)

    def currency(self, symbol):
        return self.currencies.get(symbol, self.default_currency) or "原币"

    def local(self, stamp):
        return stamp.astimezone(self.zone)

    def session(self, stamp):
        local = self.local(stamp)
        day, current = local.date(), local.time()
        if local.weekday() >= 5 or day in self.closed:
            return None
        cutoff = self.closes.get(day, time.max)
        for index, (start, end) in enumerate(self.hours):
            if start <= current < min(end, cutoff):
                return day, index
        return None

    def normalize(self, row):
        if not isinstance(row, dict):
            return None
        sym = row.get("symbol")
        price = number(row.get("last_price"))
        if not self.accepts(sym) or price is None or not 0 < price <= 1e12:
            return None
        stamp = self._timestamp(row)
        volume = number(row.get("volume"))
        if stamp is None:
            return None
        return Sample(sym, price, stamp, volume if volume is not None and 0 <= volume <= 1e18 else None)

    def _timestamp(self, row):
        # Aware ISO / epoch are self-describing. Naive timestamps require a declared feed convention.
        for field in ("timestamp", "quote_time", "trade_time"):
            value = row.get(field)
            text = str(value).strip().removesuffix(".0")
            if re.fullmatch(r"[0-9]{10}|[0-9]{13}|[0-9]{16}|[0-9]{19}", text):
                parsed = parse_timestamp(text)
                if parsed is not None:
                    return parsed.astimezone(timezone.utc)
            try:
                parsed = datetime.fromisoformat(text.removesuffix("Z") + ("+00:00" if text.endswith("Z") else ""))
                if "T" not in text and " " not in text:
                    continue
                if parsed.tzinfo is not None:
                    return parsed
                if self.source_zone is not None:
                    return parsed.replace(tzinfo=self.source_zone)
            except (ValueError, OverflowError):
                continue
        if self.source_zone is None:
            return None
        day = str(row.get("trade_date", "")).split(" ", 1)[0].removesuffix(".0")
        clock = str(row.get("trade_time", "")).removesuffix(".0")
        if re.fullmatch(r"[0-9]{8}", day):
            day = f"{day[:4]}-{day[4:6]}-{day[6:]}"
        if re.fullmatch(r"[0-9]{5,6}", clock):
            clock = clock.zfill(6)
            clock = f"{clock[:2]}:{clock[2:4]}:{clock[4:]}"
        if re.fullmatch(r"[0-9]{8,9}", clock):
            clock = clock.zfill(9)
            clock = f"{clock[:2]}:{clock[2:4]}:{clock[4:6]}.{clock[6:]}"
        try:
            return datetime.combine(exact_date(day), time.fromisoformat(clock), tzinfo=self.source_zone)
        except ValueError:
            return None


def fresh_quotes(market, rows, now, max_age):
    active = market.session(now)
    current = {}
    if active is None:
        return current
    for row in rows:
        tick = market.normalize(row)
        if tick is None or market.session(tick.stamp) != active:
            continue
        age = seconds_between(now, tick.stamp)
        prior = current.get(tick.symbol)
        if -3 <= age <= max_age and (prior is None or seconds_between(tick.stamp, prior.stamp) > 0):
            current[tick.symbol] = tick
    return current
