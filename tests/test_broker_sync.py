"""quant/broker_sync.py：解析委托软件导出、去重、写交易日志（不碰界面）。"""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent.parent / "quant"))
import broker_sync  # noqa: E402
import config  # noqa: E402
import positions  # noqa: E402

EXPORT = "\r\n".join([                                        # 和委托软件 Ctrl+S 导出的格式一样（GBK、Tab）
    "委托时间\t证券代码\t证券名称\t操作\t备注\t委托数量\t成交数量\t撤消数量\t成交金额\t委托价格\t成交均价\t合同编号\t",
    "\t\t\t\t\t0\t0\t0\t0.000\t0.000\t0.000\t\t",
    "13:44:08\t002979\t雷赛智能\t证券买入\t已成\t100\t100\t0\t4653.000\t46.530\t46.530\t100003\t",
    "13:43:58\t002747\t埃斯顿\t证券买入\t已成\t100\t100\t0\t2737.000\t27.390\t27.370\t100002\t",
    "11:25:35\t002747\t埃斯顿\t证券买入\t已成\t200\t200\t0\t5208.000\t26.040\t26.040\t100001\t",
    "11:23:36\t002979\t雷赛智能\t证券买入\t已撤\t300\t0\t300\t0.000\t44.000\t0.000\t100000\t",
]) + "\r\n"
DAY = "2026-11-27"


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "OBSIDIAN_DIR", str(tmp_path / "vault"))
    monkeypatch.setattr(broker_sync, "LEDGER", tmp_path / "ledger.json")
    monkeypatch.setattr(broker_sync.risk, "ACCOUNT", tmp_path / "account.json")
    f = tmp_path / "today.xls"
    f.write_bytes(EXPORT.encode("gbk"))
    return f


def test_parse_skips_empty_and_cancelled(env):
    fills = broker_sync.parse(env)
    assert [(o["code"], o["shares"], o["price"]) for o in fills] == \
        [("002747", 200, 26.04), ("002747", 100, 27.37), ("002979", 100, 46.53)]       # 按时间排序
    assert all(o["side"] == "buy" for o in fills)


def test_apply_skips_manual_note_and_is_idempotent(env):
    positions.buy("002747", "埃斯顿", 200, 26.04, DAY)              # 之前在飞书手动记过第一笔
    msgs = broker_sync.apply(broker_sync.parse(env), DAY)
    main = [m for m in msgs if not m.startswith("    ")]                  # 缩进的是风险提示
    assert "日志里已有，跳过" in main[0] and "加仓" in main[1] and "已记买入" in main[2]
    assert any("还没设止损" in m for m in msgs)
    pos = positions.load()
    assert pos["002747"]["shares"] == 300 and abs(pos["002747"]["entry_price"] - (26.04 * 200 + 27.37 * 100) / 300) < 1e-3
    assert pos["002979"]["shares"] == 100
    assert broker_sync.apply(broker_sync.parse(env), DAY) == []      # 再跑一次：什么都不做
    assert positions.load()["002747"]["shares"] == 300


def test_has_record_even_without_ledger(env, monkeypatch):
    broker_sync.apply(broker_sync.parse(env), DAY)
    monkeypatch.setattr(broker_sync, "LEDGER", env.parent / "lost.json")   # 台账丢了也不会重复记
    msgs = broker_sync.apply(broker_sync.parse(env), DAY)
    assert all("跳过" in m for m in msgs) and positions.load()["002747"]["shares"] == 300


def test_sell_closes_position(env):
    positions.buy("002747", "埃斯顿", 200, 26.0, DAY)
    sell = env.parent / "sell.xls"
    sell.write_bytes((EXPORT.splitlines()[0] + "\r\n" +
                      "14:01:00\t002747\t埃斯顿\t证券卖出\t已成\t200\t200\t0\t5600.000\t28.000\t28.000\t900001\t\r\n").encode("gbk"))
    msgs = broker_sync.apply(broker_sync.parse(sell), DAY)
    assert "清仓" in msgs[0] and positions.load() == {}
