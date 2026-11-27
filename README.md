# a-share-watch-assistant · A 股盯盘助手

把**盯盘信号**、**飞书**和 **Obsidian** 连起来的本地小工具，帮散户把「提醒 → 下单后记账 → 收盘复盘 → 仓位和止损纪律」这一套流程跑起来。

> ⚠️ **只提醒和记录，绝不下单。** 所有信号都是简单规则的统计结果，样本少、不代表以后的表现，**不构成任何投资建议**。用它造成的任何损失与作者无关。

## 能做什么

| 模块 | 作用 |
|---|---|
| 盯盘 `quant/monitor.py` | 交易时段（9:15-11:30、13:00-15:00）每 30 秒查一次自选股和持仓，按规则出进场/出场信号，到提醒价就提醒；弹窗 + 飞书 + 写进 Obsidian |
| 飞书机器人 `quant/feishu_bot.py` | 私聊推送信号；你下完单回一句「买 600519 100 1500」就自动记账；还能查持仓、行情、改自选和提醒线 |
| Obsidian | 交易日志就是持仓表（`状态: 持仓中`），自选股是一张表，手机上改了下一轮生效；报告、提醒、复盘都存进库里 |
| 收盘日报 | 15:20 后飞书推一条：持仓盈亏、仓位占比和止损、自选现价、当天触发过的信号 |
| 成交同步 `quant/broker_sync.py` | 收盘后从同花顺系委托客户端导出当日成交，自动记进交易日志并飞书通知（只进查询页） |
| 交易复盘 `review/review.py` | 读券商导出的历史成交，按持仓周期配对，算胜率、盈亏比、持有天数、费用，检查「赚快卖亏死扛」「摊平」「佣金太贵」等问题 |
| 仓位和止损纪律 `quant/risk.py` | 记买入时自动检查：没设止损、摊平、单只/总仓位超线、打到止损亏多少；「算」指令按止损算最多买几手 |
| 回测 `quant/backtest.py` | 两种进场 × 两种出场规则在历史日 K 上的表现 |

规则（`quant/config.py`）：
- 进场：`left_low` 回到前 60 日低点上方 3% 内；`ma20_breakout` 放量站上 20 日线
- 出场：`fixed` 止损 / +15% 止盈 / 最多 20 个交易日；`ma20` 止损 / 收盘跌破 20 日线

数据：日 K 来自 [baostock](http://baostock.com)（前复权），实时行情来自东方财富公开接口。

## 环境

- Windows（弹窗、定时任务、委托客户端自动化都依赖 Windows）
- Python 3.10+，电脑时区设为北京时间（UTC+8）
- 可选：飞书（自建应用）、Obsidian、同花顺系「网上股票交易系统5.0」委托客户端（成交同步用）

```powershell
git clone https://github.com/ED-dddddi-li/a-share-watch-assistant.git
cd a-share-watch-assistant
python -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
.venv\Scripts\python.exe -m pytest -q tests
```

## 配置

1. **`quant/config.py`**：改 `STOCKS`（初始自选股）、`OBSIDIAN_DIR`（Obsidian 库里放投资笔记的文件夹）、`RISK`（仓位/止损检查线）。
2. **飞书机器人**（可选，推荐）：
   1. [飞书开放平台](https://open.feishu.cn/app) 创建企业自建应用，添加「机器人」能力
   2. 权限管理 → 批量导入：`{"scopes": {"tenant": ["im:message:send_as_bot", "im:message.p2p_msg:readonly"], "user": []}}`
   3. 把 App ID / App Secret 存成用户环境变量（**不要写进代码**）：
      ```powershell
      [Environment]::SetEnvironmentVariable("FEISHU_APP_ID", "cli_xxx", "User")
      $s = Read-Host "App Secret"; [Environment]::SetEnvironmentVariable("FEISHU_APP_SECRET", $s.Trim(), "User")
      ```
   4. 先运行 `.venv\Scripts\python.exe -X utf8 quant\feishu_bot.py` 让长连接连上，再到「事件与回调」选**使用长连接接收事件**、添加事件 `im.message.receive_v1`
   5. 创建版本并发布（可用范围只选自己）
   6. 在飞书里私聊机器人发「帮助」：**第一个私聊的人会被绑定为接收人**（存在 `quant/data/feishu_user.json`，删掉可重新绑定）
   - 不想建应用也可以只用群机器人 Webhook：设环境变量 `FEISHU_WEBHOOK`（只能推送，不能收指令）
3. **定时任务**（可选）：`powershell -ExecutionPolicy Bypass -File scripts\register_task.ps1`，工作日 15:10 跑「成交同步 → 交易复盘 → 收盘信号」。

## 使用

```powershell
.venv\Scripts\python.exe -X utf8 quant\link.py              # 盯盘 + 飞书 + Obsidian（日常用这个）
.venv\Scripts\python.exe -X utf8 quant\monitor.py --once    # 查一次现状
.venv\Scripts\python.exe -X utf8 quant\monitor.py --close   # 收盘信号
.venv\Scripts\python.exe -X utf8 quant\backtest.py          # 回测
.venv\Scripts\python.exe -X utf8 review\review.py           # 交易复盘（先把券商「历史成交」导出到 trades\）
.venv\Scripts\python.exe -X utf8 quant\broker_sync.py --now # 立刻同步当日成交
```

想双击就用：`uvx --python 3.12 pyinstaller --onefile --name 盯盘联动 --distpath . launcher/launcher.py`，生成的 exe 放在项目根目录（它只是启动器，调用 `.venv` 跑 `quant/link.py`，只允许开一个）。

### 飞书指令

| 指令 | 作用 |
|---|---|
| `买 600519 100 1500` / `卖 600519 100 1600` | 记买卖（已有持仓算加仓/减仓，卖完标已平仓），附带仓位和止损检查 |
| `止损 600519 1400` | 设止损价（写进交易日志，盯盘按它判断出场） |
| `持仓` / `风险` | 持仓盈亏 / 仓位占比、止损距离、跌破止损仍持有 |
| `资金 100000` | 设总资产（成交同步时也会从委托客户端自动读） |
| `算 600519 1400 [买入价]` | 按止损和检查线算最多买几手 |
| `自选` / `加自选 000001` / `删自选 000001` | 看和改自选股 |
| `提醒 000001 跌破 10` / `涨到 12` / `取消` | 设提醒线 |
| `600519` | 查行情 |

代码和股票名称都能用。

## 成交同步的安全边界

`broker_sync.py` 用 pywinauto 操作委托客户端，**只做两件事**：左侧菜单点「查询 → 当日成交 / 资金股票」，在表格里按 Ctrl+S 另存为。
- 你在用电脑时会等你空闲 1 分钟再动（最多等 40 分钟），做完把原来的窗口切回来
- 客户端没开、被锁定、出现任何认不出的对话框就停手并飞书通知，**不会输入任何密码**
- 按合同编号去重，飞书手动记过的同一笔也会识别出来跳过
- 只在「网上股票交易系统5.0」（同花顺系，菜单项 `查询[F4]`）上测过；其他券商客户端的控件可能不同

## 目录

```
quant/      盯盘、规则、回测、飞书、Obsidian、持仓、自选、风控、成交同步
review/     交易复盘
launcher/   exe 启动器源码
scripts/    收盘定时任务
tests/      离线测试（不联网、不碰真实笔记）
```

个人数据（`trades/`、`reports/`、`logs/`、`quant/data/`）都在 `.gitignore` 里，不会被提交。

## 已知局限

- 规则很简单，回测样本少；盘中信号用实时价 + 量比，和按收盘价的回测口径不完全一致，盘中会多一些假信号
- 日 K 是前复权价，持仓成本是实际成交价，除权后止损判断会有小偏差
- 只有东方财富一个实时行情源，偶尔超时；节假日只能靠行情交易日判断
- 电脑要开着、程序要开着才会盯盘

## License

[MIT](LICENSE)
