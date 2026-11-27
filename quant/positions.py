"""持仓 = Obsidian「交易日志」里 状态: 持仓中 的笔记。飞书买卖指令也通过这里写回笔记。

在手机上改笔记里的 买入价 / 数量 / 止损价，同步回电脑后盯盘下一轮就按新值判断。
没配 OBSIDIAN_DIR 时退回 config.POSITIONS。
"""
from __future__ import annotations

import re
from pathlib import Path

import config

HOLDING, CLOSED = "持仓中", "已平仓"


def journal_dir() -> Path | None:
    return Path(config.OBSIDIAN_DIR) / "交易日志" if config.OBSIDIAN_DIR else None


def _props(text: str) -> dict:
    m = re.match(r"---\n(.*?)\n---", text, re.S)
    out = {}
    for line in (m.group(1).splitlines() if m else []):
        if ":" in line:
            k, v = line.split(":", 1)
            out[k.strip()] = v.strip().strip('"')
    return out


def _set(text: str, key: str, value) -> str:
    """改属性区里的一行（只改第一个 --- 块内）。"""
    head_end = text.index("\n---", 3)
    head = re.sub(rf"^{key}:.*$", f"{key}: {value}", text[:head_end], count=1, flags=re.M)
    return head + text[head_end:]


def _num(v: str) -> float | None:
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def _holding_notes() -> dict[str, Path]:
    d = journal_dir()
    out = {}
    for f in sorted(d.glob("*.md")) if d and d.exists() else []:
        p = _props(f.read_text(encoding="utf-8"))
        if p.get("状态") == HOLDING and p.get("代码"):
            out[p["代码"]] = f                                   # 同一代码多篇时取文件名最新的
    return out


_LOG = re.compile(r"^- (\d{4}-\d{2}-\d{2}) (买入|加仓|减仓|卖出) (\d+) 股 @ ([\d.]+)", re.M)


def has_record(code: str, day: str, side: str, shares: int, price: float) -> bool:
    """交易日志里是不是已经记过这笔（飞书手动记的、或之前同步过的），避免自动同步重复记。
    认两种：操作记录行「- 日期 买入/加仓/减仓/卖出 N 股 @ 价格」；或首笔买入就建的笔记（买入日期/买入价/数量正好对上）。"""
    d = journal_dir()
    words = ("买入", "加仓") if side == "buy" else ("减仓", "卖出")
    for f in d.glob("*.md") if d and d.exists() else []:
        text = f.read_text(encoding="utf-8")
        p = _props(text)
        if p.get("代码") != code:
            continue
        for dd, w, n, px in _LOG.findall(text):
            if dd == day and w in words and int(n) == shares and abs(float(px) - price) < 0.0006:
                return True
        if side == "buy" and p.get("买入日期") == day and _num(p.get("数量")) == shares \
                and abs((_num(p.get("买入价")) or 0) - price) < 0.0006:
            return True
    return False


def load() -> dict[str, dict]:
    """{代码: dict(entry_price, entry_date, shares, name, stop?, file)}。缺买入价/数量的笔记跳过。"""
    if not journal_dir():
        return dict(config.POSITIONS)
    out = {}
    for code, f in _holding_notes().items():
        p = _props(f.read_text(encoding="utf-8"))
        price, shares = _num(p.get("买入价")), _num(p.get("数量"))
        if not price or not shares:
            print(f"注意：{f.name} 缺买入价或数量，没当成持仓")
            continue
        pos = dict(entry_price=price, entry_date=p.get("买入日期", ""), shares=int(shares),
                   name=p.get("名称", ""), file=f)
        if _num(p.get("止损价")):
            pos["stop"] = _num(p.get("止损价"))
        out[code] = pos
    return out


def _log_line(text: str, line: str) -> str:
    """操作记录插到「## 卖出后复盘」前面；没有这一节就追加到末尾。"""
    mark = "\n## 卖出后复盘"
    i = text.find(mark)
    return text.rstrip("\n") + f"\n{line}\n" if i < 0 else text[:i].rstrip("\n") + f"\n{line}\n" + text[i:]


NEW_NOTE = """---
type: 交易
代码: "{code}"
名称: {name}
状态: 持仓中
方向: 买入
买入日期: {day}
买入价: {price}
数量: {shares}
止损价: {stop}
目标价:
卖出日期:
卖出价:
收益率:
依据规则:
来源: 飞书指令
tags: [投资, 交易]
---

<!-- 由飞书「买」指令自动生成。理由和计划请自己补；在这里改 止损价 / 数量，盯盘会跟着变。 -->

## 买入前（下单前写）
- 为什么买：
- 最多亏多少（止损价 / 占总资金比例）：
- 什么情况下卖：

## 持有中
- {day} 买入 {shares} 股 @ {price}

## 卖出后复盘
- 实际结果：
- 有没有按计划执行？没执行的原因：
- 下次遇到类似情况怎么做：

相关：[[投资主页]]
"""


def buy(code: str, name: str, shares: int, price: float, day: str, stop: float | None = None) -> str:
    d = journal_dir()
    if not d:
        return "没配置 OBSIDIAN_DIR，无法写交易日志"
    f = _holding_notes().get(code)
    if f:                                                      # 已有持仓：加仓，算新的平均成本
        text = f.read_text(encoding="utf-8")
        p = _props(text)
        old_px, old_sh = float(p["买入价"]), int(float(p["数量"]))
        total = old_sh + shares
        avg = (old_px * old_sh + price * shares) / total
        text = _set(_set(text, "买入价", f"{avg:.3f}"), "数量", total)
        text = _log_line(text, f"- {day} 加仓 {shares} 股 @ {price}，持仓 {total} 股，均价 {avg:.3f}")
        f.write_text(text, encoding="utf-8")
        return f"已记加仓：{code} {name} +{shares} 股 @ {price}，现持 {total} 股，均价 {avg:.3f}\n笔记：{f.name}"
    d.mkdir(parents=True, exist_ok=True)
    f = d / f"{day} {code} {name}.md"
    f.write_text(NEW_NOTE.format(code=code, name=name, day=day, price=price, shares=shares,
                                 stop=stop if stop else ""), encoding="utf-8")
    return f"已记买入：{code} {name} {shares} 股 @ {price}\n笔记：{f.name}\n盯盘已按这笔持仓判断出场；止损可回复「止损 {code} 价格」"


def sell(code: str, shares: int, price: float, day: str) -> str:
    f = _holding_notes().get(code)
    if not f:
        return f"交易日志里没有 {code} 的持仓中笔记，没记录。先「买」再「卖」，或在 Obsidian 里把状态改成持仓中"
    text = f.read_text(encoding="utf-8")
    p = _props(text)
    entry, held = float(p["买入价"]), int(float(p["数量"]))
    ret = (price / entry - 1) * 100
    if shares >= held:
        for k, v in [("状态", CLOSED), ("卖出日期", day), ("卖出价", price), ("收益率", f"{ret:.2f}")]:
            text = _set(text, k, v)
        text = _log_line(text, f"- {day} 卖出 {held} 股 @ {price}，清仓，相对成本 {ret:+.2f}%（未扣费用）")
        msg = f"已记清仓：{code} {held} 股 @ {price}，相对成本 {ret:+.2f}%（未扣费用）\n记得在笔记里写复盘：{f.name}"
    else:
        left = held - shares
        text = _set(text, "数量", left)
        text = _log_line(text, f"- {day} 减仓 {shares} 股 @ {price}，剩 {left} 股（这部分相对成本 {ret:+.2f}%）")
        msg = f"已记减仓：{code} {shares} 股 @ {price}，剩 {left} 股"
    f.write_text(text, encoding="utf-8")
    return msg


def set_stop(code: str, price: float) -> str:
    f = _holding_notes().get(code)
    if not f:
        return f"交易日志里没有 {code} 的持仓中笔记"
    f.write_text(_set(f.read_text(encoding="utf-8"), "止损价", price), encoding="utf-8")
    return f"已把 {code} 止损价设为 {price}，盯盘下一轮生效"
