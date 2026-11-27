"""quant/positions.py：持仓读自 Obsidian 交易日志，买/加仓/减仓/清仓/止损写回笔记。"""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent / "quant"))
import config  # noqa: E402
import positions  # noqa: E402


@pytest.fixture
def vault(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "OBSIDIAN_DIR", str(tmp_path))
    return tmp_path / "交易日志"


def test_buy_add_sell_cycle(vault):
    assert positions.load() == {}
    positions.buy("002747", "埃斯顿", 200, 26.0, "2026-11-27")
    pos = positions.load()["002747"]
    assert pos["entry_price"] == 26.0 and pos["shares"] == 200 and "stop" not in pos

    positions.buy("002747", "埃斯顿", 100, 23.0, "2026-11-30")            # 加仓 → 均价 25
    pos = positions.load()["002747"]
    assert pos["shares"] == 300 and abs(pos["entry_price"] - 25.0) < 1e-9
    assert pos["entry_date"] == "2026-11-27" and len(list(vault.glob("*.md"))) == 1

    positions.set_stop("002747", 23.5)
    assert positions.load()["002747"]["stop"] == 23.5

    positions.sell("002747", 100, 27.0, "2026-12-01")                    # 减仓
    assert positions.load()["002747"]["shares"] == 200

    msg = positions.sell("002747", 200, 27.5, "2026-12-02")              # 清仓
    assert "清仓" in msg and positions.load() == {}
    text = next(vault.glob("*.md")).read_text(encoding="utf-8")
    p = positions._props(text)
    assert p["状态"] == "已平仓" and p["卖出价"] == "27.5" and p["收益率"] == "10.00"
    body = text.split("## 卖出后复盘")[0]                                # 操作记录都在复盘一节前面
    assert "加仓 100 股" in body and "减仓 100 股" in body and "清仓" in body


def test_sell_without_position_does_nothing(vault):
    assert "没有" in positions.sell("002979", 100, 40.0, "2026-12-01")
    assert not vault.exists() or not list(vault.glob("*.md"))


def test_note_missing_numbers_is_skipped(vault):
    vault.mkdir()
    (vault / "x.md").write_text('---\n代码: "002979"\n状态: 持仓中\n买入价: \n数量: 100\n---\n', encoding="utf-8")
    assert positions.load() == {}
