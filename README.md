# QuantDash Alerts｜A 股异动提醒

<!-- profile-summary: 监控涨跌、放量和到价，推送当日 A 股收盘复盘摘要 -->
<!-- 项目功能变更时，同步核对并更新上方的主页简介。 -->

用 QuantDash 实时行情快照监控自选股或全 A 股。检测盘中急涨、急跌、放量和到价，把提醒发到个人微信、企业微信群、飞书群或 Telegram。项目可自行运行，不下单，也不托管你的账号或密钥。

现在还可以按[场景目录](PROJECTS.md)单独运行 A／港／美市场异动、买卖观察价、本地持仓阈值、开盘跳空、自选快报和行情异常／恢复提醒。原 A 股入口保持不变。

已有 market-report 正式版？按[收盘摘要推送指南](RECAP.md)在本机预览当日复盘。加 `--at 18:30` 可让终端在周一至周五北京时间 18:30 检查，只有加 `--send` 才会发到微信服务号、企业微信群或飞书群。

## 新手入口：不用手改配置文件

在仓库目录的**本机交互式终端**运行：

```bash
python -m quantdash_alerts setup --preview
python -m quantdash_alerts setup
```

第一条只预览，不联网、不读密钥。第二条会先预览；只有你确认才发送一条不含行情的测试，等你亲眼确认收到并同意后才在当前终端监控。选择一个市场、股票、方向、价格和渠道即可，不写配置、不开后台、不下单。个人微信、飞书、企业微信、Telegram 的授权步骤和 [可以复制给任意 AI 的部署指令](AI-DEPLOY.md) 都在 [新手部署指南](AI-DEPLOY.md)。

## 30 秒离线试用

需要 Python 3.9 或以上。离线演示不用安装依赖、申请 API Key，也不会发消息。

```bash
git clone https://github.com/quantdash-net/quantdash-alerts.git
cd quantdash-alerts
python -m quantdash_alerts demo
```

## 接入真实行情

1. 建议先创建虚拟环境，安装官方 SDK：`python -m pip install -r requirements.txt`。
2. 将 `config.example.json` 复制为 `config.json`。macOS/Linux 可运行 `cp config.example.json config.json`；Windows PowerShell 可运行 `Copy-Item config.example.json config.json`。
3. 在 [QuantDash](https://quantdash.net/) 控制台获取自己的 API Key，设为环境变量 `QUANTDASH_API_KEY`。先用自选股试跑：`python -m quantdash_alerts run --dry-run`。这一步会调用行情 API，但不会发消息。
4. 选一个通知渠道，按下表在本机设置环境变量。运行 `python -m quantdash_alerts test weixin` 发送一条测试消息（把 `weixin` 换成所选渠道）。在收到的位置确认消息，不要只看命令返回。
5. 在 `config.json` 的 `channels` 填写已通过测试的渠道，如 `["weixin", "feishu"]`，然后运行 `python -m quantdash_alerts run`。保留进程运行；按 Ctrl+C 可停止。

环境变量用法：macOS/Linux：`export QUANTDASH_API_KEY='你的密钥'`；PowerShell：`$env:QUANTDASH_API_KEY = '你的密钥'`。其他变量同样设置。示例中的值是占位符，不要把真密钥写进配置、代码、截图或提交历史。

| 配置值 | 消息发到哪里 | 要设置的环境变量 |
| --- | --- | --- |
| `weixin` | 个人微信中的 [Server酱 Turbo 微信服务号](https://sct.ftqq.com/docs/getting-started/channels/)。需关注服务号并绑定账号；使用以 SCT 开头的专用 AppKey（优先）或普通 SendKey。不能投递到个人微信好友或微信群。免费额度较低，以[官方额度说明](https://sct.ftqq.com/docs/getting-started/faq/)为准。 | `SERVERCHAN_SEND_KEY` |
| `wecom` | [企业微信群自定义消息推送](https://cloud.tencent.com/document/product/1759/128391) | `WECOM_WEBHOOK_URL` |
| `feishu` | [飞书群自定义机器人](https://open.feishu.cn/document/client-docs/bot-v3/add-custom-bot?lang=zh-CN)。可启用签名保护；如果开启关键词校验，可用 `QuantDash`。 | `FEISHU_WEBHOOK_URL`、可选 `FEISHU_SIGNING_SECRET` |
| `telegram` | [Telegram Bot](https://core.telegram.org/bots/api#sendmessage) 的私聊、群组或频道。私聊先打开机器人发送 /start；群组先加机器人，频道需给机器人发帖权限。部署环境须能访问 Telegram API。 | `TELEGRAM_BOT_TOKEN`、`TELEGRAM_CHAT_ID` |

## 怎么改规则

- `scope`：`watchlist` 只查 `symbols` 里的代码，`all` 则调用 SDK 的 `CN_Stock` 标的池。全市场权限、数据刷新和轮询上限取决于账户套餐；不要用 GitHub Actions 持续轮询。
- `rise_pct` / `fall_pct`：默认 3 分钟涨或跌 2%，百分数填 `2`，不是 `0.02`。两者可独立关闭（填 `null`）。
- `volume_ratio`：比较最近一个窗口和再前一个窗口的平均成交速率。默认 3 倍，并且前一窗口总成交量至少达到 `min_baseline_volume`（按 API 原始成交量单位）。不是与昨日同期比较，也不是对全天累计量直接做比值。
- `targets`：例如 `{"600000.SH":{"above":10.5,"below":9.5}}`，到达任一价格即符合条件。可单独配置上限或下限。自选股模式下，该股票须在 `symbols` 内。
- `cooldown_seconds`：同一股票、同一规则持续命中时，不重复提醒；条件解除并再次命中后还须满足冷却时间。重启或午休后重新建立窗口与状态，到价条件已满足时可能再次提醒。
- `poll_seconds` 默认 15 秒、`max_quote_age_seconds` 默认 60 秒。行情必须有可解析时戳；旧的、重复的或异常未来行情不会触发。窗口规则需要积累样本，程序刚启动时不会凭空计算涨速和量比。
- 按北京时间工作日 09:30–11:30、13:00–15:00 检查；不会自动同步交易所节假日或临时休市，可手动填 `closed_dates`，如 `["2026-10-01"]`。即使没有填，旧行情也不会当作当日有效行情发出。

每轮每个渠道发一条汇总，正文最多列八条，完整命中明细仍保留在终端日志。网络失败或部分限流最多重试一次，不保证第三方送达或补发；通知接口若接收后断线，重试可能重复。快照轮询不是逐笔流式行情，提醒耗时取决于上游刷新、查询频率和通知平台。

## 测试

```bash
python -m unittest discover -s tests -v
```

测试使用合成行情、模拟 SDK 和通知响应，不发真消息。开源许可仅覆盖本项目代码，不包含 QuantDash SDK、行情数据或再分发权。上线或转发数据前请核对自己账号的许可与平台规则。提醒供监控使用，不构成投资建议。
