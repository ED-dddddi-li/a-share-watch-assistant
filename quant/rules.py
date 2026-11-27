"""进场 / 出场规则。回测、收盘信号、盘中盯盘共用这一份，保证三处口径一致。

df 列：date, open, high, low, close, volume，按日期升序，每行一根日K（盘中会在末尾追加一根“实时K”）。
所有判断只用第 i 根及以前的数据，不会看未来。
"""
from __future__ import annotations

import pandas as pd


def _ma20(df: pd.DataFrame, i: int) -> float | None:
    return float(df["close"].iloc[i - 19:i + 1].mean()) if i >= 19 else None


def support(df: pd.DataFrame, i: int, p: dict) -> float | None:
    """前 lookback 日（不含第 i 天）的最低价。"""
    return float(df["low"].iloc[i - p["lookback"]:i].min()) if i >= p["lookback"] else None


def entry_signal(df: pd.DataFrame, i: int, rule: str, p: dict, vol_ratio: float | None = None) -> bool:
    """第 i 根收盘（或盘中现价）是否触发进场信号。vol_ratio 给了就用量比判断放量（盘中用），否则用成交量 / 前 5 日均量。"""
    c = float(df["close"].iloc[i])
    if rule == "left_low":
        s = support(df, i, p)
        return s is not None and s <= c <= s * (1 + p["near"])
    if rule == "ma20_breakout":
        if i < 25:
            return False
        m_now, m_prev = _ma20(df, i), _ma20(df, i - 1)
        if vol_ratio is not None:
            loud = vol_ratio >= p["vol_mult"]
        else:
            loud = df["volume"].iloc[i] > p["vol_mult"] * df["volume"].iloc[i - 5:i].mean()
        return float(df["close"].iloc[i - 1]) <= m_prev and c > m_now and loud
    raise ValueError(f"未知进场规则 {rule}")


def initial_stop(df: pd.DataFrame, signal_i: int, rule: str, entry_price: float, p: dict) -> float:
    """止损价：左侧 = 信号日支撑下方 left_stop；右侧 = 买入价下方 right_stop。"""
    if rule == "left_low":
        return support(df, signal_i, p) * (1 - p["left_stop"])
    return entry_price * (1 - p["right_stop"])


def new_position(df: pd.DataFrame, signal_i: int, entry_i: int, entry_price: float, entry_rule: str, p: dict) -> dict:
    return dict(entry_i=entry_i, entry_price=entry_price,
                stop=initial_stop(df, signal_i, entry_rule, entry_price, p), above=False)


def exit_check(df: pd.DataFrame, j: int, pos: dict, rule: str, p: dict) -> str | None:
    """持仓第 j 根收盘是否该卖，返回原因或 None。会更新 pos['above']（是否已站上过 20 日线）。买入当天不能卖（T+1）。"""
    c = float(df["close"].iloc[j])
    m20 = _ma20(df, j)
    if rule == "ma20" and m20 and c > m20:
        pos["above"] = True
    if j == pos["entry_i"]:
        return None
    if c <= pos["stop"]:
        return "止损"
    if rule == "fixed":
        if c >= pos["entry_price"] * (1 + p["take_profit"]):
            return "止盈"
        if j - pos["entry_i"] >= p["max_hold"]:
            return "到期"
    elif rule == "ma20":
        if pos["above"] and m20 and c < m20:
            return "破20日线"
    else:
        raise ValueError(f"未知出场规则 {rule}")
    return None


def replay(df: pd.DataFrame, pos: dict, rule: str, p: dict, end: int | None = None) -> tuple[int | None, str | None]:
    """从买入那根走到 end（默认最后一根），返回 (卖出位置, 原因)；还持有则 (None, None)。"""
    end = len(df) - 1 if end is None else end
    for j in range(pos["entry_i"], end + 1):
        reason = exit_check(df, j, pos, rule, p)
        if reason:
            return j, reason
    return None, None
