"""回测：每只股票把 2 种进场 × 2 种出场都跑一遍，报告写到 reports/quant_backtest_日期.md。

用法：.venv/Scripts/python.exe -X utf8 quant/backtest.py
规则：信号日收盘确认 → 次日开盘买入；买入当天不能卖；持仓期间不重复开仓；每笔扣 cost。
"""
from __future__ import annotations

import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import config
import data
import obsidian
import rules
import watchlist

ENTRIES = {"left_low": "左侧低点", "ma20_breakout": "放量站上20日线"}
EXITS = {"fixed": "止损/止盈15%/20天", "ma20": "止损/跌破20日线"}
REPORT_DIR = Path(__file__).parent.parent / "reports"


def run(df, entry_rule, exit_rule, p):
    trades, i = [], 0
    while i < len(df) - 1:
        if not rules.entry_signal(df, i, entry_rule, p):
            i += 1
            continue
        b = i + 1
        entry = float(df["open"].iloc[b])
        pos = rules.new_position(df, i, b, entry, entry_rule, p)
        if pos["stop"] >= entry:            # 跳空低开到止损下方，放弃
            i += 1
            continue
        j, reason = rules.replay(df, pos, exit_rule, p)
        if j is None:
            j, reason = len(df) - 1, "未平仓"
        ret = float(df["close"].iloc[j]) / entry - 1 - p["cost"]
        trades.append(dict(buy_date=df["date"].iloc[b], buy=entry, stop=pos["stop"], sell_date=df["date"].iloc[j],
                           sell=float(df["close"].iloc[j]), reason=reason, ret=ret * 100, days=j - b))
        i = j + 1
    return trades


def stats(trades):
    if not trades:
        return None
    rets = [t["ret"] for t in trades]
    wins, losses = [r for r in rets if r > 0], [r for r in rets if r <= 0]
    eq, peak, mdd = 1.0, 1.0, 0.0
    for r in rets:
        eq *= 1 + r / 100
        peak = max(peak, eq)
        mdd = min(mdd, eq / peak - 1)
    pl = (sum(wins) / len(wins)) / abs(sum(losses) / len(losses)) if wins and losses else float("nan")
    return dict(n=len(rets), win=len(wins) / len(rets) * 100, avg=sum(rets) / len(rets), pl=pl,
                total=(eq - 1) * 100, mdd=mdd * 100, worst=min(rets))


def main():
    p = config.PARAMS
    stocks = watchlist.load()                     # Obsidian「自选股」表
    dfs = data.daily(list(stocks), config.HISTORY_START)
    lines = [f"# 量化回测 {date.today()}", "",
             "> 只是历史数据上的规则统计，样本很少，不代表以后的表现，不构成投资建议。", "",
             f"规则参数：{p}", ""]
    for code, cfg in stocks.items():
        df = dfs[code]
        hold = (df["close"].iloc[-1] / df["close"].iloc[0] - 1) * 100
        lines += [f"## {code} {cfg['name']}", "",
                  f"{df['date'].iloc[0]} ~ {df['date'].iloc[-1]}，{len(df)} 根日K，同期一直拿着 {hold:+.1f}%", "",
                  "| 进场 | 出场 | 笔数 | 胜率 | 平均每笔 | 盈亏比 | 连续复利 | 最大回撤 | 单笔最差 | 当前配置 |",
                  "|---|---|---|---|---|---|---|---|---|---|"]
        details = []
        for e, en in ENTRIES.items():
            for x, xn in EXITS.items():
                tr = run(df, e, x, p)
                s = stats(tr)
                mark = "✅" if (cfg["entry"], cfg["exit"]) == (e, x) else ""
                if s:
                    lines.append(f"| {en} | {xn} | {s['n']} | {s['win']:.0f}% | {s['avg']:+.2f}% | {s['pl']:.2f} | "
                                 f"{s['total']:+.1f}% | {s['mdd']:.1f}% | {s['worst']:+.2f}% | {mark} |")
                else:
                    lines.append(f"| {en} | {xn} | 0 | - | - | - | - | - | - | {mark} |")
                details.append(f"\n**{en} + {xn}**\n")
                details += [f"- {t['buy_date']} 买 {t['buy']:.2f}（止损 {t['stop']:.2f}）→ {t['sell_date']} 卖 {t['sell']:.2f} "
                            f"{t['reason']} {t['ret']:+.2f}% 持 {t['days']} 天" for t in tr]
        lines += ["", "<details><summary>逐笔明细</summary>", *details, "", "</details>", ""]
    REPORT_DIR.mkdir(exist_ok=True)
    out = REPORT_DIR / f"quant_backtest_{date.today()}.md"
    out.write_text("\n".join(lines), encoding="utf-8")
    print("\n".join(l for l in lines if l.startswith(("#", "|", "20", ">"))))
    print(f"\n报告：{out}")
    links = "、".join(f"[[{c} {cfg['name']}]]" for c, cfg in stocks.items())
    ob = obsidian.write(f"量化报告/回测/{date.today()} 回测.md", "\n".join(lines) + f"\n\n相关：[[投资主页]]、{links}",
                        dict(type="回测", date=date.today(), tags="[投资, 回测]"))
    if ob:
        print(f"Obsidian：{ob}")


if __name__ == "__main__":
    main()
