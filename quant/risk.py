"""仓位和止损纪律：只把数字摆出来、超线就提醒，不拦你下单，也不替你决定止损价。

总资产存在 quant/data/account.json：收盘同步时从委托软件「资金股票」页读，或在飞书发「资金 15000」手动设。
检查线在 config.RISK。
"""
from __future__ import annotations

import json
import math
from datetime import datetime
from pathlib import Path

import config
import data
import positions

ACCOUNT = Path(__file__).parent / "data" / "account.json"


def capital() -> float | None:
    return json.loads(ACCOUNT.read_text(encoding="utf-8")).get("capital") if ACCOUNT.exists() else None


def set_capital(value: float, source: str) -> str:
    ACCOUNT.parent.mkdir(exist_ok=True)
    ACCOUNT.write_text(json.dumps(dict(capital=round(value, 2), source=source,
                                       updated=datetime.now(data.BEIJING).strftime("%Y-%m-%d %H:%M")),
                                  ensure_ascii=False), encoding="utf-8")
    return f"总资产记为 {value:.2f} 元（{source}），仓位占比按它算"


def _pct(x: float) -> str:
    return f"{x * 100:.0f}%"


def check_buy(code: str, price: float, shares: int, before: dict | None) -> list[str]:
    """记一笔买入之后调用：before = 买之前这只的持仓（没有就 None）。返回要提醒的话。"""
    r, cap, out = config.RISK, capital(), []
    if before and price < before["entry_price"] - 1e-9:
        out.append(f"⚠ 这是摊平：在成本 {before['entry_price']:.3f} 下方又买了（越跌越买容易越亏越多，确认这在你的计划里）")
    pos = positions.load().get(code)
    if not pos:
        return out
    if not pos.get("stop"):
        out.append(f"⚠ 还没设止损。想好亏到哪里走，回「止损 {code} 价格」")
    if not cap:
        out.append("（不知道总资产，没法算仓位占比。发「资金 总资产金额」设一下）")
        return out
    value = pos["shares"] * price
    out.append(f"这只现在 {pos['shares']} 股约 {value:.0f} 元，占总资产 {_pct(value / cap)}")
    if value / cap > r["max_position"]:
        out.append(f"⚠ 超过单只上限 {_pct(r['max_position'])}")
    total = sum(p["shares"] * (price if c == code else p["entry_price"]) for c, p in positions.load().items())
    if total / cap > r["max_total"]:
        out.append(f"⚠ 总持仓约 {total:.0f} 元，占 {_pct(total / cap)}，超过总仓位上限 {_pct(r['max_total'])}")
    if pos.get("stop"):
        loss = (pos["entry_price"] - pos["stop"]) * pos["shares"]
        out.append(f"打到止损 {pos['stop']} 约亏 {loss:.0f} 元，占总资产 {_pct(loss / cap)}")
        if loss / cap > r["max_trade_loss"]:
            out.append(f"⚠ 超过单笔最大亏损 {_pct(r['max_trade_loss'])}")
    return out


def overview(quote=data.quote) -> str:
    """飞书「风险」和收盘日报用：每只的占比、止损距离、全部打止损会亏多少。"""
    pos, cap, r = positions.load(), capital(), config.RISK
    if not pos:
        return "没有持仓"
    lines, total, worst, no_stop = [], 0.0, 0.0, []
    for code, p in pos.items():
        q = quote(code)
        value = p["shares"] * q["price"]
        total += value
        share = f"，占 {_pct(value / cap)}" if cap else ""
        if p.get("stop"):
            loss = (q["price"] - p["stop"]) * p["shares"]
            worst += max(loss, 0)
            gap = (p["stop"] / q["price"] - 1) * 100
            stop = f"止损 {p['stop']}（离现价 {gap:+.1f}%）"
            if q["price"] <= p["stop"]:
                stop = f"⚠ 现价 {q['price']:.2f} 已跌破止损 {p['stop']}，仍在持有"
        else:
            stop = "⚠ 没设止损"
            no_stop.append(code)
        lines.append(f"{code} {q['name']} {p['shares']} 股 {value:.0f} 元{share}，{stop}")
    if cap:
        lines.append(f"总持仓 {total:.0f} 元，占总资产 {_pct(total / cap)}（上限 {_pct(r['max_total'])}）")
        if worst:
            lines.append(f"已设止损的全部打到止损，约再亏 {worst:.0f} 元（{_pct(worst / cap)}）")
    else:
        lines.append("（不知道总资产，发「资金 金额」设置后能看占比）")
    if no_stop:
        lines.append(f"没设止损：{'、'.join(no_stop)}。回「止损 代码 价格」设置")
    return "\n".join(lines)


def size(code: str, price: float, stop: float) -> str:
    """「算」指令：按单笔最大亏损和单只上限，算最多买多少股。"""
    cap, r = capital(), config.RISK
    if not cap:
        return "不知道总资产，先发「资金 金额」"
    if stop >= price:
        return "止损价要低于买入价"
    by_loss = cap * r["max_trade_loss"] / (price - stop)
    by_pos = cap * r["max_position"] / price
    lots = math.floor(min(by_loss, by_pos) / 100)
    limit = "单笔最大亏损" if by_loss < by_pos else "单只仓位上限"
    if lots < 1:
        return (f"按 {price} 买、{stop} 止损：{limit}只允许不到 1 手（{min(by_loss, by_pos):.0f} 股），"
                f"要么止损放近一点，要么不买")
    sh = lots * 100
    return (f"按 {price} 买、{stop} 止损（{(stop / price - 1) * 100:+.1f}%）：最多 {sh} 股约 {sh * price:.0f} 元，"
            f"打到止损亏 {(price - stop) * sh:.0f} 元（受「{limit}」限制）。只是按你设的检查线算的，不是建议")
