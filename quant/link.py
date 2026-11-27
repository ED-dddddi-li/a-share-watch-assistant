"""三者联动：盘中盯盘 + 飞书机器人 + Obsidian 交易日志。只提醒和记录，不下单。

  .venv/Scripts/python.exe -X utf8 quant/link.py

- 盯盘每 WATCH_INTERVAL 秒查一次自选股和 Obsidian 里的持仓，有进出场信号就弹窗 + 飞书私聊 + 记进 Obsidian 盯盘提醒
- 你下完单在飞书回「买 / 卖 代码 股数 成交价」，交易日志自动新建或更新，盯盘下一轮按新持仓判断
- 在 Obsidian（包括手机）改交易日志里的止损价、数量，也会在下一轮生效
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import feishu_bot
import monitor

if __name__ == "__main__":
    feishu_bot.start()
    try:
        monitor.watch(once=False)
    except KeyboardInterrupt:
        print("已退出")
