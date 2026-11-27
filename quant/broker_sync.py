"""收盘后从委托交易软件导出当日成交，自动记进 Obsidian 交易日志，并在飞书通知你。

  .venv/Scripts/python.exe -X utf8 quant/broker_sync.py           # 定时任务里用：你在用电脑时会等你空闲再动
  .venv/Scripts/python.exe -X utf8 quant/broker_sync.py --now     # 马上做（你手动运行时用）
  .venv/Scripts/python.exe -X utf8 quant/broker_sync.py --file X  # 不碰委托软件，只导入已有的导出文件

安全边界：只在左侧菜单点「查询 → 当日成交」，在表格里按 Ctrl+S 存文件；绝不碰买入/卖出/撤单。
委托软件没开、被锁定或弹出任何认不出的对话框，就停手并飞书告诉你，不输入任何密码。
已经记过的成交（合同编号记在 quant/data/synced_orders.json，或日志里已有同样的买卖记录）不会重复记。
"""
from __future__ import annotations

import ctypes
import json
import sys
import time
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import data
import notify
import positions
import risk

EXPORT_DIR = Path(__file__).parent.parent / "trades" / "today"
LEDGER = Path(__file__).parent / "data" / "synced_orders.json"
TITLE = "网上股票交易系统5.0"
MENU = ["查询[F4]", "当日成交"]


class Stop(Exception):
    """遇到不该继续自动操作的情况。"""


# ---------------- 解析和记账（不碰界面，可测试） ----------------

def parse(path: Path) -> list[dict]:
    """当日成交 / 当日委托导出（GBK、Tab 分隔）→ 有成交的单子，按合同编号合并。"""
    lines = [l.split("\t") for l in path.read_bytes().decode("gbk").splitlines() if l.strip()]
    head = [h.strip() for h in lines[0]]
    col = lambda *names: next((head.index(n) for n in names if n in head), None)
    i_time, i_code, i_name, i_op = col("成交时间", "委托时间"), col("证券代码"), col("证券名称"), col("操作")
    i_qty, i_px, i_id = col("成交数量"), col("成交均价", "成交价格"), col("合同编号")
    if None in (i_code, i_op, i_qty, i_px):
        raise ValueError(f"导出文件缺少必要的列，表头是：{head}")
    orders: dict[str, dict] = {}
    for r in lines[1:]:
        r = [x.strip() for x in r] + [""] * len(head)
        code, op = r[i_code], r[i_op]
        qty = int(float(r[i_qty] or 0))
        if not code or qty <= 0 or not any(w in op for w in ("买", "卖")):
            continue
        key = r[i_id] if i_id is not None and r[i_id] else f"{code}-{r[i_time]}-{op}"
        o = orders.setdefault(key, dict(order_id=key, code=code, name=r[i_name], time=r[i_time] if i_time is not None else "",
                                        side="buy" if "买" in op else "sell", shares=0, amount=0.0))
        o["shares"] += qty
        o["amount"] += qty * float(r[i_px])
    out = []
    for o in orders.values():
        o["price"] = round(o.pop("amount") / o["shares"], 3)
        out.append(o)
    return sorted(out, key=lambda o: o["time"])


def _ledger() -> dict:
    return json.loads(LEDGER.read_text(encoding="utf-8")) if LEDGER.exists() else {}


def apply(fills: list[dict], day: str) -> list[str]:
    """把新成交记进交易日志。返回每笔的说明。"""
    ledger = _ledger()
    done = set(ledger.get(day, []))
    msgs = []
    for f in fills:
        what = f"{f['time']} {'买入' if f['side'] == 'buy' else '卖出'} {f['code']} {f['name']} {f['shares']} 股 @ {f['price']}"
        if f["order_id"] in done:
            continue
        if positions.has_record(f["code"], day, f["side"], f["shares"], f["price"]):
            msgs.append(f"{what}：日志里已有，跳过")
        elif f["side"] == "buy":
            before = positions.load().get(f["code"])
            msgs.append(f"{what}：" + positions.buy(f["code"], f["name"], f["shares"], f["price"], day).splitlines()[0])
            msgs += ["    " + m for m in risk.check_buy(f["code"], f["price"], f["shares"], before)]
        else:
            msgs.append(f"{what}：" + positions.sell(f["code"], f["shares"], f["price"], day).splitlines()[0])
        done.add(f["order_id"])
    ledger[day] = sorted(done)
    LEDGER.parent.mkdir(exist_ok=True)
    LEDGER.write_text(json.dumps(ledger, ensure_ascii=False, indent=1), encoding="utf-8")
    return msgs


# ---------------- 委托软件界面（只进查询页） ----------------

class _LASTINPUT(ctypes.Structure):
    _fields_ = [("cbSize", ctypes.c_uint), ("dwTime", ctypes.c_uint)]


def idle_seconds() -> float:
    li = _LASTINPUT(ctypes.sizeof(_LASTINPUT), 0)
    ctypes.windll.user32.GetLastInputInfo(ctypes.byref(li))
    return (ctypes.windll.kernel32.GetTickCount() - li.dwTime) / 1000


def _dialogs(app) -> list:
    return [w for w in app.windows() if w.is_visible() and w.class_name() == "#32770"]


def export_today(out: Path) -> Path:
    from pywinauto import Application
    import warnings
    warnings.filterwarnings("ignore")
    try:
        app = Application(backend="win32").connect(path="xiadan.exe", timeout=3)
    except Exception:
        raise Stop("委托交易软件没开，没法自动导出")
    if _dialogs(app):
        raise Stop(f"委托软件有对话框开着（{[d.window_text() for d in _dialogs(app)]}），可能是锁定或提示，没动它")
    main = app.window(title=TITLE)
    if not main.exists():
        raise Stop("没找到委托主窗口（可能没登录或被锁定）")
    prev = ctypes.windll.user32.GetForegroundWindow()
    was_min = main.is_minimized()
    try:
        main.restore()
        main.set_focus()
        time.sleep(0.5)
        tree = main.child_window(control_id=129, class_name="SysTreeView32").wrapper_object()
        tree.get_item(MENU).select()
        time.sleep(3)                                            # 等查询结果
        grids = [g for g in main.descendants(class_name="CVirtualGridCtrl") if g.is_visible()]
        if len(grids) != 1:
            raise Stop(f"当日成交页面上找到 {len(grids)} 个表格，没敢继续")
        grids[0].set_focus()
        grids[0].type_keys("^s")
        for _ in range(20):
            time.sleep(0.25)
            dlg = [d for d in _dialogs(app) if d.window_text() == "另存为"]
            if dlg:
                break
        else:
            raise Stop(f"按 Ctrl+S 后没出现另存为窗口（对话框：{[d.window_text() for d in _dialogs(app)]}）")
        d = app.window(handle=dlg[0].handle)
        d.child_window(control_id=1001, class_name="Edit").set_edit_text(str(out))
        d.child_window(control_id=1, class_name="Button").click()
        for _ in range(20):
            time.sleep(0.25)
            if out.exists():
                break
        else:
            raise Stop("另存为点了保存，但没看到导出文件")
        _read_total_assets(app, main, tree)
        return out
    finally:
        if was_min:
            main.minimize()
        if prev:
            ctypes.windll.user32.SetForegroundWindow(prev)   # 把你原来在用的窗口还给你


def _read_total_assets(app, main, tree) -> None:
    """「查询 → 资金股票」页按 F5 刷新后读总资产，给仓位占比用。读不到不影响成交同步。"""
    try:
        tree.get_item(["查询[F4]", "资金股票"]).select()
        time.sleep(2)
        main.type_keys("{F5}")
        time.sleep(3)
        if _dialogs(app):
            print("读总资产时出现对话框，跳过")
            return
        vals = [c.window_text() for c in main.descendants(class_name="Static") if c.is_visible() and c.control_id() == 1015]
        if vals and float(vals[0]) > 0:
            print(risk.set_capital(float(vals[0]), "收盘同步时从委托软件读取"))
    except Exception as e:
        print(f"读总资产失败（不影响成交同步）：{e}")


def run(wait: bool) -> int:
    day = datetime.now(data.BEIJING).date().isoformat()
    deadline = time.time() + 40 * 60                  # 定时任务限 1 小时，留时间给复盘和收盘信号
    if wait:                                                    # 你在用电脑时不抢窗口：等你空闲 1 分钟
        while idle_seconds() < 60:
            if time.time() > deadline:
                notify.push(f"【成交同步 {day}】等了 40 分钟你一直在用电脑，没自动导出。空了运行 quant/broker_sync.py --now")
                return 1
            time.sleep(30)
    EXPORT_DIR.mkdir(parents=True, exist_ok=True)
    out = EXPORT_DIR / f"当日成交_{day}_{datetime.now():%H%M%S}.xls"
    try:
        export_today(out)
    except Stop as e:
        notify.push(f"【成交同步 {day}】没完成：{e}。今天的买卖可以在飞书用「买/卖」指令补记。")
        print(e)
        return 1
    return report(day, parse(out))


def report(day: str, fills: list[dict]) -> int:
    msgs = apply(fills, day)
    if not fills:
        text = f"【成交同步 {day}】今天没有成交"
    elif not msgs:
        text = f"【成交同步 {day}】今天的 {len(fills)} 笔成交之前都同步过了"
    else:
        text = f"【成交同步 {day}】\n" + "\n".join(msgs) + "\n记录在 Obsidian 交易日志，买入理由和止损记得补（飞书回「止损 代码 价格」）"
    print(text)
    notify.push(text)
    return 0


if __name__ == "__main__":
    if "--file" in sys.argv:
        f = Path(sys.argv[sys.argv.index("--file") + 1])
        sys.exit(report(datetime.now(data.BEIJING).date().isoformat(), parse(f)))
    sys.exit(run(wait="--now" not in sys.argv))
