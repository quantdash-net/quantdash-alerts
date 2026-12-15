# 自选池快报

按配置的间隔汇总自选标的有效覆盖、涨/跌/平和变动最大的若干只。

以同一常规时段内首次获取的有效行情为基准，不等同于对昨收的日涨跌。不同市场各自汇总，不混排名；只包含新鲜行情，缺失股票保留在分母但排除在表现统计之外。示例间隔 60 秒便于演示，实际可用 30 分钟以上。

模拟：`US 自选快报：有效 1/1；1 涨/0 跌/0 平`。

从仓库根目录运行：

```bash
python -m quantdash_alerts.scenarios demo watchlist_digest
python -m quantdash_alerts.scenarios run watchlist_digest --config quantdash_alerts/scenarios/watchlist_digest/config.example.json
```

第一条不访问网络；第二条需要行情 Key，按交易时段轮询，默认只在本机预览。建议复制配置再修改。实际推送须配置渠道并明确添加 `--send`。见[场景总览](../../../PROJECTS.md)。
