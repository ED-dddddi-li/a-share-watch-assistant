"""数据：baostock 日K（前复权，本地 CSV 缓存、增量更新）+ 东方财富实时行情。"""
from __future__ import annotations

import json
import time
import urllib.request
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import baostock as bs
import pandas as pd

CACHE_DIR = Path(__file__).parent / "data"
BEIJING = timezone(timedelta(hours=8))                                 # 电脑时区可能不是北京时间
_DIRECT = urllib.request.build_opener(urllib.request.ProxyHandler({}))  # 国内行情接口不走代理


def _bs_code(code: str) -> str:
    return ("sh." if code.startswith(("6", "9")) else "sz.") + code


def _query(code: str, start: str) -> pd.DataFrame:
    rs = bs.query_history_k_data_plus(_bs_code(code), "date,open,high,low,close,volume,tradestatus",
                                      start_date=start, end_date=date.today().isoformat(),
                                      frequency="d", adjustflag="2")   # 2 = 前复权
    if rs.error_code != "0":
        raise RuntimeError(f"baostock {code}: {rs.error_msg}")
    rows = []
    while rs.next():
        rows.append(rs.get_row_data())
    df = pd.DataFrame(rows, columns=rs.fields)
    df = df[df["tradestatus"] == "1"].drop(columns="tradestatus")      # 去掉停牌日
    for c in ["open", "high", "low", "close", "volume"]:
        df[c] = pd.to_numeric(df[c])
    df["volume"] = df["volume"] / 100                                    # 股 → 手，和行情软件一致
    return df.reset_index(drop=True)


def daily(codes: list[str], start: str) -> dict[str, pd.DataFrame]:
    """已收盘的前复权日K。前复权价格在除权后会整体变化，所以缓存每天整段重拉一次，当天内复用。"""
    CACHE_DIR.mkdir(exist_ok=True)
    out, need = {}, []
    for code in codes:
        f = CACHE_DIR / f"{code}.csv"
        if f.exists() and date.fromtimestamp(f.stat().st_mtime) == date.today():
            out[code] = pd.read_csv(f)
        else:
            need.append(code)
    if need:
        bs.login()
        try:
            for code in need:
                df = _query(code, start)
                df.to_csv(CACHE_DIR / f"{code}.csv", index=False)
                out[code] = df
        finally:
            bs.logout()
    return out


def _get(url: str) -> dict:
    for attempt in range(5):        # 东方财富接口请求密了会断连，多试几次
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
            return json.loads(_DIRECT.open(req, timeout=10).read())
        except Exception:
            if attempt == 4:
                raise
            time.sleep(3 + attempt * 2)


def quote(code: str) -> dict:
    """实时行情：现价、今开、最高、最低、成交量（手）、量比、昨收、涨跌幅、行情交易日（电脑日期可能和它对不上）。"""
    market = 1 if code.startswith(("6", "9")) else 0
    d = _get(f"https://push2.eastmoney.com/api/qt/stock/get?secid={market}.{code}"
             "&fields=f43,f44,f45,f46,f47,f50,f58,f60,f86,f170")["data"]
    p = lambda k: (d[k] or 0) / 100
    return dict(name=d["f58"], price=p("f43"), high=p("f44"), low=p("f45"), open=p("f46"),
                volume=float(d["f47"] or 0), vol_ratio=p("f50"), prev_close=p("f60"), pct=p("f170"),
                trade_date=datetime.fromtimestamp(d["f86"], BEIJING).date().isoformat() if d.get("f86") else
                datetime.now(BEIJING).date().isoformat())
