"""quant/risk.py：仓位占比、摊平、止损风险、按止损算股数（不联网）。"""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent / "quant"))
import config  # noqa: E402
import feishu_bot  # noqa: E402
import positions  # noqa: E402
import risk  # noqa: E402

DAY = "2026-11-27"


def q(code):
    return dict(name="埃斯顿" if code == "002747" else "雷赛智能", price=27.0 if code == "002747" else 46.0,
                pct=1.0, open=0, high=0, low=0, vol_ratio=1, trade_date=DAY)


@pytest.fixture(autouse=True)
def env(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "OBSIDIAN_DIR", str(tmp_path / "vault"))
    monkeypatch.setattr(risk, "ACCOUNT", tmp_path / "account.json")
    monkeypatch.setattr(config, "RISK", dict(max_position=0.30, max_total=0.80, max_trade_loss=0.02))


def test_check_buy_without_capital_asks_for_it():
    positions.buy("002747", "埃斯顿", 200, 26.0, DAY)
    msgs = risk.check_buy("002747", 26.0, 200, None)
    assert any("还没设止损" in m for m in msgs) and any("资金" in m for m in msgs)


def test_check_buy_flags_position_total_loss_and_averaging_down():
    risk.set_capital(15000, "测试")
    positions.buy("002979", "雷赛智能", 100, 46.0, DAY)
    positions.buy("002747", "埃斯顿", 200, 26.0, DAY)
    positions.set_stop("002747", 22.0)
    before = positions.load()["002747"]
    positions.buy("002747", "埃斯顿", 100, 24.0, DAY)                 # 在成本下方加仓
    text = "\n".join(risk.check_buy("002747", 24.0, 100, before))
    assert "摊平" in text
    assert "超过单只上限 30%" in text                                   # 300 股 × 24 = 7200 = 48%
    assert "超过总仓位上限" not in text                                  # 7200 + 雷赛按成本 4600 = 11800 = 79%，没超 80%
    risk.set_capital(14000, "测试")
    assert "超过总仓位上限" in "\n".join(risk.check_buy("002747", 24.0, 100, before))   # 11800 / 14000 = 84%
    assert "超过单笔最大亏损" in text                                   # (25.33-22) × 300 ≈ 1000 = 6.7%


def test_overview_and_size():
    risk.set_capital(15000, "测试")
    positions.buy("002747", "埃斯顿", 300, 26.48, DAY)
    positions.buy("002979", "雷赛智能", 100, 46.53, DAY)
    positions.set_stop("002747", 27.5)                                  # 现价 27 已跌破
    text = risk.overview(q)
    assert "已跌破止损 27.5" in text and "没设止损：002979" in text and "占总资产" in text
    s = risk.size("002747", 27.0, 26.0)                                 # 亏损限制 300 股，仓位限制 166 股 → 1 手
    assert "最多 100 股" in s and "单只仓位上限" in s
    assert "不到 1 手" in risk.size("002979", 46.0, 45.9) or "最多" in risk.size("002979", 46.0, 45.9)
    assert "要低于" in risk.size("002747", 27.0, 28.0)


def test_feishu_commands():
    h = lambda t: feishu_bot.handle(t, quote=q)
    assert "总资产记为 15000.00" in h("资金 15000")
    reply = h("买 002747 200 26.04")
    assert "已记买入" in reply and "还没设止损" in reply and "占总资产" in reply
    assert "没设止损" in h("风险")
    assert "最多" in h("算 002747 25")
    assert "格式" in h("资金 abc")
