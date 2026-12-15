# QuantDash Alerts 场景目录

用同一套行情读取和通知渠道跑不同场景。每个目录都有独立规则、配置样例和说明，微信 / 企业微信群 / 飞书群 / Telegram 不用分别实现一遍。

| 已实现的独立场景 | 会推什么 | 范围 |
| --- | --- | --- |
| [盘中异动](quantdash_alerts/scenarios/intraday_moves) | A 股、港股、美股自选或按单市场全量扫描。达到用户设定的时间窗口涨跌百分比后提醒。 | A / 港 / 美 |
| [买卖观察价](quantdash_alerts/scenarios/price_levels) | 监控一只或多只股票：跌到预设买入观察价，或涨到预设卖出观察价。 | A / 港 / 美 |
| [本地持仓风险提醒](quantdash_alerts/scenarios/local_positions) | 手动输入本地模拟持仓，以行情快照估算单股浮盈浮亏，触碰用户设定比例时提醒。 | A / 港 / 美 |
| [开盘跳空](quantdash_alerts/scenarios/opening_gap) | 在常规早盘开盘附近，用首条观察到的新鲜行情，与用户提供的上一交易日收盘参考价比较。 | A / 港 / 美 |
| [自选池快报](quantdash_alerts/scenarios/watchlist_digest) | 按配置的间隔汇总自选标的有效覆盖、涨/跌/平和变动最大的若干只。 | A / 港 / 美 |
| [行情数据异常与恢复](quantdash_alerts/scenarios/feed_health) | 在配置市场的监控时段内，连续请求失败、返回无新鲜数据或自选标的缺失后提醒；恢复后再提醒一次。 | A / 港 / 美 |

三个市场都已做合成数据测试，不能把它当作账户套餐、实时报价或真机推送的联调结果。原 A 股命令保持兼容。

## 推荐测试顺序

```bash
python -m quantdash_alerts.scenarios list
python -m quantdash_alerts.scenarios demo price_levels
python -m quantdash_alerts.scenarios demo local_positions
python -m unittest discover -s tests -v
```

任何 `demo` 不拿美港 A 股真实行情，不用密钥，也不发通知。可以用任一场景名替换上面的例子。Windows 如缺少时区数据库，可在虚拟环境中安装 `tzdata`。

### 真实行情，只读

1. 按 [README](README.md) 安装官方 SDK。将有相应市场读取权限的 Key 配进运行环境的 `QUANTDASH_API_KEY`；不要把它贴进聊天、配置或日志。若在自己的 GitHub Actions 环境里测试，将既存 secret `QUANTDASH_APIKEY` 映射为该进程环境变量。仓库不创建或启用自动任务。
2. 运行 `python -m quantdash_alerts.scenarios smoke`。只查 `600000.SH`、`00700.HK`、`AAPL.US` 各一只，打印是否解析到行和时间戳，不打印密钥、行情价格或原始数据，也不发消息。它不判断行情新鲜度；休市时看到有效历史快照不等于已经验证盘中实时性。仅能按“市场时区”解析时，须确认供应商无时区字段的实际编码，不能猜。
3. 复制自己的 JSON 配置，在相应交易时段试跑：

   ```bash
   python -m quantdash_alerts.scenarios run price_levels --config my-price-levels.json
   ```

   默认只是本机预览。需要一次行情自检可加 `--once`，但一次不足以触发穿越、窗口或定时快报。要发真实通知，先用原命令 `python -m quantdash_alerts test weixin` 单独验收通道，再填 `channels` 并加 `--send`。本地持仓信息只应发送到你明确选定、可接受存放这类信息的目的地。

## 时间、行情和币种边界

- 官方 [SDK 示例和股票代码](https://github.com/quantdash-net/QuantDash#市场与代码格式)：CN=`CN_Stock`、HK=`HK_Stock`、US=`US_Stock`。新鲜度基于快照字段和当地常规交易时段；必须有带偏移/Unix 时间戳，或你确认数据来源后在配置里指定 `source_timezone`（`market` 或 IANA 时区名）。不会把无时区数据默认猜成北京时间。过旧、意外未来、错场时段、缺字段的记录不触发价格规则。
- A 股按常规监控窗口北京时间 09:30–11:30 / 13:00–15:00，港股按港交所持续交易 09:30–12:00 / 13:00–16:00，美股按纽约时间 09:30–16:00（随 DST 转换）；示例不处理盘前盘后。参考 [上交所](https://www.sse.com.cn/lawandrules/sselawsrules2025/stocks/exchange/c/c_20260424_10816482.shtml)、[港交所](https://www.hkex.com.hk/Services/Trading-hours-and-Severe-Weather-Arrangements/Trading-Hours/Securities-Market?sc_lang=en)、[NYSE](https://www.nyse.com/trade/trading-information) 和 [Nasdaq](https://www.nasdaq.com/market-activity/stock-market-holiday-schedule)。交易所特殊休市、半日市不自动同步；在市场对象中用 `closed_dates` 与 `early_closes` 配置。窗口状态不跨午休或隔夜，不代表逐笔实时。
- A 股/美股股票样例以 CNY/USD 报价；港股样例对 `00700.HK` 明确配置 HKD。其他港股不盲目标成港币，默认显示“原币”；可在 `currencies` 按代码设置。不同市场的币种不加总，不做汇率、手续费或复权推算。放量规则默认关闭，确认 `volume` 为同一股票口径不变的累计成交量后再开。
- 通知是用户设定条件达成的提示，不是买卖建议或委托成交回执。进程须在电脑或服务器上持续运行；不能保证第三方送达，冷却、窗口和异常状态未做跨重启持久化。

## 接下来可独立做的项目

- **盘前必看／收盘小结／多日新高新低**：接历史 K 线及可靠的交易日历后做，不拿自选快报冒充收盘结果。
- **盘口价差／缺档、价格波动报警**：接五档盘口，先确认档位、数量单位与新鲜度，不能把摆单当成成交。
- **多市场组合回撤／权重偏移**：需要持仓估值基准、汇率和完整行情，当前只是本地单股浮盈浮亏。
- **公告、分红、财报、停复牌**：需要可核验且有使用权限的事件数据，不能从快照推断。
- **外部业务事件／行情 API 额度**：前者可接用户授权的业务数据源，后者须有专门用量接口；当前的健康提醒只报告观测到的请求和行情状态。
- **券商账户或外部社交账号动态**：技术上是另一类授权数据源。QuantDash 行情 Key 不应被当作券商/社交凭据；不接账户、不交易，也不追踪未授权的个人账号。
