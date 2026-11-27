"""自选股 = Obsidian「投资/自选股.md」里的表格。飞书「加自选 / 删自选 / 提醒」指令也改这张表。

笔记不存在时用 config.STOCKS 生成一份；没配 OBSIDIAN_DIR 时直接用 config.STOCKS。
"""
from __future__ import annotations

import re
from pathlib import Path

import config

ENTRIES, EXITS = ("left_low", "ma20_breakout"), ("fixed", "ma20")
HEADER = ["| 代码 | 名称 | 进场 | 出场 | 跌破提醒 | 涨到提醒 |", "|---|---|---|---|---|---|"]
TEMPLATE = """---
type: 自选股
tags: [投资]
---

# 自选股

盯盘按这张表运行，改完保存，下一轮（约 30 秒）生效。也可以在飞书里发「加自选 / 删自选 / 提醒 / 自选」修改和查看。

- 进场：left_low = 左侧低点，ma20_breakout = 放量站上20日线
- 出场：fixed = 止损 / 止盈 15% / 最多持有 20 天，ma20 = 止损 / 收盘跌破 20 日线
- 提醒线留空表示不用

{table}

相关：[[投资主页]]
"""


def note() -> Path | None:
    return Path(config.OBSIDIAN_DIR) / "自选股.md" if config.OBSIDIAN_DIR else None


def _price(s: str) -> float | None:
    try:
        return float(s)
    except ValueError:
        return None


def _rows(stocks: dict) -> list[str]:
    fmt = lambda v: "" if v is None else f"{v:.2f}"
    return [f"| {c} | {v['name']} | {v['entry']} | {v['exit']} | {fmt(v.get('below'))} | {fmt(v.get('above'))} |"
            for c, v in stocks.items()]


def _parse(text: str) -> dict:
    out = {}
    for line in text.splitlines():
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cells) < 6 or not re.fullmatch(r"\d{6}", cells[0]):
            continue
        code, name, entry, exit_, below, above = cells[:6]
        if entry not in ENTRIES or exit_ not in EXITS:
            print(f"注意：自选股表里 {code} 的进场/出场写法不认识（{entry}/{exit_}），按默认规则")
            entry, exit_ = config.DEFAULT_RULE["entry"], config.DEFAULT_RULE["exit"]
        out[code] = dict(name=name or code, entry=entry, exit=exit_, below=_price(below), above=_price(above))
    return out


def load() -> dict[str, dict]:
    f = note()
    if not f:
        return dict(config.STOCKS)
    if not f.exists():
        save(dict(config.STOCKS))
    return _parse(f.read_text(encoding="utf-8"))


def save(stocks: dict) -> None:
    """只替换表格那几行，表格外你自己写的内容保留。"""
    f = note()
    if not f.exists():
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(TEMPLATE.format(table="\n".join(HEADER + _rows(stocks))), encoding="utf-8")
        return
    lines = f.read_text(encoding="utf-8").splitlines()
    start = next((i for i, l in enumerate(lines) if l.strip().startswith("| 代码")), None)
    if start is None:                                         # 表头被删了：表格追加到末尾
        lines += ["", *HEADER, *_rows(stocks)]
    else:
        end = start
        while end < len(lines) and lines[end].strip().startswith("|"):
            end += 1
        lines[start:end] = HEADER + _rows(stocks)
    f.write_text("\n".join(lines) + "\n", encoding="utf-8")


def add(code: str, name: str) -> str:
    stocks = load()
    if code in stocks:
        return f"{code} {stocks[code]['name']} 已经在自选里了"
    stocks[code] = dict(name=name, below=None, above=None, **config.DEFAULT_RULE)
    save(stocks)
    return (f"已加自选：{code} {name}，规则用默认的 放量站上20日线 + 跌破20日线出场。\n"
            f"设提醒线：提醒 {code} 跌破 价格 / 提醒 {code} 涨到 价格；改规则在 Obsidian「自选股」笔记里改")


def remove(code: str) -> str:
    stocks = load()
    if code not in stocks:
        return f"{code} 不在自选里"
    name = stocks.pop(code)["name"]
    save(stocks)
    return f"已删自选：{code} {name}（如果还有持仓，盯盘仍会按持仓判断出场）"


def set_alert(code: str, kind: str, price: float | None) -> str:
    """kind = below / above；price=None 表示取消。"""
    stocks = load()
    if code not in stocks:
        return f"{code} 不在自选里，先发「加自选 {code}」"
    stocks[code][kind] = price
    save(stocks)
    word = "跌破" if kind == "below" else "涨到"
    return f"已{'取消' if price is None else '设置'} {code} {stocks[code]['name']} {word}提醒" + ("" if price is None else f" {price:.2f}")
