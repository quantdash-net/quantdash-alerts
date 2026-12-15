"""Settings are non-secret JSON; credentials are read only from the environment."""
from dataclasses import dataclass
import json
from pathlib import Path
from typing import Optional

from .model import is_symbol, number

CHANNELS = ("weixin", "wecom", "feishu", "telegram")


def decimal(value, key, low, high, nullable=False):
    if nullable and value is None:
        return None
    result = number(value)
    if result is None or not low <= result <= high:
        raise ValueError(f"{key} 必须在 {low:g} 到 {high:g} 之间")
    return result


@dataclass(frozen=True)
class Config:
    scope: str
    symbols: tuple
    channels: tuple
    poll_seconds: float
    max_quote_age_seconds: float
    window_minutes: float
    alignment_seconds: float
    rise_pct: Optional[float]
    fall_pct: Optional[float]
    volume_ratio: Optional[float]
    min_baseline_volume: float
    cooldown_seconds: float
    targets: dict
    closed_dates: frozenset

    @classmethod
    def from_dict(cls, obj):
        if not isinstance(obj, dict):
            raise ValueError("配置必须是 JSON 对象")
        unknown = set(obj) - set(cls.__annotations__)
        if unknown:
            raise ValueError("配置有未知字段；请参考 .example.json")
        scope = obj.get("scope", "watchlist")
        if scope not in ("watchlist", "all"):
            raise ValueError("scope 必须是 watchlist 或 all")
        symbols = obj.get("symbols", [])
        if not isinstance(symbols, list) or any(not isinstance(x, str) for x in symbols):
            raise ValueError("symbols 必须是字符串列表")
        symbols = tuple(dict.fromkeys(x.strip().upper() for x in symbols))
        if (scope == "watchlist" and not symbols) or any(not is_symbol(x) for x in symbols):
            raise ValueError("自选股代码须包含交易所后缀，例如 600000.SH")
        channels = obj.get("channels", [])
        if not isinstance(channels, list) or any(not isinstance(x, str) or x not in CHANNELS for x in channels):
            raise ValueError("channels 仅接受 weixin、wecom、feishu、telegram")
        targets = obj.get("targets", {})
        if not isinstance(targets, dict):
            raise ValueError("targets 必须是 JSON 对象")
        parsed_targets = {}
        for raw_symbol, values in targets.items():
            symbol = raw_symbol.strip().upper()
            if not is_symbol(symbol) or not isinstance(values, dict) or not values or set(values) - {"above", "below"}:
                raise ValueError("targets 必须按股票代码配置 above 或 below")
            if scope == "watchlist" and symbol not in symbols:
                raise ValueError("targets 中的股票必须加入 symbols")
            parsed_targets[symbol] = {k: decimal(v, "目标价", 0.001, 1e8) for k, v in values.items()}
        dates = obj.get("closed_dates", [])
        from datetime import date
        if not isinstance(dates, list):
            raise ValueError("closed_dates 必须是 YYYY-MM-DD 日期列表")
        try:
            closed_dates = frozenset(date.fromisoformat(x) for x in dates)
        except (ValueError, TypeError):
            raise ValueError("closed_dates 必须是 YYYY-MM-DD 日期列表") from None
        poll = decimal(obj.get("poll_seconds", 15), "poll_seconds", 2, 300)
        window = decimal(obj.get("window_minutes", 3), "window_minutes", 1, 60)
        tolerance = decimal(obj.get("alignment_seconds", min(poll * 2, window * 60 / 3)),
                            "alignment_seconds", 1, window * 30)
        if poll > tolerance:
            raise ValueError("poll_seconds 不能大于 alignment_seconds；请缩短轮询或加长异动窗口")
        rise = decimal(obj.get("rise_pct", 2), "rise_pct", 0.01, 1000, nullable=True)
        fall = decimal(obj.get("fall_pct", 2), "fall_pct", 0.01, 100, nullable=True)
        ratio = decimal(obj.get("volume_ratio", 3), "volume_ratio", 1.01, 1000, nullable=True)
        if all(x is None for x in (rise, fall, ratio)) and not parsed_targets:
            raise ValueError("至少启用一条提醒规则")
        return cls(scope, symbols, tuple(dict.fromkeys(channels)), poll,
                   decimal(obj.get("max_quote_age_seconds", 60), "max_quote_age_seconds", 3, 300),
                   window, tolerance, rise, fall, ratio,
                   decimal(obj.get("min_baseline_volume", 100), "min_baseline_volume", 1, 1e12),
                   decimal(obj.get("cooldown_seconds", 300), "cooldown_seconds", 0, 86400),
                   parsed_targets, closed_dates)

    @classmethod
    def from_file(cls, path):
        try:
            with Path(path).open(encoding="utf-8") as file:
                return cls.from_dict(json.load(file))
        except (OSError, UnicodeError, json.JSONDecodeError):
            raise ValueError("无法读取配置；请检查路径和 JSON 格式") from None
