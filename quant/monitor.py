"""信号与盯盘。只提醒，不下单。

用法（在项目根目录下）：
  .venv/Scripts/python.exe -X utf8 quant/monitor.py           # 盘中盯盘：每 WATCH_INTERVAL 秒查一次，Ctrl+C 退出
  .venv/Scripts/python.exe -X utf8 quant/monitor.py --once    # 盘中只查一次并打印现状
  .venv/Scripts/python.exe -X utf8 quant/monitor.py --close   # 收盘后（15:00 以后）：用当日收盘价出信号，写 reports/quant_signals_日期.md
  .venv/Scripts/python.exe -X utf8 quant/monitor.py --test    # 测试弹窗和飞书推送

盘中“放量”用量比判断（成交量还没走完，不能和 5 日均量直接比），收盘模式用成交量 / 前 5 日均量，和回测一致。
"""
from __future__ import annotations

import sys
import time
from datetime import date, datetime
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).parent))
import config
import data
import notify
import obsidian
import positions
import rules
import watchlist as watchlist_store

ENTRY_NAME = {"left_low": "左侧低点", "ma20_breakout": "放量站上20日线"}
REPORT_DIR = Path(__file__).parent.parent / "reports"
HINT = {"entry": "已买入就在飞书回复：买 {code} 股数 成交价", "exit": "已卖出就在飞书回复：卖 {code} 股数 成交价"}


def watchlist() -> dict[str, dict]:
    """Obsidian「自选股」表 + 持仓里不在自选股的票（用 config.DEFAULT_RULE）。"""
    out = dict(watchlist_store.load())
    for code, pos in positions.load().items():
        out.setdefault(code, dict(name=pos.get("name") or code, below=None, above=None, **config.DEFAULT_RULE))
    return out


def with_live_bar(df: pd.DataFrame, q: dict) -> pd.DataFrame:
    """在已收盘日K后面接一根当前交易日的实时K。
    不按电脑日期判断（电脑日期和行情交易日可能对不上），而是看昨收：最后一根收盘 = 昨收 → 追加；
    倒数第二根收盘 = 昨收 → 日K里已含当前交易日，替换掉最后一根。"""
    close = lambda k: round(float(df["close"].iloc[k]), 2)
    prev = round(q["prev_close"], 2)
    if len(df) >= 2 and close(-1) != prev and close(-2) == prev:
        df = df.iloc[:-1]
    elif close(-1) != prev:
        print(f"注意：日K最后收盘 {close(-1)} 和行情昨收 {prev} 对不上（可能除权或数据未更新），按追加处理")
    live = dict(date="实时", open=q["open"], high=q["high"], low=q["low"], close=q["price"], volume=q["volume"])
    return pd.concat([df, pd.DataFrame([live])], ignore_index=True)


def evaluate(code: str, cfg: dict, df: pd.DataFrame, vol_ratio: float | None) -> tuple[list[tuple[str, str]], str]:
    """对最后一根K线出信号。返回 ([(规则键, 提醒文字)], 状态说明)。"""
    p, i = config.PARAMS, len(df) - 1
    price = float(df["close"].iloc[i])
    m20 = float(df["close"].iloc[i - 19:i + 1].mean())
    hits = []
    state = f"现价 {price:.2f} | 20日线 {m20:.2f}"
    if vol_ratio is not None:
        state += f" | 量比 {vol_ratio:.2f}"
    s = rules.support(df, i, p)
    if s:
        state += f" | 前{p['lookback']}日低点 {s:.2f}"

    pos_cfg = positions.load().get(code)
    if pos_cfg:
        after = df.index[df["date"] >= pos_cfg["entry_date"]]
        if len(after) == 0 or after[0] < 1:
            state += " | 持仓日期不在数据范围内，无法判断出场"
        else:
            entry_i = int(after[0])
            pos = rules.new_position(df, entry_i - 1, entry_i, pos_cfg["entry_price"], cfg["entry"], p)
            if pos_cfg.get("stop"):                     # 手动填了止损价就用自己的，不用规则算的
                pos["stop"] = float(pos_cfg["stop"])
            j, reason = rules.replay(df, pos, cfg["exit"], p)
            state += f" | 持仓成本 {pos['entry_price']:.2f} 止损 {pos['stop']:.2f}"
            if j == i:
                hits.append(("exit", f"出场信号（{reason}）：现价 {price:.2f}，成本 {pos['entry_price']:.2f}，"
                                     f"止损 {pos['stop']:.2f}，20日线 {m20:.2f}"))
            elif j is not None:
                hits.append(("exit_past", f"按规则在 {df['date'].iloc[j]} 已触发出场（{reason}），"
                                          f"当天收盘 {df['close'].iloc[j]:.2f}；如果已卖出，在飞书回复「卖 {code} 股数 成交价」或把交易日志状态改成已平仓"))
    elif rules.entry_signal(df, i, cfg["entry"], p, vol_ratio):
        stop = rules.initial_stop(df, i, cfg["entry"], price, p)
        hits.append(("entry", f"进场信号（{ENTRY_NAME[cfg['entry']]}）：现价 {price:.2f}，"
                              f"按规则止损参考 {stop:.2f}（{(stop / price - 1) * 100:+.1f}%），20日线 {m20:.2f}"))

    if cfg.get("below") is not None and price <= cfg["below"]:
        hits.append(("below", f"跌到 {price:.2f}，已到提醒价 {cfg['below']:.2f} 以下"))
    if cfg.get("above") is not None and price >= cfg["above"]:
        hits.append(("above", f"涨到 {price:.2f}，已到提醒价 {cfg['above']:.2f} 以上"))
    return hits, state


def close_mode():
    wl = watchlist()
    dfs = data.daily(list(wl), config.HISTORY_START)
    lines = [f"# 收盘信号 {date.today()}", "", "> 规则信号，仅供参考，不构成投资建议。不下单。", ""]
    all_hits = []
    for n, (code, cfg) in enumerate(wl.items()):
        if n:
            time.sleep(2)
        # baostock 当天日K要到晚上才更新，下午跑时用行情接口的收盘价接上当天这根
        df = with_live_bar(dfs[code], data.quote(code))
        hits, state = evaluate(code, cfg, df, None)
        lines += [f"## {code} {cfg['name']}（当日收盘，前一根日K {df['date'].iloc[-2]}）", "",
                  f"规则：{ENTRY_NAME[cfg['entry']]} + {cfg['exit']} 出场", "", state, ""]
        lines += [f"- **{m}**" for _, m in hits] or ["- 无信号"]
        lines.append("")
        all_hits += [f"{code} {cfg['name']}：{m}" for _, m in hits]
    REPORT_DIR.mkdir(exist_ok=True)
    out = REPORT_DIR / f"quant_signals_{date.today()}.md"
    out.write_text("\n".join(lines), encoding="utf-8")
    print("\n".join(lines))
    print(f"报告：{out}")
    links = "、".join(f"[[{c} {cfg['name']}]]" for c, cfg in wl.items())
    ob = obsidian.write(f"量化报告/收盘信号/{date.today()} 收盘信号.md",
                        "\n".join(lines) + f"\n相关：[[投资主页]]、{links}",
                        dict(type="收盘信号", date=date.today(), signals=len(all_hits), tags="[投资, 信号]"))
    if ob:
        print(f"Obsidian：{ob}")
    if all_hits:
        notify.alert(f"收盘信号 {date.today()}", "\n".join(all_hits), block=True)


def market_open(now: datetime) -> bool:
    """交易时段（北京时间）：工作日 9:15-11:30、13:00-15:00。节假日这里判断不了，靠日报里的行情交易日过滤。"""
    t = now.strftime("%H:%M")
    return now.weekday() < 5 and ("09:15" <= t <= "11:30" or "13:00" <= t <= "15:00")


def daily_report(fired_msgs: list[str]) -> str | None:
    """收盘日报：持仓盈亏、自选现价和提醒线、今天触发的信号。今天没开市（节假日）返回 None。"""
    import feishu_bot
    import risk
    wl = watchlist()
    today = datetime.now(data.BEIJING).date().isoformat()
    if not wl or data.quote(next(iter(wl)))["trade_date"] != today:
        return None
    lines = [f"【收盘日报 {today}】", "", "持仓：", feishu_bot.holdings_text() or "无", "",
             "仓位和止损：", risk.overview(), "",
             "自选：", feishu_bot.watchlist_text() or "无", "",
             "今天触发的信号（盯盘开着时才有记录）：", *(fired_msgs or ["无"]), "",
             "（规则统计，仅供参考，不构成投资建议）"]
    return "\n".join(lines)


def watch(once: bool):
    dfs, day = {}, date.today()
    fired, fired_msgs, reported, paused = set(), [], None, False
    print(f"开始盯盘：{', '.join(watchlist())}（Obsidian 自选股 + 持仓），交易时段每 {config.WATCH_INTERVAL} 秒一次，"
          f"15:20 后飞书推送日报。只提醒，不下单。关闭窗口或 Ctrl+C 退出。")
    while True:
        now = datetime.now(data.BEIJING)
        if date.today() != day:                                        # 跨天：重新拉日K，清空当天记录
            dfs, day, fired_msgs = {}, date.today(), []
        if not once and not market_open(now):
            if now.weekday() < 5 and now.strftime("%H:%M") >= "15:20" and reported != now.date():
                reported = now.date()
                sent_file = Path(data.CACHE_DIR) / "daily_report_sent.txt"   # 记在文件里：重开程序不重复发
                if sent_file.exists() and sent_file.read_text().strip() == now.date().isoformat():
                    pass
                else:
                    try:
                        text = daily_report(fired_msgs)
                        if text:
                            notify.push(text)
                            print(f"[{now:%H:%M:%S}] 已推送收盘日报", flush=True)
                        sent_file.parent.mkdir(exist_ok=True)
                        sent_file.write_text(now.date().isoformat())
                    except Exception as e:
                        reported = None                                # 失败下一分钟再试
                        print(f"[{now:%H:%M:%S}] 收盘日报失败：{e}", flush=True)
            if not paused:
                print(f"[{now:%H:%M:%S}] 非交易时段，暂停查询行情（交易日 9:15-11:30、13:00-15:00 自动恢复）", flush=True)
                paused = True
            time.sleep(60)
            continue
        paused = False
        wl = watchlist()                                               # 每轮重读：飞书/手机改了自选、持仓马上生效
        missing = [c for c in wl if c not in dfs]
        if missing:
            dfs.update(data.daily(missing, config.HISTORY_START))
        summary = []
        for code, cfg in wl.items():
            try:
                q = data.quote(code)
                hits, state = evaluate(code, cfg, with_live_bar(dfs[code], q), q["vol_ratio"])
                summary.append(f"{q['name']} {q['price']:.2f}({q['pct']:+.2f}%)")
                if once:
                    print(f"{code} {q['name']} ({q['pct']:+.2f}%) {state}")
                for key, msg in hits:
                    if (date.today(), code, key) not in fired:
                        fired.add((date.today(), code, key))
                        fired_msgs.append(f"{datetime.now(data.BEIJING):%H:%M} {code} {q['name']}：{msg}")
                        hint = HINT.get(key, "").format(code=code)
                        notify.alert(f"{code} {q['name']}", msg + ("\n" + hint if hint else ""))
            except Exception as e:
                print(f"[{datetime.now():%H:%M:%S}] {code} 获取行情失败：{e}", flush=True)
            time.sleep(2)                                              # 请求太密会被接口断开
        if not once:                                                   # 心跳：没信号时也能看出在跑
            print(f"[{datetime.now():%H:%M:%S}] {' | '.join(summary) or '本轮行情全部获取失败'}  无新信号则不提醒", flush=True)
        if once:
            time.sleep(3)
            return
        time.sleep(config.WATCH_INTERVAL)


if __name__ == "__main__":
    try:
        if "--test" in sys.argv:
            notify.alert("测试提醒", "弹窗和推送正常。这只是测试，不是行情信号。", block=True)
        elif "--close" in sys.argv:
            close_mode()
        else:
            watch("--once" in sys.argv)
    except KeyboardInterrupt:
        print("已退出盯盘")
