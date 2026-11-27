"""自选股笔记、飞书自选/提醒指令、交易时段和收盘日报（不联网）。"""
import sys
from datetime import datetime
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent / "quant"))
import config  # noqa: E402
import data  # noqa: E402
import feishu_bot  # noqa: E402
import monitor  # noqa: E402
import positions  # noqa: E402
import watchlist  # noqa: E402

TODAY = datetime.now(data.BEIJING).date().isoformat()


def fake_quote(code):
    return dict(name={"002747": "埃斯顿", "002979": "雷赛智能"}.get(code, "汇川技术"), price=27.0, pct=1.5,
                open=26.0, high=27.5, low=25.8, vol_ratio=1.2, trade_date=TODAY)


@pytest.fixture(autouse=True)
def vault(tmp_path, monkeypatch):
    import risk
    monkeypatch.setattr(risk, "ACCOUNT", tmp_path / "account.json")
    monkeypatch.setattr(config, "OBSIDIAN_DIR", str(tmp_path))
    monkeypatch.setattr(data, "quote", fake_quote)
    monkeypatch.setattr(config, "STOCKS", {
        "002979": dict(name="雷赛智能", entry="ma20_breakout", exit="ma20", below=40.40, above=46.70),
        "002747": dict(name="埃斯顿", entry="left_low", exit="fixed", below=23.80, above=27.40)})
    return tmp_path


def test_note_created_from_config_and_round_trips(vault):
    assert watchlist.load() == {c: dict(v) for c, v in config.STOCKS.items()}
    assert (vault / "自选股.md").exists()


def test_add_remove_alert_keep_user_text(vault):
    watchlist.load()
    f = vault / "自选股.md"
    f.write_text(f.read_text(encoding="utf-8") + "\n我的备注：不追高\n", encoding="utf-8")
    h = lambda t: feishu_bot.handle(t, quote=fake_quote)
    assert "已加自选" in h("加自选 300124")
    assert "已经在自选" in h("加自选 300124")
    s = watchlist.load()["300124"]
    assert s["entry"] == config.DEFAULT_RULE["entry"] and s["below"] is None
    assert "跌破提醒 24.00" in h("提醒 300124 跌破 24")
    assert "涨到提醒 30.00" in h("提醒 汇川技术 涨到 30")                   # 名称也能用
    assert watchlist.load()["300124"]["below"] == 24.0
    assert "取消" in h("提醒 300124 取消") and watchlist.load()["300124"]["above"] is None
    assert "跌破 40.40" in h("自选")
    assert "已删自选" in h("删自选 300124") and "300124" not in watchlist.load()
    assert "不在自选" in h("删自选 300124")
    assert "我的备注：不追高" in f.read_text(encoding="utf-8")              # 表格外的内容不动
    assert "格式" in h("提醒 002747 跌 24")


def test_bad_rule_falls_back_to_default(vault):
    watchlist.load()
    f = vault / "自选股.md"
    f.write_text(f.read_text(encoding="utf-8").replace("| left_low |", "| 左侧 |"), encoding="utf-8")
    assert watchlist.load()["002747"]["entry"] == config.DEFAULT_RULE["entry"]


def test_market_open():
    d = lambda s: datetime.fromisoformat(s)
    assert monitor.market_open(d("2026-11-27 09:15"))          # 周五
    assert monitor.market_open(d("2026-11-27 14:59"))
    assert not monitor.market_open(d("2026-11-27 12:00"))
    assert not monitor.market_open(d("2026-11-27 15:01"))
    assert not monitor.market_open(d("2026-11-28 10:00"))      # 周六


def test_daily_report(vault, monkeypatch):
    monkeypatch.setattr(feishu_bot.data, "quote", fake_quote)
    monkeypatch.setattr(feishu_bot.holdings_text, "__defaults__", (fake_quote,))
    monkeypatch.setattr(feishu_bot.watchlist_text, "__defaults__", (fake_quote,))
    positions.buy("002747", "埃斯顿", 200, 26.0, TODAY)
    text = monitor.daily_report(["10:01 002747 埃斯顿：跌到 23.70"])
    assert "收盘日报" in text and "浮动 +200 元" in text and "跌到 23.70" in text and "雷赛智能" in text
    monkeypatch.setattr(data, "quote", lambda c: dict(fake_quote(c), trade_date="2000-01-01"))
    assert monitor.daily_report([]) is None                    # 节假日：行情交易日不是今天
