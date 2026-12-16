# 交给 AI 也能部署：QuantDash 单股到价提醒

## 复制给 WorkBuddy、豆包或其他 AI

```text
请帮我在自己的电脑安装并配置 QuantDash Alerts 单股到价提醒。先问我：选个人微信／飞书／企业微信／Telegram 哪一个，A 股／港股／美股哪个市场、股票代码、触发价格，以及向上还是向下达到；不要替我选买卖条件。

只使用官方仓库 https://github.com/quantdash-net/quantdash-alerts 和其中 AI-DEPLOY.md。先检查电脑系统、Python 3.9+ 和 Git；没有本机终端能力就给我对应系统的命令，不要声称已部署。复用安全的本地目录或新建目录，不覆盖我现有文件。用虚拟环境安装官方依赖，先运行 python -m quantdash_alerts setup --preview，确认模拟规则，不发消息。

我自己在官方平台扫码、建机器人或确认群权限，在自己电脑的隐藏输入中填写密钥；不要向我索要聊天里的密钥，不要读取、打印、转存、截图或提交密钥。请让我在本机交互式终端运行 python -m quantdash_alerts setup；不替我点确认，只有我明确同意才单次发测试消息。等我亲眼确认收到且再次同意后，才启动前台监控。不要自动重试测试消息、创建定时任务／后台服务、付费或下单。清楚区分离线预览、通知接口受理、实际收到和真实行情是否已验证。
```

## 在本机开始

- 已有官方仓库的本地副本时，先检查 `git remote -v` 和 `git status --short`。不要覆盖改动；确认工作区干净且你要更新时，才用 `git pull --ff-only`。否则在一个新目录克隆 [官方仓库](https://github.com/quantdash-net/quantdash-alerts)。
- 需要 Python 3.9 或以上。没有 Python 时从 [Python 官网](https://www.python.org/downloads/)安装。下面从仓库根目录运行。若已有同名虚拟环境，不要覆盖，可换目录名。示例不要求管理员权限，不改系统安全策略。

**macOS / Linux 终端**

```bash
python3 --version
python3 -m venv .venv
.venv/bin/python -m quantdash_alerts setup --preview
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -m quantdash_alerts setup
```

**Windows PowerShell**

```powershell
py -3 --version
py -3 -m venv .venv
.\.venv\Scripts\python.exe -m pip install tzdata
.\.venv\Scripts\python.exe -m quantdash_alerts setup --preview
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m quantdash_alerts setup
```

Windows 如没有 `py`，用 `python` 调用你的 Python 3；Windows 上 `tzdata` 提供港股／美股时区。CLI 使用本机真实交互式终端，明确拒绝管道代答。已经安全配置的环境变量可用；否则请本人只在向导的**不回显**提示输入，不粘贴到命令参数、聊天、网页 URL 或 Git。向导不存文件或保留密钥，下次可重新输入或使用你自己的本机环境变量。

## 需要你亲自完成的授权

| 渠道 | 你要做什么 | 只在本机输入 |
| --- | --- | --- |
| 个人微信 | [Server酱 Turbo](https://sct.ftqq.com/docs/getting-started/sendkey/) 微信扫码，关注服务号并启用这条通道。优先为本工具创建[专用 AppKey](https://sct.ftqq.com/docs/developers/partner/)，也可用普通 SendKey。不支持 Server酱³、不发好友私聊。 | `SERVERCHAN_SEND_KEY` |
| 飞书 | 在你有权管理的目标飞书群添加[自定义机器人](https://open.feishu.cn/document/client-docs/bot-v3/add-custom-bot?lang=zh-CN)，取得官方 Webhook；开启签名后填签名密钥。启用了关键词时可设为 `QuantDash`。 | `FEISHU_WEBHOOK_URL`、可选 `FEISHU_SIGNING_SECRET` |
| 企业微信 | 给你有权管理的目标企业微信群添加[群机器人／自定义消息推送](https://cloud.tencent.com/document/product/1759/128391)，取得官方 Webhook；群管理员有策略时由管理员本人批准。 | `WECOM_WEBHOOK_URL` |
| Telegram | 在 [@BotFather](https://core.telegram.org/bots/tutorial) 建机器人。私聊推荐一个专用机器人：Chat ID 留空，在私聊发送向导显示的配对码并亲自同意读取待处理更新。只匹配这条配对消息，不输出消息、聊天 ID 或 Token、不清理更新；已有其他连接的机器人可能无法做此配对。群聊／频道先加机器人并授予发送权限，再在本机输入你知道的目标 Chat ID（也可用有发送权限的公开频道用户名）。 | `TELEGRAM_BOT_TOKEN`、`TELEGRAM_CHAT_ID` |

配置结束时先只发「【测试】QuantDash 接入」，**没有股票或行情**。它不会自动重试测试消息。请到目标群、机器人私聊或微信服务号亲眼确认后再继续；接口受理不等于手机收到。当你确认开始后，才会使用本机 `QUANTDASH_API_KEY` 轮询真实行情。只使用具有所选市场行情读取权限的 Key；不需要交易凭据。

## 运行和验收

- 向导只支持一个标的的一条到价规则。收盘、不新鲜、时间戳不可核验的行情不会触发；默认首条只建基准，必须观察到后续穿越。监控在前台，`Ctrl+C` 停止；关掉终端、休眠或关机就不能继续。没有定时任务或后台服务。
- 可以验证四个通知渠道的模拟请求和失败路径；目前项目有一次真实 AAPL 行情送达个人微信的验收记录，飞书、企业微信和 Telegram 的真实到达仍需在你自己的目标会话单独确认。某只股票的历史测试不能替代当前部署的真机验证。
- 其余多市场场景和行情时间戳配置见 [场景目录](PROJECTS.md)。如果命令报错，分享**错误提示文本**即可，不要分享环境变量列表、Webhook、Token 或截图中的密钥。
