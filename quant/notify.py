"""提醒：电脑弹窗 + 声音，飞书（优先私聊机器人 feishu_bot，没配就用群 Webhook FEISHU_WEBHOOK）。"""
from __future__ import annotations

import ctypes
import json
import os
import threading
import urllib.request
import winsound
from datetime import datetime

_DIRECT = urllib.request.build_opener(urllib.request.ProxyHandler({}))
_warned = False


def feishu(text: str) -> bool:
    global _warned
    url = os.environ.get("FEISHU_WEBHOOK", "").strip()
    if not url:
        if not _warned:
            print("（未设置 FEISHU_WEBHOOK，跳过飞书推送）")
            _warned = True
        return False
    body = json.dumps({"msg_type": "text", "content": {"text": text}}).encode()
    req = urllib.request.Request(url, data=body, headers={"Content-Type": "application/json"})
    try:
        resp = json.loads(_DIRECT.open(req, timeout=10).read())
        ok = resp.get("code", resp.get("StatusCode", 0)) == 0
        if not ok:
            print(f"飞书推送失败：{resp.get('msg') or resp}")
        return ok
    except Exception as e:
        print(f"飞书推送失败：{e}")
        return False


def popup(title: str, msg: str, block: bool = False) -> None:
    winsound.MessageBeep(winsound.MB_ICONEXCLAMATION)
    args = (0, msg, title, 0x40 | 0x40000)          # 信息图标 + 置顶
    if block:
        ctypes.windll.user32.MessageBoxW(*args)
    else:
        threading.Thread(target=ctypes.windll.user32.MessageBoxW, args=args, daemon=True).start()


def alert(title: str, msg: str, block: bool = False) -> None:
    print(f"[{datetime.now():%H:%M:%S}] {title}  {msg}", flush=True)
    try:
        import obsidian
        obsidian.log_alert(title, msg)
    except Exception as e:                       # 写笔记失败不影响提醒
        print(f"写入 Obsidian 失败：{e}")
    push(f"【盯盘】{title}\n{msg}\n（规则信号，仅供参考，不构成投资建议）")
    popup(title, msg, block)


def push(text: str) -> None:
    """只发飞书：配了飞书应用并绑定了人就私聊发，否则走群 Webhook。"""
    try:
        import feishu_bot
        sent = feishu_bot.send(text)
    except Exception as e:
        print(f"飞书应用发送失败：{e}")
        sent = False
    if not sent:
        feishu(text)
