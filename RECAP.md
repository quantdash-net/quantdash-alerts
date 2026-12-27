# 定时推送当日 A 股收盘摘要

`recap` 可以立即检查一次，也可以让终端保持运行，每个工作日定时检查。默认只在终端预览。只有明确加上 `--send`，才向指定的一个渠道发送数字摘要。电脑需要在计划时间保持唤醒，实发时还需能访问通知平台。

## 1. 准备当日正式版

在只有自己和可信任务可写的本机目录里，保存 [market-report 的 daily.py](https://github.com/quantdash-net/quantdash-skills/blob/main/skills/market-report/scripts/daily.py) 生成的正式 Markdown。目录直接包含 `QuantDash-market-report-YYYY-MM-DD.md`，日期使用北京时间。不需要把复盘、快照或凭据上传到网站。

- 当前读取 `market-report v0.2.5`。报告需要有当日 15:00 后的北京时间采样记录（含 15:00）、有效股票数、成交额、市场广度和短线情绪等正式版字段。
- CLI 不生成复盘，不查询行情，不读取行情 Key。请先完成行情采集、证据核对和正式版生成。只有草稿、网页演示或 HTML 时会跳过。
- 程序检查文件名、日期、版本、草稿与演示标记、格式和关键数字的一致性。仅根据文件内容无法鉴定行情真伪，请只使用已核验的正式文件。请勿把下载目录、共享目录、链接到其他文件的路径或网址用作输入。

## 2. 先在本机预览

在本仓库根目录使用 Python 3.9 或以上，无需另装依赖。把目录改成实际的绝对路径。

```bash
python -m quantdash_alerts recap --dir "/path/to/reports" --channel weixin
```

检查日期、采样时间、沪深成交额、涨跌幅中位数、上涨平盘下跌家数以及涨停、炸板、跌停家数。只会发送这些数字及固定说明。新闻、个股明细、链接、复盘原文和本机路径均不发送。预览不联网、不读取通知凭据、不写入发送标记。

## 3. 选择一个渠道

按[通知配置指南](AI-DEPLOY.md)将下列变量仅提供给本机运行进程。不要把密钥或机器人地址写进网页、命令行、任务定义、代码或日志。发送到群组前确认接收人和数据授权范围。

| `--channel` | 接收位置 | 本机环境变量 |
| --- | --- | --- |
| `weixin` | 个人微信关注并绑定的 Server酱 Turbo 服务号，不能发给微信好友或普通微信群 | `SERVERCHAN_SEND_KEY` |
| `wecom` | 企业微信群机器人 | `WECOM_WEBHOOK_URL` |
| `feishu` | 飞书群机器人，可用关键词 `QuantDash` | `FEISHU_WEBHOOK_URL`，启用签名时另设 `FEISHU_SIGNING_SECRET` |

确认预览和接收位置无误后，以下命令会**真实发送**。要发往其他渠道时，把 `weixin` 改成表中对应名称。

```bash
python -m quantdash_alerts recap --dir "/path/to/reports" --channel weixin --send
```

## 4. 让终端每天定时检查

在 macOS、Linux 或 Windows 的终端中运行以下命令，保持终端打开。将目录换成本机实际路径，例如 Windows 可用 `"D:\Reports"`。第一条命令只在设定时间预览，用 Ctrl+C 退出。确认需要自动实发后，单独运行第二条命令。

```bash
python -m quantdash_alerts recap --dir "/path/to/reports" --channel weixin --at 18:30
```

```bash
python -m quantdash_alerts recap --dir "/path/to/reports" --channel weixin --at 18:30 --send
```

- 时间按北京时间周一至周五计算，使用 24 小时制 `HH:MM`，可选 15:10 至 23:59。启动后会显示下次检查时间。
- 启动时若当天已到或已过设定时刻，等待下一个工作日。到点仅检查一次。若电脑休眠错过整个设定分钟，或报告尚未生成，均不补发。请把时间设在正式版通常生成之后。
- 程序没有内置交易所节假日日历。未找到当天正式版会跳过。按 Ctrl+C 可停止，不安装后台服务或开机任务。重启电脑后要重新运行命令。

### 也可使用系统定时任务

可用 macOS 启动代理、Windows 任务计划程序或 Linux 系统计时器运行上述一次性命令。将工作目录设为本仓库根目录，程序设为 Python 解释器的绝对路径。参数使用 `-m quantdash_alerts recap --dir "/path/to/reports" --channel weixin`。先让计划任务跑一次预览，确认目录和时区正确，再明确追加 `--send`，通过本机凭据管理工具为任务进程注入所选渠道变量。

使用系统调度时无需 `--at`。调度器可能使用电脑本地时区，请核对与北京时间的时差。周末、未收盘或缺少当天正式文件时会跳过，不补发旧日内容。

## 防重复与退出码

同一目录、日期和渠道最多尝试一次。发送前在报告目录独占创建 `.quantdash-recap-YYYY-MM-DD-渠道.lock` 空文件。并发任务、重复运行或当天更换该渠道接收人都不会再发。更换目录或删除标记会失去这层保护。超时或中断也保留标记，先在接收端核实，避免重复提醒。

定时模式下，一次检查失败后会继续等待下一个工作日。一次性命令的结果和手动停止状态如下。

| 退出码 | 含义 |
| --- | --- |
| 0 | 已预览、无需发送，或平台接口已接受请求。请在接收端自行核实送达情况。 |
| 1 | 未确认平台接收。不会自动重试。 |
| 2 | 参数、目录、报告格式、采样时间、通知凭据或标记写入异常。未发送。 |
| 130 | 已通过 Ctrl+C 停止。 |

离线测试使用合成输入和模拟通知响应。在仓库根目录运行 `python -m unittest discover -s tests -p test_recap.py -v`。
