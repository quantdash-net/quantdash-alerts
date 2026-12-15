# 开盘跳空

在常规早盘开盘附近，用首条观察到的新鲜行情，与用户提供的上一交易日收盘参考价比较。

例子中的 `target_session_date` 必须改为你要监测的本地交易日，`previous_close` 则是同币种同口径的上一交易日参考价。开盘窗口默认前三分钟，错过窗口就不发；午后、节假日和前一天的参考不冒充开盘跳空。它不是交易所精确开盘价。除权、拆股须自行调整参考口径。

模拟：`600000.SH 开盘后首笔采样较手填昨收 +5.26%`。

从仓库根目录运行：

```bash
python -m quantdash_alerts.scenarios demo opening_gap
python -m quantdash_alerts.scenarios run opening_gap --config quantdash_alerts/scenarios/opening_gap/config.example.json
```

第一条不访问网络；第二条需要行情 Key，按交易时段轮询，默认只在本机预览。建议复制配置再修改。实际推送须配置渠道并明确添加 `--send`。见[场景总览](../../../PROJECTS.md)。
