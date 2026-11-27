"""飞书自建应用机器人：私聊推送盯盘提醒，接收买卖指令写回 Obsidian 交易日志。

用长连接收消息，不需要公网服务器。App ID / Secret 放在环境变量 FEISHU_APP_ID / FEISHU_APP_SECRET，不写进代码。
第一个给机器人发消息的人会被绑定为接收人（存在 quant/data/feishu_user.json），之后只响应这个人。

指令（在飞书里私聊机器人）：
  买 002747 200 26.04     记一笔买入（已有持仓则算加仓）
  卖 002747 200 27.10     记卖出（股数 ≥ 持仓即清仓）
  止损 002747 24.5        设置止损价
  持仓                    看持仓和浮动盈亏
  自选 / 加自选 300024 / 删自选 300024
  提醒 002747 跌破 24    设提醒线（涨到 28 / 取消）
  002747 / 查 002747      看行情
"""
from __future__ import annotations

import json
import os
import re
import threading
from pathlib import Path

import config
import data
import positions
import risk
import watchlist

USER_FILE = Path(__file__).parent / "data" / "feishu_user.json"
HELP = "\n".join([
    "指令：", "买 002747 200 26.04", "卖 002747 200 27.10", "止损 002747 24.5", "持仓",
    "自选", "加自选 300024", "删自选 300024", "提醒 002747 跌破 24（或 涨到 28 / 取消）", "002747（查行情）",
    "风险（仓位占比和止损）", "资金 100000（设总资产）", "算 002747 24.5（按止损算最多买多少）",
    "买卖记录写进 Obsidian 交易日志，自选和提醒线写进「自选股」笔记，盯盘下一轮生效。只记录，不下单。"])
_client = None
_seen_lock, _work_lock = threading.Lock(), threading.Lock()   # 两把锁：去重不能被慢的指令卡住
_seen: set[str] = set()


def _num(s: str) -> float | None:
    try:
        return float(s)
    except ValueError:
        return None


def _code(token: str) -> str | None:
    """6 位代码，或自选股/持仓里的名称。"""
    if re.fullmatch(r"\d{6}", token):
        return token
    names = {c: v["name"] for c, v in watchlist.load().items()}
    names.update({c: p.get("name", "") for c, p in positions.load().items()})
    return next((c for c, n in names.items() if n and n == token), None)


def holdings_text(quote=data.quote) -> str:
    lines = []
    for code, p in positions.load().items():
        q = quote(code)
        pnl = (q["price"] - p["entry_price"]) * p["shares"]
        stop = f"，止损 {p['stop']}" if p.get("stop") else "，止损未设（按规则算）"
        lines.append(f"{code} {q['name']} {p['shares']} 股，成本 {p['entry_price']:.3f}，现价 {q['price']:.2f}"
                     f"（今日 {q['pct']:+.2f}%），浮动 {pnl:+.0f} 元{stop}")
    return "\n".join(lines)


def watchlist_text(quote=data.quote) -> str:
    lines = []
    for code, v in watchlist.load().items():
        q = quote(code)
        line = [f"跌破 {v['below']:.2f}" if v.get("below") else "", f"涨到 {v['above']:.2f}" if v.get("above") else ""]
        alert = "，".join(x for x in line if x) or "未设提醒线"
        lines.append(f"{code} {q['name']} {q['price']:.2f}（{q['pct']:+.2f}%），{alert}")
    return "\n".join(lines)


def handle(text: str, quote=data.quote) -> str:
    """把一条私聊文本变成回复。纯逻辑，方便测试。"""
    parts = text.replace("，", " ").replace(",", " ").split()
    if not parts:
        return HELP
    cmd = parts[0]
    if cmd in ("买", "买入", "卖", "卖出"):
        if len(parts) != 4 or not _code(parts[1]) or not _num(parts[2]) or not _num(parts[3]):
            return f"格式：{cmd[0]} 代码 股数 成交价，例如「{cmd[0]} 002747 200 26.04」"
        code, shares, price = _code(parts[1]), int(float(parts[2])), float(parts[3])
        if shares <= 0 or shares % 100 and cmd[0] == "买":
            return "买入股数要是 100 的整数倍"
        q = quote(code)
        if cmd[0] == "买":
            before = positions.load().get(code)
            msg = positions.buy(code, q["name"], shares, price, q["trade_date"])
            return "\n".join([msg, *risk.check_buy(code, price, shares, before)])
        return positions.sell(code, shares, price, q["trade_date"])
    if cmd == "风险":
        return risk.overview(quote)
    if cmd == "资金":
        if len(parts) != 2 or not _num(parts[1]) or _num(parts[1]) <= 0:
            return "格式：资金 总资产金额，例如「资金 100000」"
        return risk.set_capital(float(parts[1]), "飞书手动设置")
    if cmd == "算":
        if len(parts) not in (3, 4) or not _code(parts[1]) or not all(_num(x) for x in parts[2:]):
            return "格式：算 代码 止损价 [买入价]，例如「算 002747 24.5」（不填买入价按现价）"
        code = _code(parts[1])
        price = float(parts[3]) if len(parts) == 4 else quote(code)["price"]
        return risk.size(code, price, float(parts[2]))
    if cmd == "止损":
        if len(parts) != 3 or not _code(parts[1]) or not _num(parts[2]):
            return "格式：止损 代码 价格，例如「止损 002747 24.5」"
        return positions.set_stop(_code(parts[1]), float(parts[2]))
    if cmd == "持仓":
        return holdings_text(quote) or "Obsidian 交易日志里没有持仓中的记录"
    if cmd == "自选":
        return watchlist_text(quote) or "自选是空的，发「加自选 代码」添加"
    if cmd in ("加自选", "删自选"):
        if len(parts) != 2 or not _code(parts[1]):
            return f"格式：{cmd} 代码，例如「{cmd} 300024」"
        code = _code(parts[1])
        return watchlist.add(code, quote(code)["name"]) if cmd == "加自选" else watchlist.remove(code)
    if cmd == "提醒":
        kinds = {"跌破": "below", "跌到": "below", "低于": "below", "涨到": "above", "突破": "above", "高于": "above"}
        if len(parts) == 3 and _code(parts[1]) and parts[2] == "取消":
            code = _code(parts[1])
            watchlist.set_alert(code, "below", None)
            return watchlist.set_alert(code, "above", None).replace("涨到提醒", "跌破和涨到提醒")
        if len(parts) != 4 or not _code(parts[1]) or parts[2] not in kinds or not _num(parts[3]):
            return "格式：提醒 代码 跌破/涨到 价格，例如「提醒 002747 跌破 24」；取消用「提醒 002747 取消」"
        return watchlist.set_alert(_code(parts[1]), kinds[parts[2]], float(parts[3]))
    code = _code(parts[-1]) if cmd in ("查", "行情") or len(parts) == 1 else None
    if code:
        q = quote(code)
        return (f"{code} {q['name']} {q['price']:.2f}（{q['pct']:+.2f}%）\n"
                f"今开 {q['open']:.2f} 最高 {q['high']:.2f} 最低 {q['low']:.2f} 量比 {q['vol_ratio']:.2f}")
    return HELP


# ---------------- 飞书接口 ----------------


def _env(name: str) -> str:
    """先读进程环境变量；没有再读注册表里的用户环境变量（刚设置、还没重开终端时也能用）。"""
    v = os.environ.get(name, "")
    if not v:
        try:
            import winreg
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment") as k:
                v = winreg.QueryValueEx(k, name)[0]
        except OSError:
            v = ""
    return v.strip()

def enabled() -> bool:
    return bool(_env("FEISHU_APP_ID") and _env("FEISHU_APP_SECRET"))


def _user() -> str | None:
    return json.loads(USER_FILE.read_text(encoding="utf-8")).get("open_id") if USER_FILE.exists() else None


def _api():
    global _client
    if _client is None:
        import lark_oapi as lark
        _client = lark.Client.builder().app_id(_env("FEISHU_APP_ID")) \
            .app_secret(_env("FEISHU_APP_SECRET")).log_level(lark.LogLevel.WARNING).build()
    return _client


def send(text: str, open_id: str | None = None) -> bool:
    """私聊发给绑定的用户。没配应用或还没绑定返回 False（调用方可退回群 Webhook）。"""
    open_id = open_id or _user()
    if not enabled() or not open_id:
        return False
    from lark_oapi.api.im.v1 import CreateMessageRequest, CreateMessageRequestBody
    req = CreateMessageRequest.builder().receive_id_type("open_id").request_body(
        CreateMessageRequestBody.builder().receive_id(open_id).msg_type("text")
        .content(json.dumps({"text": text}, ensure_ascii=False)).build()).build()
    resp = _api().im.v1.message.create(req)
    if not resp.success():
        print(f"飞书应用发送失败：{resp.code} {resp.msg}")
    return resp.success()


def _on_message(event) -> None:
    msg, sender = event.event.message, event.event.sender.sender_id.open_id
    if msg.chat_type != "p2p":
        return
    bound = _user()
    if bound is None:                                             # 第一个私聊的人绑定为接收人
        USER_FILE.parent.mkdir(exist_ok=True)
        USER_FILE.write_text(json.dumps({"open_id": sender}), encoding="utf-8")
        send("已绑定：之后盯盘提醒会私聊发给你。\n" + HELP, sender)
        return
    if sender != bound:
        return
    with _seen_lock:                                              # 飞书没及时收到确认会重发同一条，买卖不能记两次
        if msg.message_id in _seen:
            return
        _seen.add(msg.message_id)
    text = json.loads(msg.content).get("text", "") if msg.message_type == "text" else ""
    # 拉行情可能要几秒，放到后台线程，让长连接马上确认收到
    threading.Thread(target=_reply, args=(text.strip(), sender), daemon=True).start()


def _reply(text: str, sender: str) -> None:
    with _work_lock:                                              # 指令按顺序处理，避免两条同时改同一篇笔记
        try:
            reply = handle(text)
        except Exception as e:                                    # 行情接口偶尔断连
            reply = f"处理失败（多半是行情接口暂时连不上，稍后再发一次）：{e}"
    print(f"[飞书] {text!r} → {reply.splitlines()[0]}", flush=True)
    send(reply, sender)


def start() -> threading.Thread | None:
    """后台线程跑长连接；没配应用时不启动。"""
    if not enabled():
        print("（未设置 FEISHU_APP_ID / FEISHU_APP_SECRET，飞书指令不可用，提醒仍走群 Webhook）")
        return None
    import lark_oapi as lark
    handler = lark.EventDispatcherHandler.builder("", "").register_p2_im_message_receive_v1(_on_message).build()
    ws = lark.ws.Client(_env("FEISHU_APP_ID"), _env("FEISHU_APP_SECRET"),
                        event_handler=handler, log_level=lark.LogLevel.WARNING)
    t = threading.Thread(target=ws.start, daemon=True, name="feishu-ws")
    t.start()
    print("飞书机器人已连接：私聊它发「帮助」看指令" + ("" if _user() else "（第一次私聊会绑定你为接收人）"))
    return t


if __name__ == "__main__":                                        # 单独运行：只收指令，不盯盘
    import time
    if start():
        while True:
            time.sleep(3600)
