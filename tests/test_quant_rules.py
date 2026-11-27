"""quant/rules.py 的离线测试：用构造的 K 线验证进场、出场、T+1 和不看未来。"""
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).parent.parent / "quant"))
import rules  # noqa: E402

P = dict(lookback=60, near=0.03, left_stop=0.03, vol_mult=1.5, right_stop=0.08, take_profit=0.15, max_hold=20)


def frame(closes, volumes=None, lows=None):
    n = len(closes)
    return pd.DataFrame(dict(date=[f"2026-01-{i:03d}" for i in range(n)], open=closes,
                             high=[c * 1.01 for c in closes], low=lows or [c * 0.99 for c in closes],
                             close=closes, volume=volumes or [1000] * n))


def test_left_low_triggers_near_support_only():
    closes = [20.0] * 60 + [10.3]                 # 前 60 日最低 19.8，现价远低于 → 已跌破，不触发
    assert not rules.entry_signal(frame(closes), 60, "left_low", P)
    closes = [20.0] * 60 + [20.2]                 # 在 19.8 上方 3% 以内 → 触发
    assert rules.entry_signal(frame(closes), 60, "left_low", P)
    closes = [20.0] * 60 + [21.0]                 # 超过 3% → 不触发
    assert not rules.entry_signal(frame(closes), 60, "left_low", P)


def test_breakout_needs_cross_and_volume():
    closes = [10.0] * 25 + [9.0] + [10.5]         # 昨收在 20 日线下，今收站上
    assert rules.entry_signal(frame(closes, [1000] * 26 + [2000]), 26, "ma20_breakout", P)
    assert not rules.entry_signal(frame(closes, [1000] * 27), 26, "ma20_breakout", P)   # 没放量
    assert rules.entry_signal(frame(closes, [1000] * 27), 26, "ma20_breakout", P, vol_ratio=1.6)  # 盘中用量比


def test_signal_does_not_look_ahead():
    closes = [10.0] * 25 + [9.0] + [10.5]
    vols = [1000] * 26 + [2000]
    base = rules.entry_signal(frame(closes, vols), 26, "ma20_breakout", P)
    later = rules.entry_signal(frame(closes + [1.0, 100.0], vols + [9999, 1]), 26, "ma20_breakout", P)
    assert base == later


def test_t_plus_1_and_stop():
    df = frame([10.0, 5.0, 5.0])                  # 买入当天就暴跌也不能卖，第二天才止损
    pos = dict(entry_i=1, entry_price=10.0, stop=9.2, above=False)
    assert rules.exit_check(df, 1, pos, "fixed", P) is None
    assert rules.exit_check(df, 2, pos, "fixed", P) == "止损"


def test_fixed_take_profit_and_expiry():
    pos = dict(entry_i=0, entry_price=10.0, stop=9.2, above=False)
    assert rules.replay(frame([10.0, 10.5, 11.6]), pos, "fixed", P) == (2, "止盈")
    pos = dict(entry_i=0, entry_price=10.0, stop=9.2, above=False)
    assert rules.replay(frame([10.0] * 25), pos, "fixed", P) == (20, "到期")


def test_ma20_exit_waits_until_price_was_above():
    closes = [12.0] * 20 + [10.0, 10.0]           # 买在 20 日线下方，没站上过 → 不因“破 20 日线”卖出
    pos = dict(entry_i=20, entry_price=10.0, stop=9.0, above=False)
    assert rules.replay(frame(closes), pos, "ma20", P) == (None, None)
    closes = [10.0] * 20 + [12.0, 9.5]            # 先站上，再跌破 → 卖出
    pos = dict(entry_i=20, entry_price=12.0, stop=9.0, above=False)
    assert rules.replay(frame(closes), pos, "ma20", P) == (21, "破20日线")
