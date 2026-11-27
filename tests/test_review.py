"""review/review.py 的离线测试：用构造的券商导出文件验证解析、去重、周期配对和盈亏。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent / "review"))
import review  # noqa: E402

HEAD = "成交日期\t成交时间\t证券代码\t证券名称\t操作\t成交数量\t成交均价\t成交金额\t股票余额\t合同编号\t手续费\t印花税\t其他杂费\t发生金额\t资金余额\t市场名称\t真实操作\t"
ROWS = [  # 和券商导出一样：新的在上
    "20261124\t09:33:09\t002747\t埃斯顿\t证券买入\t100\t27.500\t2750.000\t100\t9\t5.000\t0.000\t0.000\t-2755.000\t0\t深A\t证券买入\t",
    "20261120\t10:02:26\t002747\t埃斯顿\t证券卖出\t200\t24.340\t4868.000\t0\t8\t5.000\t2.430\t0.000\t4860.570\t0\t深A\t证券卖出\t",
    "20261105\t13:52:52\t002747\t埃斯顿\t证券买入\t100\t29.800\t2980.000\t200\t7\t5.000\t0.000\t0.000\t-2985.000\t0\t深A\t证券买入\t",
    "20261030\t10:11:58\t002747\t埃斯顿\t证券买入\t100\t29.970\t2997.000\t100\t6\t5.000\t0.000\t0.000\t-3002.000\t0\t深A\t证券买入\t",
    "20261029\t14:20:59\t601398\t工商银行\t证券卖出\t100\t8.760\t876.000\t0\t5\t5.000\t0.440\t0.010\t870.550\t0\t沪A\t证券卖出\t",
    "20261028\t13:03:18\t601398\t工商银行\t证券买入\t100\t8.500\t850.000\t100\t4\t5.000\t0.000\t0.010\t-855.010\t0\t沪A\t证券买入\t",
]


def write(tmp_path, name, rows):
    (tmp_path / name).write_bytes(("\r\n".join([HEAD, *rows]) + "\r\n").encode("gbk"))


def test_parse_and_cycles(tmp_path):
    write(tmp_path, "a.xls", ROWS)
    fills = review.load(tmp_path)
    assert len(fills) == 6 and fills[0].day.isoformat() == "2026-10-28"     # 按时间升序
    cs = review.cycles(fills)
    closed = [c for c in cs if c.closed]
    pending = [c for c in cs if not c.closed]
    assert {c.code for c in closed} == {"601398", "002747"} and len(pending) == 1
    icbc = next(c for c in closed if c.code == "601398")
    assert round(icbc.pnl, 2) == 15.54 and icbc.days == 1                    # 870.55 - 855.01
    esd = next(c for c in closed if c.code == "002747")
    assert round(esd.pnl, 2) == round(4860.57 - 2985 - 3002, 2) and esd.days == 21
    assert esd.averaged_down and abs(esd.avg_price("buy") - 29.885) < 1e-9
    assert pending[0].code == "002747" and pending[0].start.isoformat() == "2026-11-24"


def test_overlapping_exports_are_deduplicated(tmp_path):
    write(tmp_path, "a.xls", ROWS)
    write(tmp_path, "b.xls", ROWS[:3])                                        # 时间段重叠的第二次导出
    assert len(review.load(tmp_path)) == 6


def test_report_stats(tmp_path):
    write(tmp_path, "a.xls", ROWS)
    fills = review.load(tmp_path)
    text, s = review.report(fills, review.cycles(fills))
    assert s["n"] == 2 and s["win"] == 50
    assert round(s["fees"], 2) == round(30 + 2.43 + 0.44 + 0.02, 2)
    assert "待核对" in text and "摊平" in text
