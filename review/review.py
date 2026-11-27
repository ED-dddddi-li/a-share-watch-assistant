"""交易复盘：读券商导出的历史成交 → 按持仓周期配对 → 统计 → 报告写进 reports/ 和 Obsidian。

用法（在项目根目录下）：
  .venv/Scripts/python.exe -X utf8 review/review.py              # 读 trades/ 下所有导出文件
  .venv/Scripts/python.exe -X utf8 review/review.py --no-journal # 不在 Obsidian 交易日志里补建已平仓交易

口径：
- 一笔“交易” = 一个持仓周期：某只证券从 0 股开始买入，中间可以分批买卖，直到再次回到 0 股。
- 盈亏 = 周期内所有成交的“发生金额”之和（券商给的实际资金变动，已含手续费、印花税、过户费）。
- 收益率 = 盈亏 / 周期内买入花的钱（含费用）。
- 导出文件里最后几天的卖出可能还没更新（券商历史成交有延迟），所以没回到 0 股的周期标为“待核对”，不计入统计。
只做统计，不构成投资建议。
"""
from __future__ import annotations

import sys
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path

ROOT = Path(__file__).parent.parent
TRADES_DIR = ROOT / "trades"
REPORT_DIR = ROOT / "reports"
sys.path.insert(0, str(ROOT / "quant"))
import config as _quant_config  # noqa: E402  和盯盘共用 OBSIDIAN_DIR

OBSIDIAN = Path(_quant_config.OBSIDIAN_DIR) if _quant_config.OBSIDIAN_DIR else None
ETF_PREFIX = ("15", "16", "18", "50", "51", "52", "56", "58")
CHEAP_RATE = 0.0001        # 对比用的低佣金假设：万一免五（只用于估算“能省多少”，不代表你能拿到这个费率）


@dataclass
class Fill:
    day: date
    time: str
    code: str
    name: str
    side: str            # "buy" / "sell"
    qty: int
    price: float
    amount: float
    fee: float           # 手续费 + 印花税 + 其他杂费
    commission: float    # 手续费（佣金）
    cash: float          # 发生金额（买为负、卖为正）
    order_id: str


@dataclass
class Cycle:
    code: str
    name: str
    fills: list = field(default_factory=list)
    closed: bool = False

    @property
    def start(self): return self.fills[0].day
    @property
    def end(self): return self.fills[-1].day
    @property
    def pnl(self): return sum(f.cash for f in self.fills)
    @property
    def cost(self): return -sum(f.cash for f in self.fills if f.side == "buy")
    @property
    def ret(self): return self.pnl / self.cost * 100 if self.cost else 0.0
    @property
    def days(self): return (self.end - self.start).days
    @property
    def fees(self): return sum(f.fee for f in self.fills)
    @property
    def buys(self): return [f for f in self.fills if f.side == "buy"]
    @property
    def sells(self): return [f for f in self.fills if f.side == "sell"]

    def avg_price(self, side):
        fs = self.buys if side == "buy" else self.sells
        q = sum(f.qty for f in fs)
        return sum(f.amount for f in fs) / q if q else 0.0

    @property
    def averaged_down(self):
        """周期内是否在比上一笔买入更低的价格继续买（摊平）。"""
        ps = [f.price for f in self.buys]
        return any(b < a for a, b in zip(ps, ps[1:]))

    @property
    def is_etf(self): return self.code.startswith(ETF_PREFIX)


def _num(s: str) -> float:
    s = (s or "").strip().replace(",", "")
    return float(s) if s not in ("", "-", "--") else 0.0


def read_file(path: Path) -> list[Fill]:
    """券商“历史成交”导出：GBK 编码、Tab 分隔，首行是列名。按列名取值，列顺序不同也能读。"""
    raw = path.read_bytes()
    for enc in ("gbk", "utf-8-sig", "utf-8"):
        try:
            text = raw.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    lines = [l for l in text.splitlines() if l.strip()]
    head = [h.strip() for h in lines[0].split("\t")]
    need = ["成交日期", "证券代码", "操作", "成交数量", "成交均价", "成交金额", "发生金额"]
    missing = [c for c in need if c not in head]
    if missing:
        raise ValueError(f"{path.name} 缺少列 {missing}，可能不是“历史成交”导出文件")
    out = []
    for line in lines[1:]:
        cells = [c.strip() for c in line.split("\t")]
        r = dict(zip(head, cells + [""] * (len(head) - len(cells))))
        op = r["操作"]
        side = "buy" if "买" in op else "sell" if "卖" in op else None
        if side is None or not r["成交日期"].isdigit():
            continue                                   # 汇总行、非买卖记录（如分红）跳过
        out.append(Fill(day=datetime.strptime(r["成交日期"], "%Y%m%d").date(), time=r.get("成交时间", ""),
                        code=r["证券代码"].zfill(6), name=r.get("证券名称", ""), side=side,
                        qty=int(_num(r["成交数量"])), price=_num(r["成交均价"]), amount=_num(r["成交金额"]),
                        fee=_num(r.get("手续费")) + _num(r.get("印花税")) + _num(r.get("其他杂费")),
                        commission=_num(r.get("手续费")), cash=_num(r["发生金额"]), order_id=r.get("合同编号", "")))
    return out


def load(dir_: Path = TRADES_DIR) -> list[Fill]:
    """读目录下所有导出文件，去重（多次导出、时间段重叠都没关系），按时间排序。"""
    seen, fills = set(), []
    for p in sorted(dir_.glob("*")):
        if p.suffix.lower() not in (".xls", ".txt", ".csv", ".tsv"):
            continue
        for f in read_file(p):
            key = (f.day, f.time, f.code, f.order_id, f.side, f.qty, f.price)
            if key not in seen:
                seen.add(key)
                fills.append(f)
    fills.sort(key=lambda f: (f.day, f.time))
    return fills


def cycles(fills: list[Fill]) -> list[Cycle]:
    """按证券把成交切成持仓周期。卖出超过已知持仓（导出范围之前就有仓位）的周期也标为待核对。"""
    out, open_ = [], {}
    pos = defaultdict(int)
    for f in fills:
        c = open_.get(f.code)
        if c is None:
            c = open_[f.code] = Cycle(f.code, f.name)
        c.fills.append(f)
        pos[f.code] += f.qty if f.side == "buy" else -f.qty
        if pos[f.code] <= 0:
            c.closed = pos[f.code] == 0 and bool(c.buys)
            out.append(c)
            del open_[f.code]
            pos[f.code] = 0
    out += list(open_.values())
    return out


def _bucket(days: int) -> str:
    return BUCKETS[0] if days <= 1 else BUCKETS[1] if days <= 5 else BUCKETS[2] if days <= 20 else BUCKETS[3]


BUCKETS = ["当天/隔天(≤1天)", "短线(2~5天)", "波段(6~20天)", "中长线(>20天)"]


def _group(cs, key):
    g = defaultdict(list)
    for c in cs:
        g[key(c)].append(c)
    rows = []
    order = lambda kv: (BUCKETS.index(kv[0]) if kv[0] in BUCKETS else 0, kv[0])
    for k, v in sorted(g.items(), key=order):
        w = [c for c in v if c.pnl > 0]
        rows.append(f"| {k} | {len(v)} | {len(w) / len(v) * 100:.0f}% | {sum(c.pnl for c in v):+.2f} | "
                    f"{sum(c.ret for c in v) / len(v):+.2f}% |")
    return ["| 分组 | 笔数 | 胜率 | 合计盈亏(元) | 平均收益率 |", "|---|---|---|---|---|", *rows]


def report(fills: list[Fill], cs: list[Cycle]) -> tuple[str, dict]:
    closed = [c for c in cs if c.closed]
    pending = [c for c in cs if not c.closed]
    wins, losses = [c for c in closed if c.pnl > 0], [c for c in closed if c.pnl <= 0]
    fees = sum(f.fee for f in fills)
    gross = sum(c.pnl + c.fees for c in closed)
    comm = sum(f.commission for f in fills)
    amount = sum(f.amount for f in fills)
    avg =lambda xs: sum(xs) / len(xs) if xs else 0.0
    s = dict(n=len(closed), win=len(wins) / len(closed) * 100 if closed else 0,
             pnl=sum(c.pnl for c in closed), avg_win=avg([c.pnl for c in wins]), avg_loss=avg([c.pnl for c in losses]),
             fees=fees)
    s["payoff"] = s["avg_win"] / abs(s["avg_loss"]) if wins and losses else float("nan")
    span = f"{fills[0].day} ~ {fills[-1].day}" if fills else "-"

    L = [f"# 交易复盘 {date.today()}", "",
         "> 基于券商导出的历史成交做的统计，只反映过去，不构成投资建议。", "",
         f"数据范围：{span}，共 {len(fills)} 笔成交，{len(closed)} 笔已平仓交易，{len(pending)} 笔待核对。", "",
         "## 总览", "",
         "| 指标 | 数值 |", "|---|---|",
         f"| 已平仓交易 | {s['n']} 笔 |",
         f"| 胜率 | {s['win']:.0f}%（赚 {len(wins)} 笔 / 亏 {len(losses)} 笔） |",
         f"| 合计盈亏（已扣费用） | {s['pnl']:+.2f} 元 |",
         f"| 平均每笔盈利 / 亏损 | {s['avg_win']:+.2f} / {s['avg_loss']:+.2f} 元 |",
         f"| 盈亏比 | {s['payoff']:.2f} |",
         f"| 平均持有天数（赚 / 亏） | {avg([c.days for c in wins]):.1f} / {avg([c.days for c in losses]):.1f} 天 |",
         f"| 费用合计（佣金+印花税+杂费） | {fees:.2f} 元 |",
         f"| 费用占不扣费盈亏的比例 | {fees / abs(gross) * 100 if gross else float('nan'):.0f}%（不扣费合计 {gross:+.2f} 元） |",
         ""]
    if closed:
        worst, best = min(closed, key=lambda c: c.pnl), max(closed, key=lambda c: c.pnl)
        L += [f"- 最大亏损：{worst.name} {worst.start}~{worst.end}，{worst.pnl:+.2f} 元（{worst.ret:+.1f}%）",
              f"- 最大盈利：{best.name} {best.start}~{best.end}，{best.pnl:+.2f} 元（{best.ret:+.1f}%）", ""]

    L += ["## 值得注意的地方（自动检查）", ""]
    checks = []
    if wins and losses and avg([c.days for c in losses]) > avg([c.days for c in wins]) * 1.5:
        checks.append("亏损单平均拿得比盈利单久很多：可能存在“赚一点就跑、亏了扛着”的倾向。")
    if wins and losses and s["payoff"] < 1:
        checks.append(f"盈亏比 {s['payoff']:.2f} < 1：平均亏的比平均赚的多，需要更高胜率才能不亏。")
    if amount and comm / amount > 0.0005:
        at_min = sum(1 for f in fills if abs(f.commission - 5) < 0.001)
        extra = comm - amount * CHEAP_RATE
        checks.append(f"实际佣金率 {comm / amount * 10000:.1f}‱（佣金 {comm:.0f} 元 / 成交额 {amount:.0f} 元），"
                      f"{at_min}/{len(fills)} 笔是按最低 5 元收的：单笔金额小，5 元起收会把费率抬得很高。"
                      f"按万一免五估算能省约 {extra:.0f} 元（只是对比，不代表你能拿到这个费率）。")
    if gross and fees / abs(gross) > 0.3:
        checks.append(f"费用吃掉了不扣费盈亏的 {fees / abs(gross) * 100:.0f}%：小金额、高频交易的成本很明显。")
    avgd = [c for c in cs if c.averaged_down]
    if avgd:
        checks.append("出现过“越跌越买（摊平）”：" + "、".join(f"{c.name}（{c.start}）" for c in avgd) + "。")
    months = defaultdict(int)
    for f in fills:
        months[f.day.strftime("%Y-%m")] += 1
    busy = {m: n for m, n in months.items() if n >= 10}
    if busy:
        checks.append("交易比较密集的月份：" + "、".join(f"{m}（{n} 笔）" for m, n in sorted(busy.items())) + "。")
    L += [f"- {x}" for x in checks] or ["- 暂无明显问题。"]

    L += ["", "## 按持有时长", "", *_group(closed, lambda c: _bucket(c.days)),
          "", "## 按品种", "", *_group(closed, lambda c: "ETF" if c.is_etf else "个股"),
          "", "## 按证券", "", *_group(closed, lambda c: f"{c.code} {c.name}"),
          "", "## 按月份（按平仓月份）", "", *_group(closed, lambda c: c.end.strftime("%Y-%m")),
          "", "## 逐笔交易", "",
          "| 证券 | 买入 | 卖出 | 天数 | 买均价 | 卖均价 | 盈亏(元) | 收益率 | 费用 | 备注 |",
          "|---|---|---|---|---|---|---|---|---|---|"]
    for c in sorted(closed, key=lambda c: c.start):
        note = "摊平" if c.averaged_down else ""
        L.append(f"| {c.code} {c.name} | {c.start} | {c.end} | {c.days} | {c.avg_price('buy'):.3f} | "
                 f"{c.avg_price('sell'):.3f} | {c.pnl:+.2f} | {c.ret:+.1f}% | {c.fees:.2f} | {note} |")
    if pending:
        L += ["", "## 待核对（没有回到 0 股，不计入统计）", "",
              "可能是仍在持有，也可能是最近的卖出还没进券商历史成交。过一两天重新导出放进 trades/ 再跑一次即可。", ""]
        for c in pending:
            held = sum(f.qty for f in c.buys) - sum(f.qty for f in c.sells)
            L.append(f"- {c.code} {c.name}：{c.start} 起，买 {sum(f.qty for f in c.buys)} 股、卖 {sum(f.qty for f in c.sells)} 股，"
                     f"按导出数据还剩 {held} 股")
    return "\n".join(L), s


def journal(cs: list[Cycle]) -> list[Path]:
    """给每笔已平仓交易在 Obsidian 交易日志里补一篇（已存在的不覆盖），理由和复盘留给自己写。"""
    made = []
    d = OBSIDIAN / "交易日志"
    if not OBSIDIAN or not OBSIDIAN.exists():
        return made
    d.mkdir(exist_ok=True)
    for c in cs:
        if not c.closed:
            continue
        f = d / f"{c.start} {c.code} {c.name}.md"
        if f.exists():
            continue
        q = sum(x.qty for x in c.buys)
        lines = "\n".join(f"- {x.day} {x.time} {'买入' if x.side == 'buy' else '卖出'} {x.qty} 股 @ {x.price:.3f}，"
                          f"发生金额 {x.cash:+.2f}" for x in c.fills)
        f.write_text(f"""---
type: 交易
代码: "{c.code}"
名称: {c.name}
状态: 已平仓
方向: 买入
买入日期: {c.start}
买入价: {c.avg_price('buy'):.3f}
数量: {q}
止损价:
目标价:
卖出日期: {c.end}
卖出价: {c.avg_price('sell'):.3f}
收益率: {c.ret:.2f}
依据规则:
来源: 券商历史成交导入
tags: [投资, 交易]
---

<!-- 由 review/review.py 根据券商历史成交自动生成；盈亏已扣费用。下面的理由和复盘请自己补。 -->

## 成交明细
{lines}

- 合计盈亏：{c.pnl:+.2f} 元（{c.ret:+.2f}%），持有 {c.days} 天，费用 {c.fees:.2f} 元

## 买入前（回忆补写）
- 为什么买：
- 当时计划什么情况下卖：

## 卖出后复盘
- 为什么卖：
- 有没有按计划执行：
- 这笔做对了什么 / 做错了什么：

相关：[[投资主页]]
""", encoding="utf-8")
        made.append(f)
    return made


def main():
    fills = load()
    if not fills:
        print(f"{TRADES_DIR} 里没有找到导出文件。请在委托软件 查询 → 历史成交 → 右键 → 保存，存到这里。")
        return
    cs = cycles(fills)
    text, s = report(fills, cs)
    REPORT_DIR.mkdir(exist_ok=True)
    out = REPORT_DIR / f"trade_review_{date.today()}.md"
    out.write_text(text, encoding="utf-8")
    print(text)
    print(f"\n报告：{out}")
    if OBSIDIAN and OBSIDIAN.exists():
        ob = OBSIDIAN / "交易复盘" / f"{date.today()} 交易复盘.md"
        ob.parent.mkdir(exist_ok=True)
        ob.write_text(f"---\ntype: 交易复盘\ndate: {date.today()}\n胜率: {s['win']:.0f}\n合计盈亏: {s['pnl']:.2f}\n"
                      f"tags: [投资, 复盘]\n---\n\n{text}\n\n相关：[[投资主页]]、[[交易日志.base|交易日志总表]]\n",
                      encoding="utf-8")
        print(f"Obsidian：{ob}")
        if "--no-journal" not in sys.argv:
            made = journal(cs)
            print(f"交易日志新增 {len(made)} 篇（已存在的不覆盖）")


if __name__ == "__main__":
    main()
