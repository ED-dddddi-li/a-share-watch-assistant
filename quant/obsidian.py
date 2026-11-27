"""把量化报告和提醒记录写进 Obsidian 库（config.OBSIDIAN_DIR 为 None 时什么都不做）。"""
from __future__ import annotations

from datetime import date, datetime
from pathlib import Path

import config


def _root() -> Path | None:
    return Path(config.OBSIDIAN_DIR) if config.OBSIDIAN_DIR else None


def write(rel: str, body: str, props: dict) -> Path | None:
    """写一篇笔记（同名覆盖）。props 写成 YAML 属性，方便在 Obsidian 里筛选。"""
    root = _root()
    if not root:
        return None
    f = root / rel
    f.parent.mkdir(parents=True, exist_ok=True)
    head = "\n".join(f"{k}: {v}" for k, v in props.items())
    f.write_text(f"---\n{head}\n---\n\n{body}\n", encoding="utf-8")
    return f


def log_alert(title: str, msg: str) -> None:
    """盘中提醒追加到 盯盘提醒/日期.md，一天一篇。"""
    root = _root()
    if not root:
        return
    f = root / "量化报告" / "盯盘提醒" / f"{date.today()} 盯盘提醒.md"
    if not f.exists():
        write(str(f.relative_to(root)), f"# {date.today()} 盯盘提醒\n\n[[投资主页]]\n",
              dict(type="盯盘提醒", date=date.today(), tags="[投资, 盯盘]"))
    with f.open("a", encoding="utf-8") as fp:
        fp.write(f"- {datetime.now():%H:%M:%S} **{title}** {msg.replace(chr(10), '；')}\n")
