# 行情数据异常与恢复

在配置市场的监控时段内，连续请求失败、返回无新鲜数据或自选标的缺失后提醒；恢复后再提醒一次。

`consecutive_polls` 决定确认门槛；网络失败会退避，因此不是固定分钟数。全市场模式仅检查接口/新鲜度，不声称覆盖每只证券。它不能判断交易所故障、证券停牌或账户余额，也不意味着已验证第三方通知可达。

模拟：`HK 连续 3 次检查异常：模拟接口不可用`，随后 `HK 已重新获得配置要求的新鲜行情`。

从仓库根目录运行：

```bash
python -m quantdash_alerts.scenarios demo feed_health
python -m quantdash_alerts.scenarios run feed_health --config quantdash_alerts/scenarios/feed_health/config.example.json
```

第一条不访问网络；第二条需要行情 Key，按交易时段轮询，默认只在本机预览。建议复制配置再修改。实际推送须配置渠道并明确添加 `--send`。见[场景总览](../../../PROJECTS.md)。
