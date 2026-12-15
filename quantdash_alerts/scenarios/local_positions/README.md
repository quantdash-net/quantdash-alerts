# 本地持仓风险提醒

手动输入本地模拟持仓，以行情快照估算单股浮盈浮亏，触碰用户设定比例时提醒。

`quantity` 按股数（不是手数）；`unit_cost` 按同标的报价币种。`loss_pct`、`gain_pct` 可只设一项。按 `(最新价－单股成本)×数量` 估算；不含费用、分红、已实现收益，不加总不同币种，不读取券商账户。只有本机预览是默认行为；发送会将持仓相关提醒发给选择的第三方通道。

模拟：`AAPL.US 本地持仓浮亏 -3.00%（-300.00 USD，不含费用）`。

从仓库根目录运行：

```bash
python -m quantdash_alerts.scenarios demo local_positions
python -m quantdash_alerts.scenarios run local_positions --config quantdash_alerts/scenarios/local_positions/config.example.json
```

第一条不访问网络；第二条需要行情 Key，按交易时段轮询，默认只在本机预览。建议复制配置再修改。实际推送须配置渠道并明确添加 `--send`。见[场景总览](../../../PROJECTS.md)。
