"""Interactive, foreground-only price-alert setup. No configuration files or credentials on disk."""
from datetime import datetime, time, timedelta, timezone
import getpass
import os
import secrets
import sys
import warnings

from .config import decimal
from .notify import DeliveryError, make_notifier, post_json
from .scenarios.cli import Sessions, load_rule, monitor
from .scenarios.common import ProjectConfig, sdk_client
from .scenarios.market import clean_symbol


CHANNELS = {
    "weixin": "个人微信服务号（Server酱 Turbo）",
    "feishu": "飞书群自定义机器人",
    "wecom": "企业微信群机器人",
    "telegram": "Telegram Bot",
}
CHANNEL_KEYS = {
    "weixin": ("SERVERCHAN_SEND_KEY",),
    "feishu": ("FEISHU_WEBHOOK_URL", "FEISHU_SIGNING_SECRET"),
    "wecom": ("WECOM_WEBHOOK_URL",),
    "telegram": ("TELEGRAM_BOT_TOKEN", "TELEGRAM_CHAT_ID"),
}
CHANNEL_HINTS = {
    "weixin": "请在 Server酱 Turbo 扫码，关注微信服务号并启用该通道。准备专用 AppKey（优先）或普通 SendKey，均以 SCT 开头。",
    "feishu": "请在你管理的飞书群添加自定义机器人。准备群 Webhook；如开启签名，同时准备签名密钥。关键词可用 QuantDash。",
    "wecom": "请在有权配置的企业微信群添加群机器人／自定义消息推送，准备群 Webhook。",
    "telegram": "请在 Telegram 找官方 @BotFather 建机器人。自用私聊可由向导配对；群或频道请先将机器人加入有权管理的目的地，并准备 Chat ID。",
}
MARKETS = {"CN": ("A 股", "600000.SH"), "HK": ("港股", "00700.HK"), "US": ("美股", "AAPL.US")}
DIRECTIONS = {"below": "向下达到（买入观察价）", "above": "向上达到（卖出观察价）"}
TEST_TITLE = "【测试】QuantDash 接入"
TEST_TEXT = "QuantDash 到价提醒通道测试。不包含行情或持仓。"
OPTIONAL = {"FEISHU_SIGNING_SECRET", "TELEGRAM_CHAT_ID"}


def confirm(label):
    return input(f"{label} [y/N] ").strip().lower() in ("y", "yes", "是")


def select(options, caption):
    keys = tuple(options)
    for i, key in enumerate(keys, 1):
        print(f"  {i}. {options[key]}")
    answer = input(f"{caption}：").strip()
    if answer not in map(str, range(1, len(keys) + 1)):
        raise ValueError("请按菜单选择有效数字")
    return keys[int(answer) - 1]


def hidden(name, optional=False):
    value = os.environ.get(name, "").strip()
    if not value:
        tail = "（可留空）" if optional else ""
        try:
            with warnings.catch_warnings():
                warnings.simplefilter("error", getpass.GetPassWarning)
                value = getpass.getpass(f"{name}{tail}：输入不会显示：").strip()
        except (getpass.GetPassWarning, OSError):
            raise ValueError("终端不能隐藏输入，已停止；请在本机终端打开向导。") from None
    if not value and not optional:
        raise ValueError(f"{name} 未配置")
    return value


def telegram_pair(env, request=post_json, nonce=None):
    """Read one pending update batch only to match a private, one-time pairing code."""
    # Reuse the token validator without sending; the placeholder chat ID is not used.
    make_notifier("telegram", {**env, "TELEGRAM_CHAT_ID": "1"})
    marker = "/start qd_" + (nonce or secrets.token_hex(5))
    print(f"在手机打开你刚建立的机器人，在私聊中发送：{marker}")
    if not confirm("已发送，允许读取该机器人的待处理更新来匹配这条配对码？"):
        raise ValueError("未同意 Telegram 配对；未发送通知")
    token = env["TELEGRAM_BOT_TOKEN"]
    try:
        result = request(f"https://api.telegram.org/bot{token}/getUpdates", {"timeout": 0, "limit": 10})
    except DeliveryError:
        raise ValueError("无法读取 Telegram 配对更新；未发送通知") from None
    updates = result.get("result")
    if result.get("ok") is not True or not isinstance(updates, list):
        raise ValueError("Telegram 未返回可配对的更新；检查机器人是否已有其他连接")
    ids = set()
    for update in updates:
        if not isinstance(update, dict):
            continue
        message = update.get("message")
        if not isinstance(message, dict) or message.get("text") != marker:
            continue
        chat = message.get("chat")
        if isinstance(chat, dict) and chat.get("type") == "private" and type(chat.get("id")) is int and chat["id"] > 0:
            ids.add(chat["id"])
    if len(ids) != 1:
        raise ValueError("找不到唯一匹配的 Telegram 私聊；未发送通知")
    return str(ids.pop())


def nonsecret_options():
    channel = select(CHANNELS, "用哪个通知渠道")
    market_id = select({k: v[0] for k, v in MARKETS.items()}, "监控哪个市场")
    example = MARKETS[market_id][1]
    symbol = input(f"股票代码（如 {example}）：").strip().upper()
    if not clean_symbol(symbol, market_id):
        raise ValueError(f"代码不属于所选市场，请按 {example} 的格式填写")
    direction = select(DIRECTIONS, "设置哪个方向")
    price = decimal(input("触发价格（按股票报价币种）：").strip(), "触发价格", 0.000001, 1e9)
    market_opts = {"symbols": [symbol]}
    if market_id == "HK":
        currency = input("港股报价币种（HKD/CNY/USD，留空显示原币）：").strip().upper()
        if currency:
            market_opts["currencies"] = {symbol: currency}
    key = "buy_watch_at_or_below" if direction == "below" else "sell_watch_at_or_above"
    cfg = ProjectConfig({"markets": {market_id: market_opts}, "channels": [channel],
                         "rule": {"targets": {symbol: {key: price}}}})
    return cfg, channel, symbol, price, direction


def offline_preview(cfg, symbol, price, direction):
    market = next(iter(cfg.markets.values()))
    now = datetime.combine(datetime(2026, 6, 30).date(), time(9, 30), tzinfo=market.zone)
    point = price * (1.05 if direction == "below" else 0.95)
    runner = Sessions(load_rule("price_levels"), cfg)
    events = []
    for i, value in enumerate((point, price, price)):
        stamp = now + timedelta(seconds=15 * i)
        row = {"symbol": symbol, "last_price": value, "timestamp": stamp.astimezone(timezone.utc).isoformat()}
        events.extend(runner.evaluate(market, stamp, [row]))
    if len(events) != 1:
        raise ValueError("无法预览该规则；未访问网络")
    print("离线预览（价格是模拟的，没有发送通知）：")
    print(f"  {symbol} {point:g} → {price:g} → 仍为 {price:g}，仅触发一次。")
    print(f"  {events[0].line}")


def setup(preview_only=False):
    if not (sys.stdin.isatty() and sys.stdout.isatty()):
        raise ValueError("向导需在用户自己的交互式终端运行，不能用管道代答。")
    cfg, channel, symbol, price, direction = nonsecret_options()
    offline_preview(cfg, symbol, price, direction)
    if preview_only:
        return 0
    print(CHANNEL_HINTS[channel])
    if not confirm(f"已选择你有权使用的{CHANNELS[channel]}，继续本机配置并发一条不含行情的测试消息？"):
        print("未发送，也未启动。")
        return 0
    env = {name: hidden(name, optional=name in OPTIONAL) for name in CHANNEL_KEYS[channel]}
    if channel == "telegram" and not env["TELEGRAM_CHAT_ID"]:
        env["TELEGRAM_CHAT_ID"] = telegram_pair(env)
    notifier = make_notifier(channel, env)
    try:
        notifier.send_once(TEST_TITLE, TEST_TEXT)
    except DeliveryError:
        print("未确认接口受理；请先查看目标会话，不自动重试，也未启动。")
        return 1
    print(f"接口已受理 1 条，尚不能证明送达。请在目标会话查看「{TEST_TITLE}」。")
    if not confirm("你本人确认在该会话收到测试消息？"):
        print("未确认送达，未启动。")
        return 0
    if not confirm("现在启动前台盘中监控，并允许将后续到价提醒发到同一会话？"):
        print("测试完成，未启动。")
        return 0
    source = sdk_client(api_key=hidden("QUANTDASH_API_KEY"))
    print("已启动前台监控。首次样本只建基准，不会因为已达标就发；按 Ctrl+C 停止。")
    return monitor("price_levels", cfg, send=True, source=source, notifiers=(notifier,), status=True)
