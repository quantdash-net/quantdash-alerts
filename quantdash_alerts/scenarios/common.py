"""Shared source interface, event format, and project configuration."""
from dataclasses import dataclass
from datetime import datetime, timezone
import json
import os
from pathlib import Path

from ..config import CHANNELS, decimal
from ..notify import deliver
from .market import Market, seconds_between


@dataclass(frozen=True)
class Notice:
    title: str
    line: str


def for_quote(market, tick, reason):
    clock = market.local(tick.stamp).strftime("%m-%d %H:%M:%S %Z")
    return Notice(f"{tick.symbol}｜{reason}",
                  f"{clock} {tick.symbol} {reason}；现价 {tick.price:g} {market.currency(tick.symbol)}")


def publish(notices, notifiers):
    for notice in notices:
        print(notice.line, flush=True)
    if notices and notifiers:
        # Avoid flooding or oversized payloads on a volatile market.
        title = notices[0].title if len(notices) == 1 else f"QuantDash｜{len(notices)} 条提醒"
        lines = [n.line for n in notices[:8]]
        if len(notices) > 8:
            lines.append(f"另外 {len(notices) - 8} 条见本机运行日志")
        text = "\n".join(["QuantDash 行情提醒", *lines]).encode("utf-8")[:1800].decode("utf-8", errors="ignore")
        return deliver(notifiers, title, text)
    return True


def read_config(path):
    try:
        with Path(path).open(encoding="utf-8") as file:
            return json.load(file)
    except (OSError, UnicodeError, json.JSONDecodeError):
        raise ValueError("无法读取 JSON 配置文件") from None


class ProjectConfig:
    def __init__(self, config):
        if not isinstance(config, dict) or set(config) - {"markets", "channels", "poll_seconds", "max_quote_age_seconds", "rule"}:
            raise ValueError("示例配置含未定义字段，或不是 JSON 对象")
        market_opts = config.get("markets")
        if not isinstance(market_opts, dict) or not market_opts:
            raise ValueError("至少配置一个市场")
        self.markets = {name: Market(name, opts) for name, opts in market_opts.items()}
        channels = config.get("channels", [])
        if not isinstance(channels, list) or any(not isinstance(c, str) or c not in CHANNELS for c in channels):
            raise ValueError("channels 只支持 weixin、wecom、feishu、telegram")
        self.channels = tuple(dict.fromkeys(channels))
        self.poll = decimal(config.get("poll_seconds", 15), "poll_seconds", 3, 300)
        self.max_age = decimal(config.get("max_quote_age_seconds", 60), "max_quote_age_seconds", 3, 300)
        self.rule = config.get("rule", {})
        if not isinstance(self.rule, dict):
            raise ValueError("rule 必须是 JSON 对象")


class Threshold:
    def __init__(self, cooldown):
        self.cooldown = cooldown
        self.on = set()
        self.last = {}

    def check(self, key, matched, stamp):
        if not matched:
            self.on.discard(key)
            return False
        last = self.last.get(key)
        if key in self.on or (last is not None and seconds_between(stamp, last) < self.cooldown):
            return False
        self.on.add(key)
        self.last[key] = stamp
        return True


def only(options, names):
    if set(options) - set(names):
        raise ValueError("rule 配置含未知字段，请核对对应场景说明")


def configured_symbols(cfg, symbols):
    if not all(any(sym in market.symbols for market in cfg.markets.values()) for sym in symbols):
        raise ValueError("规则里的代码须明确列入对应 markets 的 symbols")


class SourceFailure(Exception):
    pass


def sdk_client(api_key=None):
    secret = (os.environ.get("QUANTDASH_API_KEY", "") if api_key is None else api_key).strip()
    if not secret:
        raise ValueError("本环境未配置 QUANTDASH_API_KEY")
    try:
        from quantdash import QuantDash
        return QuantDash(api_key=secret)
    except ImportError:
        raise ValueError("请先安装 requirements.txt 中的官方 QuantDash SDK") from None
    except Exception:
        raise ValueError("无法初始化 QuantDash SDK") from None


def fetch(client, market):
    query = {"universes": market.universe} if market.all else {"symbols": sorted(market.symbols)}
    try:
        frame = client.quotes.get(to_dataframe=True, **query)
        rows = frame.to_dict("records")
        if not isinstance(rows, list):
            raise TypeError
        return rows
    except Exception as err:
        code = getattr(getattr(err, "response", None), "status_code", None)
        suffix = f"（HTTP {code}）" if type(code) is int and 400 <= code <= 599 else ""
        raise SourceFailure(f"行情接口请求失败{suffix}") from None


def now_utc():
    return datetime.now(timezone.utc)
