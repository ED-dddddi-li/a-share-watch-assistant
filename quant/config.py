"""配置。只出信号和提醒，不下单。所有数字都是可以改的假设，不是投资建议。

每只股票选一种进场规则 + 一种出场规则：
  进场 entry："left_low"     左侧低点：价格回到前 60 日最低价上方 3% 以内且没跌破；止损 = 该低点下方 3%
              "ma20_breakout" 右侧突破：由下向上站上 20 日线且放量；止损 = 买入价下方 8%
  出场 exit： "fixed"        止损 / 止盈 +15% / 最多持有 20 个交易日
              "ma20"         止损 / 收盘跌破 20 日线（左侧买入的要先站上过 20 日线才启用）
先跑 quant/backtest.py 看看每只票哪种组合在历史上相对好一些（样本通常很少，只能参考）。
"""

# 自选股：配了 OBSIDIAN_DIR 后以 Obsidian「自选股.md」里的表格为准（见 watchlist.py，飞书「加自选 / 删自选 / 提醒」也改那张表），
# 下面只在那篇笔记第一次生成时作为初始内容；OBSIDIAN_DIR = None 时直接用这里。示例股票，换成你自己的。
STOCKS = {
    "600519": dict(name="贵州茅台", entry="ma20_breakout", exit="ma20", below=None, above=None),
    "000001": dict(name="平安银行", entry="left_low", exit="fixed", below=None, above=None),
}
# below / above：盘中价格提醒线，跌破 / 涨到就提醒，None 表示不用。

# 持仓：配了 OBSIDIAN_DIR 后从 Obsidian「交易日志」里 状态: 持仓中 的笔记读取（见 positions.py），买卖可在飞书回复指令记录。
# 下面只在 OBSIDIAN_DIR = None 时使用，格式：
#   "600519": dict(entry_price=1500.0, entry_date="2026-01-05", shares=100, stop=1400.0),   # stop 可选，不填按进场规则算
POSITIONS = {}

# 仓位和止损纪律的检查线（只提醒不拦截）。下面是常见的风控经验值，不是建议，按自己能承受的改：
RISK = dict(
    max_position=0.30,   # 单只股票市值 ≤ 总资产的 30%
    max_total=0.80,      # 所有持仓市值 ≤ 总资产的 80%
    max_trade_loss=0.02, # 单笔打到止损的亏损 ≤ 总资产的 2%（「算」指令按这个算最多买多少）
)

# 持仓里不在 STOCKS 的票，用这组规则判断出场（止损 = 买入价下方 8%，收盘跌破 20 日线出场）
DEFAULT_RULE = dict(entry="ma20_breakout", exit="ma20")

PARAMS = dict(
    lookback=60,        # 左侧：支撑 = 前 N 日最低价
    near=0.03,          # 左侧：现价在支撑上方这个比例以内
    left_stop=0.03,     # 左侧：止损在支撑下方这个比例
    vol_mult=1.5,       # 右侧：成交量 > 5 日均量的倍数（盘中用量比代替）
    right_stop=0.08,    # 右侧：止损在买入价下方这个比例
    take_profit=0.15,   # fixed 出场：止盈
    max_hold=20,        # fixed 出场：最多持有交易日
    cost=0.0015,        # 回测：每笔双边成本
)

HISTORY_START = "2023-10-01"    # 回测和计算指标用的日K起点
WATCH_INTERVAL = 30             # 盘中轮询间隔（秒）

# 报告、提醒、交易日志、自选股写进 Obsidian 库里的这个文件夹，例如 r"C:\Users\you\Documents\Obsidian Vault\投资"。
# None = 不用 Obsidian（自选用 STOCKS、持仓用 POSITIONS；飞书买卖指令和收盘同步需要 Obsidian）。
OBSIDIAN_DIR = None

# 密钥都不写在这里，放环境变量：FEISHU_APP_ID / FEISHU_APP_SECRET（飞书自建应用），FEISHU_WEBHOOK（群机器人，可选）。
