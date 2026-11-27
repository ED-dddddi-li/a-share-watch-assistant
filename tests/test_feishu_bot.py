"""quant/feishu_bot.py 的指令解析（不联网：行情用假数据，笔记写到临时目录）。"""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent / "quant"))
import config  # noqa: E402
import feishu_bot  # noqa: E402
import positions  # noqa: E402


def fake_quote(code):
    return dict(name="埃斯顿" if code == "002747" else "雷赛智能", price=27.0, pct=3.0, open=26.0,
                high=27.5, low=25.8, vol_ratio=1.2, trade_date="2026-11-27")


@pytest.fixture(autouse=True)
def vault(tmp_path, monkeypatch):
    import risk
    monkeypatch.setattr(risk, "ACCOUNT", tmp_path / "account.json")
    monkeypatch.setattr(config, "OBSIDIAN_DIR", str(tmp_path))


def h(text):
    return feishu_bot.handle(text, quote=fake_quote)


def test_buy_stop_hold_sell():
    assert "已记买入" in h("买 002747 200 26.04")
    p = positions.load()["002747"]
    assert p["shares"] == 200 and p["entry_date"] == "2026-11-27"
    assert "止损价设为 24.5" in h("止损 埃斯顿 24.5")                     # 名称也能用
    assert "浮动 +192 元" in h("持仓") and "止损 24.5" in h("持仓")
    assert "清仓" in h("卖出，002747，200，27.5")                        # 中文逗号也行
    assert positions.load() == {}


def test_bad_input_shows_format():
    assert "格式" in h("买 002747 200")
    assert "100 的整数倍" in h("买 002747 150 26")
    assert "指令" in h("你好")
    assert "埃斯顿 27.00" in h("002747")
