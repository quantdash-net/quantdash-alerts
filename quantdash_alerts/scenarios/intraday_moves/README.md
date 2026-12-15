# 盘中异动

A 股、港股、美股自选或按单市场全量扫描。达到用户设定的时间窗口涨跌百分比后提醒。

`all:true` 与 `symbols` 二选一；全市场不会把不同市场的价格或成交量相加。`volume_multiple` 默认为 `null`，只有确认 `volume` 是同一标的、同一时段内口径稳定的累计成交量时才打开；连续两个窗口用差分后的每秒增量比较，缺基准或计数回退不触发。既不是逐笔数据，也不是与昨日同期量比。

模拟：`AAPL.US 急涨 +6.00%（约 60 秒）`。

从仓库根目录运行：

```bash
python -m quantdash_alerts.scenarios demo intraday_moves
python -m quantdash_alerts.scenarios run intraday_moves --config quantdash_alerts/scenarios/intraday_moves/config.example.json
```

第一条不访问网络；第二条需要行情 Key，按交易时段轮询，默认只在本机预览。建议复制配置再修改。实际推送须配置渠道并明确添加 `--send`。见[场景总览](../../../PROJECTS.md)。
