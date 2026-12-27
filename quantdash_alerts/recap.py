"""One-shot or scheduled digest from a trusted local market-report v0.2.5 Markdown file."""
from datetime import datetime, timedelta
import os
from pathlib import Path
import re
import stat
import time

from .model import CN
from .notify import make_notifier


_MAX_BYTES = 8 * 1024 * 1024
_UNFINISHED = re.compile(
    r"草稿|待补充|演示|示例|样例|模拟(?:数据|行情|复盘|报告|样本|版)|虚构|合成数据|样本股|测试数据|"
    r"(?<![a-z])(?:demo|draft|mock|synthetic|example)(?![a-z])", re.I
)


def _read_report(path):
    # Avoid following a report symlink or hanging on a named pipe.
    if not stat.S_ISREG(path.lstat().st_mode):
        raise ValueError
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
    with os.fdopen(os.open(path, flags), "rb") as stream:
        if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
            raise ValueError
        raw = stream.read(_MAX_BYTES + 1)
    if len(raw) > _MAX_BYTES:
        raise ValueError
    return raw.decode("utf-8").replace("\r\n", "\n")


def _fields(text, pattern):
    rows = re.findall(pattern, text, re.MULTILINE | re.ASCII)
    if len(rows) != 1:
        raise ValueError
    return rows[0]


def digest(text, now):
    """Reconstruct the message from bounded numeric captures, never from free text."""
    day = now.date().isoformat()
    weekday = "一二三四五六日"[now.weekday()]
    header = f"# A 股收盘笔记｜{day}　星期{weekday}\n\nmarket-report v0.2.5\n\n"
    if not text.startswith(header) or _UNFINISHED.search(text):
        raise ValueError
    if text.count("\n## ") != 17 or "\n## 标签资料\n\n[〔" not in text or not text.endswith(")\n"):
        raise ValueError
    stamp, total, valid = _fields(
        text, r"^## 数据来源及口径\n\nQuantDash · CN_Stock、标的限价、未复权日线及分钟线。北京时间。"
              r"数据采样 (\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\+08:00)。快照 (\d{1,6}) 行，有效 (\d{1,6}) 家，"
    )
    sampled = datetime.fromisoformat(stamp)
    if sampled.date() != now.date() or sampled.hour < 15 or sampled > now:
        raise ValueError
    amount, count, median = _fields(
        text, r"^沪深两市成交 (\d{1,3}(?:,\d{3}){0,2}\.\d\d) 亿元。沪深北 (\d{1,3}(?:,\d{3})?) 只有效股票中，"
              r"[\d,]{1,7} 只高开，[\d,]{1,7} 只高开后收跌。个股涨跌幅中位数为 ([+-]\d{1,3}\.\d\d%)。$"
    )
    up, flat, down = map(int, _fields(
        text, r"^### 个股涨跌分布\n\n上涨 (\d{1,6}) 家，平盘 (\d{1,6}) 家，下跌 (\d{1,6}) 家。"
    ))
    touched, closed, broken, lower = map(int, _fields(
        text, r"^## 六　短线情绪\n\n触及涨停 (\d{1,6}) 家，收盘封住 (\d{1,6}) 家，炸板 (\d{1,6}) 家，"
              r"炸板率 (?:\d{1,3}\.\d%|无样本)。跌停 (\d{1,6}) 家，"
    ))
    if not (0 < int(valid) == int(count.replace(",", "")) == up + flat + down <= int(total)
            and touched == closed + broken and max(touched, lower) <= int(valid)):
        raise ValueError
    title = f"QuantDash｜A 股收盘复盘 {day}"
    body = (f"沪深成交 {amount} 亿元，涨跌幅中位数 {median}\n"
            f"沪深北 {count} 家有效股票，上涨 {up} 家，平盘 {flat} 家，下跌 {down} 家\n"
            f"涨停 {closed} 家，炸板 {broken} 家，跌停 {lower} 家\n"
            f"北京时间 {sampled:%H:%M} 采样，仅供研究。")
    return title, body


def _directory(directory, channel):
    directory = os.fspath(directory)
    if (not directory or channel not in ("weixin", "wecom", "feishu") or "://" in directory
            or directory.startswith(("//", "\\\\"))):
        raise ValueError
    folder = Path(directory)
    if not folder.is_dir() or folder.is_symlink():
        raise ValueError
    return folder


def next_run(now, at):
    """Return a strictly future weekday slot using the Beijing wall clock."""
    if not re.fullmatch(r"(?:1[5-9]|2[0-3]):[0-5][0-9]", at) or at < "15:10":
        raise ValueError
    hour, minute = map(int, at.split(":"))
    target = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
    if target <= now:
        target += timedelta(days=1)
    while target.weekday() >= 5:
        target += timedelta(days=1)
    return target


def schedule(directory, channel, at, *, send=False):
    try:
        folder = _directory(directory, channel)
        target = next_run(datetime.now(CN), at)
    except (ValueError, OSError):
        print("请检查本机目录、渠道和北京时间。--at 使用 HH:MM，范围为 15:10 至 23:59。")
        return 2
    mode = "发送" if send else "仅预览，不发送"
    while True:
        print(f"{channel} · {mode} · 下次检查 北京时间 {target:%Y-%m-%d %H:%M} · Ctrl+C 停止", flush=True)
        now = datetime.now(CN)
        while now < target:
            # Recheck wall time after suspension or a system clock change.
            time.sleep(min(30, (target - now).total_seconds()))
            now = datetime.now(CN)
        if now < target + timedelta(minutes=1):
            run_recap(folder, channel, send=send)
        else:
            print("已错过设定的分钟，跳过本次检查。")
        target = next_run(max(target, datetime.now(CN)), at)


def run_recap(directory, channel, *, send=False):
    now = datetime.now(CN)
    try:
        folder = _directory(directory, channel)
    except (ValueError, OSError):
        print("请指定本机复盘目录和支持的通知渠道。")
        return 2
    if now.weekday() >= 5 or now.hour < 15:
        print("北京时间周末或尚未收盘，跳过。")
        return 0
    day = now.date().isoformat()
    try:
        text = _read_report(folder / f"QuantDash-market-report-{day}.md")
        title, body = digest(text, now)
    except FileNotFoundError:
        print("未找到今日正式版 Markdown，跳过。")
        return 0
    except (OSError, ValueError):
        print("请检查本机目录、正式版格式、当日收盘采样时间与数据完整性。未发送。")
        return 2
    if not send:
        print(f"本机预览 · {channel} · 未发送\n{title}\n{body}")
        return 0

    try:
        notifier = make_notifier(channel)
    except ValueError:
        print("请检查所选渠道的凭据和官方地址。未发送。")
        return 2
    # Reserve before the request. A timeout cannot tell us whether the provider accepted it.
    marker = folder / f".quantdash-recap-{day}-{channel}.lock"
    try:
        os.close(os.open(marker, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
    except FileExistsError:
        print("当日此渠道已有发送记录，跳过。请在接收端核对。")
        return 0
    except OSError:
        print("无法写入防重复标记，未发送。")
        return 2
    try:
        notifier.send_once(title, body)
    except Exception:
        print("未确认平台接收，已保留防重复标记。请核对接收端，不会自动重试。")
        return 1
    print(f"{channel} 已接受本次摘要推送请求，请在接收端核对。")
    return 0
