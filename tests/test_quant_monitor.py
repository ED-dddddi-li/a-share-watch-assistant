"""quant/monitor.py 持仓出场判断的离线测试（不联网）。"""
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).parent.parent / "quant"))
import config  # noqa: E402
import pytest  # noqa: E402
import monitor  # noqa: E402

CFG = dict(name="测试", entry="left_low", exit="fixed", below=None, above=None)


def frame(closes):
    n = len(closes)
    return pd.DataFrame(dict(date=[f"2026-01-{i + 1:02d}" if i < 31 else f"2026-02-{i - 30:02d}" for i in range(n)],
                             open=closes, high=[c * 1.01 for c in closes], low=[c * 0.99 for c in closes],
                             close=closes, volume=[1000] * n))


@pytest.fixture(autouse=True)
def no_vault(monkeypatch):
    monkeypatch.setattr(config, "OBSIDIAN_DIR", None)          # 持仓走 config.POSITIONS，不读真实笔记


def test_custom_stop_overrides_rule_stop(monkeypatch):
    closes = [20.0] * 61 + [26.0, 24.5]          # 规则止损 = 19.8 * 0.97 ≈ 19.2，自定义 25.0
    df = frame(closes)
    entry_date = df["date"].iloc[61]
    monkeypatch.setattr(config, "POSITIONS", {"X": dict(entry_price=26.0, entry_date=entry_date)})
    hits, state = monitor.evaluate("X", CFG, df, None)
    assert "止损 19.21" in state and not any(k == "exit" for k, _ in hits)

    monkeypatch.setattr(config, "POSITIONS", {"X": dict(entry_price=26.0, entry_date=entry_date, stop=25.0)})
    hits, state = monitor.evaluate("X", CFG, df, None)
    assert "止损 25.00" in state
    assert any(k == "exit" and "止损" in m for k, m in hits)
