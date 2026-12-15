# 买卖观察价

监控一只或多只股票：跌到预设买入观察价，或涨到预设卖出观察价。

`buy_watch_at_or_below` 表示小于等于；`sell_watch_at_or_above` 表示大于等于；价格按该标的原币。默认要有连续新鲜快照确认穿越，启动时就满足条件、午休、长断档不冒充穿越；确实希望已达到也提醒时才启用 `notify_if_already_met`。完全不下单。

模拟：`00700.HK 买入观察价已到（≤98；仅提醒）`。

从仓库根目录运行：

```bash
python -m quantdash_alerts.scenarios demo price_levels
python -m quantdash_alerts.scenarios run price_levels --config quantdash_alerts/scenarios/price_levels/config.example.json
```

第一条不访问网络；第二条需要行情 Key，按交易时段轮询，默认只在本机预览。建议复制配置再修改。实际推送须配置渠道并明确添加 `--send`。见[场景总览](../../../PROJECTS.md)。
