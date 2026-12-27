"""Notification transports; destination credentials never appear in application logs."""
import base64
from concurrent.futures import ThreadPoolExecutor
import hashlib
import hmac
import json
import logging
import os
import re
import time
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener


class DeliveryError(Exception):
    def __init__(self, message, retry_after=None):
        super().__init__(message)
        self.retry_after = retry_after


class RejectRedirects(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _wait(value, fallback=1):
    try:
        return max(0, min(60, int(value)))
    except (ValueError, TypeError, OverflowError):
        return fallback


def post_json(url, payload):
    request = Request(url, data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
                      headers={"Content-Type": "application/json"}, method="POST")
    try:
        with build_opener(RejectRedirects()).open(request, timeout=8) as response:
            raw = response.read(65536)
        parsed = json.loads(raw)
        if not isinstance(parsed, dict):
            raise ValueError
        return parsed
    except HTTPError as exc:
        status = exc.code
        retry = _wait(exc.headers.get("Retry-After")) if status == 429 else 1 if 500 <= status < 600 else None
        # Python 3.9 leaves the file wrapper uninitialized for a bodyless HTTPError.
        if exc.fp is not None:
            exc.close()
        raise DeliveryError(f"HTTP {status}", retry) from None
    except (URLError, OSError):
        raise DeliveryError("网络连接失败", 1) from None
    except (ValueError, UnicodeError):
        raise DeliveryError("非预期 API 响应") from None


def required(env, key):
    result = env.get(key, "").strip()
    if not result:
        raise ValueError(f"请设置环境变量 {key}")
    return result


def webhook(url, host, path_pattern, env_key):
    try:
        parts = urlsplit(url)
        ok = (parts.scheme == "https" and parts.netloc == host and not parts.fragment
              and re.fullmatch(path_pattern, parts.path + (f"?{parts.query}" if parts.query else "")))
    except ValueError:
        ok = False
    if not ok:
        raise ValueError(f"{env_key} 不是该平台的官方 Webhook")
    return url


def weixin_url(key):
    if re.fullmatch(r"SCT(?:[A-Za-z0-9]+|[0-9]+TA-[A-Za-z0-9_-]+)", key):
        return f"https://sctapi.ftqq.com/{key}.send"
    raise ValueError("SERVERCHAN_SEND_KEY 格式无效；仅支持 Server酱 Turbo")


def _code(value):
    return value if type(value) is int and 0 <= value <= 1_000_000_000 else None


class Notifier:
    def __init__(self, name, endpoint, secret="", chat_id="", post=post_json):
        self.name, self._endpoint, self._secret, self._chat_id, self._post = name, endpoint, secret, chat_id, post

    def send_once(self, title, body):
        """One provider request; do not retry ambiguous delivery."""
        self._send(title, body)

    def send(self, title, body):
        for attempt in range(2):
            try:
                self._send(title, body)
                return
            except DeliveryError as exc:
                if exc.retry_after is None or attempt:
                    raise
                time.sleep(exc.retry_after)

    def _send(self, title, body):
        if self.name == "weixin":
            result = self._post(self._endpoint, {"title": title[:32], "desp": body})
            code = _code(result.get("code"))
            if code == 0:
                return
        elif self.name == "wecom":
            result = self._post(self._endpoint, {"msgtype": "text", "text": {"content": f"{title}\n{body}"}})
            code = _code(result.get("errcode"))
            if code == 0:
                return
        elif self.name == "feishu":
            payload = {"msg_type": "text", "content": {"text": f"{title}\n{body}"}}
            if self._secret:
                timestamp = str(int(time.time()))
                signing_key = f"{timestamp}\n{self._secret}".encode("utf-8")
                signature = hmac.new(signing_key, b"", hashlib.sha256).digest()
                payload.update(timestamp=timestamp, sign=base64.b64encode(signature).decode("ascii"))
            result = self._post(self._endpoint, payload)
            code = _code(result.get("code", result.get("StatusCode")))
            if code == 0:
                return
            if code == 11232:
                raise DeliveryError("接口限流", 1)
        else:
            result = self._post(self._endpoint, {"chat_id": self._chat_id, "text": f"{title}\n{body}"})
            if result.get("ok") is True:
                return
            code = _code(result.get("error_code"))
            if code == 429:
                params = result.get("parameters")
                raise DeliveryError("接口限流", _wait(params.get("retry_after") if isinstance(params, dict) else None))
        raise DeliveryError(f"平台拒绝发送（代码 {code}）" if code is not None else "非预期 API 响应")


def make_notifier(name, env=None, post=post_json):
    if env is None:
        env = os.environ
    if name == "weixin":
        return Notifier(name, weixin_url(required(env, "SERVERCHAN_SEND_KEY")), post=post)
    if name == "wecom":
        url = webhook(required(env, "WECOM_WEBHOOK_URL"), "qyapi.weixin.qq.com",
                      r"/cgi-bin/webhook/send\?key=[a-zA-Z0-9_-]+", "WECOM_WEBHOOK_URL")
        return Notifier(name, url, post=post)
    if name == "feishu":
        url = webhook(required(env, "FEISHU_WEBHOOK_URL"), "open.feishu.cn",
                      r"/open-apis/bot/v2/hook/[a-zA-Z0-9_-]+", "FEISHU_WEBHOOK_URL")
        return Notifier(name, url, env.get("FEISHU_SIGNING_SECRET", "").strip(), post=post)
    if name != "telegram":
        raise ValueError("未知通知渠道")
    token = required(env, "TELEGRAM_BOT_TOKEN")
    chat_id = required(env, "TELEGRAM_CHAT_ID")
    if not re.fullmatch(r"[0-9]+:[A-Za-z0-9_-]+", token):
        raise ValueError("TELEGRAM_BOT_TOKEN 格式无效")
    if not re.fullmatch(r"-?[0-9]+|@[a-zA-Z0-9_]+", chat_id):
        raise ValueError("TELEGRAM_CHAT_ID 格式无效")
    return Notifier(name, f"https://api.telegram.org/bot{token}/sendMessage", chat_id=chat_id, post=post)


def deliver(notifiers, title, body):
    if not notifiers:
        return True
    ok = True
    with ThreadPoolExecutor(max_workers=len(notifiers)) as executor:
        jobs = {executor.submit(n.send, title, body): n.name for n in notifiers}
        for job, name in jobs.items():
            try:
                job.result()
                logging.info("%s 推送成功", name)
            except DeliveryError as exc:
                logging.warning("%s 推送失败：%s", name, exc)
                ok = False
    return ok


def alert_message(alerts):
    # Keep the brief within WeCom's 2 KiB limit, including the title.
    quote = alerts[0].quote
    lead = quote.name[:12] or quote.symbol
    title = f"{lead}｜{alerts[0].reason}" if len(alerts) == 1 else f"A股异动｜本轮 {len(alerts)} 条"
    lines = [item.line() for item in alerts[:8]]
    if len(alerts) > len(lines):
        lines.append(f"另外 {len(alerts) - len(lines)} 条见运行日志")
    return title, "\n".join(["QuantDash 行情提醒（北京时间）", *lines])
