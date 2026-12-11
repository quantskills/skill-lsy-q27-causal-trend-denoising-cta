#!/usr/bin/env python3
"""受限离线对照回测账本 v2（protocol.offline-frozen v1；观察者账本核验修订）。

修订要点（合成手算反例驱动，策略参数不变）：
- 滑点只扣一次：raw_gross 用**原始 open** 计算；slipped_exec_pnl 用滑点价；
  net = raw_gross − fees − slip_total（费/滑各一遍）。两量分列。
- 逐 bar 权益在当时形成：该 bar close 盯市 + 当时累计 realized − 当时已发生 fee/slip
  （开仓费在成交 bar 即扣，不等到平仓、不永不扣）；无未来回填。
- 时间戳一律 datetime.fromisoformat 解析后分组排序（兼容 HH:MM 与 HH:MM:SS），
  禁止字符串比较。每个时间戳内三阶段：A=换月/旧pending取消 → B=普通开盘成交 → C=收盘更新。
- 新合约首根 close 允许产生普通信号（后一根开盘执行）；仅首根 open 不做普通新开。
- 标签事件 t = (contract, segment) 序列内索引（segment 同时隔开研究分段与合约）；
  预热 count 不参与标签索引。
- FeeTable 拒绝非有限/负数/重复冲突费率。

降级声明：shift(1) 代理映射 + 事后完整行情的条件化离线回放；非 PIT、非实盘、非模拟赛验证。
"""
import csv
import math
import os
import sys
from dataclasses import dataclass
from datetime import datetime

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "dev"))
from cta_core.rules import (FLAT, LONG, SHORT, NONE, ENTER_LONG, ENTER_SHORT,  # noqa: E402
                            EXIT_LONG, EXIT_SHORT, RuleParams, evaluate)  # noqa: E402
from cta_core.kalman import LocalLevelKalman  # noqa: E402
from cta_core.labels import EntryEvent  # noqa: E402

MULT = 1000.0
TICK = 0.02
TICK_CNY = TICK * MULT  # 20 元/手
INITIAL_CNY = 1_000_000.0
SPLITS = [("dev", "20260105", "20260430"), ("test1", "20260506", "20260629"),
          ("test2", "20260630", "20260821"), ("test3", "20260824", "20261023")]


def parse_dt(ts):
    """统一解析（naive/aware、HH:MM/HH:MM:SS 均可）；字符串比较禁止。"""
    return datetime.fromisoformat(ts)


def norm_dt(ts):
    return parse_dt(ts).isoformat()


def segment_of(trading_date):
    for name, lo, hi in SPLITS:
        if lo <= trading_date <= hi:
            return name
    return None


class FeeTable:
    """费率表：拒绝非有限/负数/重复冲突；缺项在成交时 fail。"""

    def __init__(self, rows):
        self.m = {}
        for r in rows:
            key = (r["date"], r["symbol"].replace(".SHF", ""))
            vals = {"open": float(r["open_fee"]),
                    "close_yesterday": float(r["close_yesterday_fee"]),
                    "close_today": float(r["close_today_fee"])}
            for v in vals.values():
                if not math.isfinite(v) or v < 0:
                    raise ValueError(f"invalid fee {key}: {vals}")
            if key in self.m and self.m[key] != vals:
                raise ValueError(f"conflicting duplicate fee rows for {key}")
            self.m[key] = vals

    def get(self, date, symbol):
        key = (date, symbol.replace(".SHF", ""))
        if key not in self.m:
            raise ValueError(f"fee missing for {key}")
        return self.m[key]


@dataclass
class Trade:
    contract: str
    direction: int
    size_lots: int
    entry_raw_open: float
    entry_exec_price: float   # 含滑点
    entry_bar: str
    entry_trading_date: str
    entry_fee: float
    entry_slip_cny: float
    exit_raw_open: float = None
    exit_exec_price: float = None
    exit_bar: str = None
    exit_trading_date: str = None
    exit_fee: float = 0.0
    exit_slip_cny: float = 0.0
    exit_reason: str = None  # SIGNAL | ROLL
    raw_gross: float = None          # 原始 open 口径毛损益
    slipped_exec_pnl: float = None   # 滑点价口径执行损益（恒 = raw_gross − slip_total）
    fee_total: float = None
    slip_total: float = None
    net: float = None                # = raw_gross − fee_total − slip_total

    def close(self, raw_open, exec_price, bar_dt, td, fee, slip_cny, reason):
        self.exit_raw_open = raw_open
        self.exit_exec_price = exec_price
        self.exit_bar = bar_dt
        self.exit_trading_date = td
        self.exit_fee, self.exit_slip_cny, self.exit_reason = fee, slip_cny, reason
        self.raw_gross = (raw_open - self.entry_raw_open) * self.direction * MULT * self.size_lots
        self.fee_total = self.entry_fee + fee
        self.slip_total = self.entry_slip_cny + slip_cny
        self.slipped_exec_pnl = (exec_price - self.entry_exec_price) * self.direction * MULT * self.size_lots
        self.net = self.raw_gross - self.fee_total - self.slip_total


class GroupLedger:
    def __init__(self, name, fee_table, slip_ticks=1, fee_mult=1.0,
                 params=RuleParams(), kalman_cls=LocalLevelKalman):
        self.name = name
        self.fees = fee_table
        self.slip_ticks = slip_ticks
        self.fee_mult = fee_mult
        self.params = params
        self.kalman_cls = kalman_cls

    def _exec_price(self, raw_open, side, direction):
        slip = self.slip_ticks * TICK
        if side == "open":
            return raw_open + slip if direction == LONG else raw_open - slip
        return raw_open - slip if direction == LONG else raw_open + slip

    def _open_trade(self, contract, direction, bar, reason):
        st = self.st(contract)
        dt = bar["trading_date"]
        raw = bar["open"]
        px = self._exec_price(raw, "open", direction)
        fee = self.fees.get(dt, contract)["open"] * self.fee_mult
        slip_cny = self.slip_ticks * TICK_CNY
        st["pos"] = direction
        st["trade"] = Trade(contract, direction, 1, raw, px, bar["datetime"], dt, fee, slip_cny)
        self.fee_cum += fee
        self.slip_cum += slip_cny
        self.fills.append({"group": self.name, "contract": contract, "datetime": bar["datetime"],
                           "trading_date": dt, "side": "OPEN", "direction": direction,
                           "price": px, "raw_open": raw, "fee": fee, "slip_cny": slip_cny,
                           "reason": reason})

    def _close_trade(self, contract, bar, reason, close_type=None):
        st = self.st(contract)
        t = st["trade"]
        direction = st["pos"]
        dt = bar["trading_date"]
        raw = bar["open"]
        px = self._exec_price(raw, "close", direction)
        if close_type is None:
            close_type = "close_today" if dt == t.entry_trading_date else "close_yesterday"
        fee = self.fees.get(dt, contract)[close_type] * self.fee_mult
        slip_cny = self.slip_ticks * TICK_CNY
        t.close(raw, px, bar["datetime"], dt, fee, slip_cny, reason)
        self.realized_raw += t.raw_gross  # 累计 raw_gross；费滑统一由 fee_cum/slip_cum 扣一次
        self.fee_cum += fee
        self.slip_cum += slip_cny
        self.trades_closed.append(t)
        st["pos"] = FLAT
        st["trade"] = None
        self.fills.append({"group": self.name, "contract": contract, "datetime": bar["datetime"],
                           "trading_date": dt, "side": "CLOSE", "direction": direction,
                           "price": px, "raw_open": raw, "fee": fee, "slip_cny": slip_cny,
                           "reason": reason, "close_type": close_type,
                           "raw_gross": t.raw_gross, "net": t.net})

    def st(self, contract):
        if contract not in self.states:
            self.states[contract] = {
                "xs": [], "count": 0, "pos": FLAT, "pending": None, "trade": None,
                "kalman": None if self.name == "baseline" else self.kalman_cls()}
        return self.states[contract]

    def x_of(self, st, close):
        if self.name == "baseline":
            return float(close)
        return st["kalman"].step(close)[0]

    # ---- 主回放 ----
    def run(self, timeline, active_window, roll_plan, mapped_set=None):
        self.states = {}
        self.signals, self.fills = [], []
        self.trades_closed = []
        self.roll_events, self.cancelled, self.pending_final = [], [], []
        self.entry_events, self.equity_rows = [], []
        self.realized_raw = 0.0
        self.fee_cum, self.slip_cum = 0.0, 0.0
        self.peak, self.max_dd = INITIAL_CNY, 0.0
        self.seg_idx = {}

        groups = {}
        for b in timeline:
            groups.setdefault(norm_dt(b["datetime"]), []).append(b)
        dts = sorted(groups, key=parse_dt)
        first_bar = {}
        for b in timeline:
            k = (b["contract"], b["trading_date"])
            if k not in first_bar or parse_dt(b["datetime"]) < parse_dt(first_bar[k]["datetime"]):
                first_bar[k] = b
        by_cd = {(b["contract"], norm_dt(b["datetime"])): b for b in timeline}
        rolled = set()

        for dt_key in dts:
            bars = sorted(groups[dt_key], key=lambda b: b["contract"])
            # ---- 阶段A：换月处理与旧 pending 取消（先于任何成交）----
            for eff_td, (old, new) in sorted(roll_plan.items()):
                if eff_td in rolled:
                    continue
                fb = first_bar.get((new, eff_td))
                if fb is None or norm_dt(fb["datetime"]) != dt_key:
                    continue
                rolled.add(eff_td)
                sold = self.st(old)
                if sold["pending"] is not None:
                    self.cancelled.append({"group": self.name, "contract": old,
                                           "datetime": dt_key, **sold["pending"]})
                    sold["pending"] = None  # 旧 pending 活跃终止取消并审计，不迁移执行
                if sold["pos"] != FLAT:
                    old_bar = by_cd.get((old, dt_key))
                    if old_bar is None:
                        raise ValueError(
                            f"roll fail: old contract {old} lacks open price at {dt_key}")
                    direction = sold["pos"]
                    self._close_trade(old, old_bar, "ROLL")
                    self.roll_events.append(
                        {"group": self.name, "datetime": dt_key, "old": old, "new": new,
                         "leg": "CLOSE_OLD",
                         "price": self.trades_closed[-1].exit_exec_price,
                         "raw_open": old_bar["open"]})
                    self._open_trade(new, direction, fb, "ROLL")
                    self.roll_events.append(
                        {"group": self.name, "datetime": dt_key, "old": old, "new": new,
                         "leg": "OPEN_NEW",
                         "price": self.states[new]["trade"].entry_exec_price,
                         "raw_open": fb["open"]})
            # ---- 阶段B：普通开盘成交（pending 所在合约的下一根；绝不同 bar）----
            for bar in bars:
                st = self.st(bar["contract"])
                if st["pending"] is not None:
                    pend = st["pending"]
                    if parse_dt(pend["signal_dt"]) >= parse_dt(bar["datetime"]):
                        raise ValueError("same-bar fill rejected")
                    self._close_or_open(bar["contract"], pend["action"], bar, "SIGNAL")
                    st["pending"] = None
            # ---- 阶段C：收盘更新 → 普通信号（新合约首根 close 允许产生信号）→ 当时权益 ----
            for bar in bars:
                c = bar["contract"]
                st = self.st(c)
                x = self.x_of(st, bar["close"])
                st["xs"].append(x)
                st["count"] += 1
                td = bar["trading_date"]
                seg = segment_of(td)
                # 标签索引 t 与 build_label_sequences 严格共用同一索引表：
                # 仅 mapped bar 累加 (contract,segment) 索引；预热/旧合约覆盖 bar 不累加。
                if mapped_set is None or (c, norm_dt(bar["datetime"])) in mapped_set:
                    key = (c, seg)
                    t_idx = self.seg_idx.get(key, 0)
                    self.seg_idx[key] = t_idx + 1
                else:
                    t_idx = None
                first_td, last_td = active_window[c]
                if first_td <= td <= last_td:
                    action = evaluate(st["xs"], st["pos"], st["count"], self.params)
                    if action != NONE:
                        st["pending"] = {"action": action, "signal_dt": bar["datetime"],
                                         "signal_bar": bar["datetime"]}
                        self.signals.append({"group": self.name, "contract": c,
                                             "datetime": bar["datetime"], "trading_date": td,
                                             "action": action, "x": x, "segment": seg})
                        if action in (ENTER_LONG, ENTER_SHORT) and seg is not None:
                            n = self.params.channel
                            window = st["xs"][-(n + 1):-1]
                            b = max(window) if action == ENTER_LONG else min(window)
                            self.entry_events.append(EntryEvent(
                                event_id=f"{self.name}-{c}-{bar['datetime']}",
                                contract=c,
                                direction=LONG if action == ENTER_LONG else SHORT,
                                t=t_idx, boundary=b, segment=seg))
                # 当时权益：该 bar close 盯市 + 当时累计 realized − 当时已发生 fee/slip
                if mapped_set is None or (c, dt_key) in mapped_set:
                    unreal = 0.0
                    if st["trade"] is not None:
                        t = st["trade"]
                        unreal = (bar["close"] - t.entry_raw_open) * t.direction * MULT
                    eq = INITIAL_CNY + self.realized_raw + unreal - self.fee_cum - self.slip_cum
                    self.equity_rows.append({"group": self.name, "datetime": dt_key,
                                             "trading_date": td, "contract": c,
                                             "position": st["pos"], "equity": round(eq, 6),
                                             "segment": seg})
                    self.peak = max(self.peak, eq)
                    self.max_dd = max(self.max_dd, self.peak - eq)
        # ---- 尾部：pending 单列；不虚构下一 open、不强平 ----
        for c, st in self.states.items():
            if st["pending"] is not None:
                self.pending_final.append({"group": self.name, "contract": c, **st["pending"]})
        return self

    def _close_or_open(self, contract, action, bar, reason):
        if action in (ENTER_LONG, ENTER_SHORT):
            self._open_trade(contract, LONG if action == ENTER_LONG else SHORT, bar, reason)
        else:
            if self.st(contract)["pos"] == FLAT:
                raise ValueError("exit with no position")
            self._close_trade(contract, bar, reason)

    def open_positions(self, last_close):
        """最终持仓按各自最后 raw close 盯市；不隐含平仓费。"""
        out = []
        for c, st in self.states.items():
            if st["trade"] is not None:
                t = st["trade"]
                lc = last_close.get(c)
                if lc is None:
                    raise ValueError(f"final mark missing last close for {c}")
                out.append({"group": self.name, "contract": c, "direction": t.direction,
                            "entry_raw_open": t.entry_raw_open,
                            "entry_exec_price": t.entry_exec_price,
                            "entry_bar": t.entry_bar, "mark_close": lc,
                            "unrealized_raw": (lc - t.entry_raw_open) * t.direction * MULT,
                            "note": "最终持仓按最后rawclose盯市,不隐含平仓费"})
        return out

    def segment_pnls(self):
        """各段 PnL = 段末权益 − 段前权益（含跨段持仓，不按交易退出段分类）。"""
        out = {}
        last_eq = INITIAL_CNY
        for seg, lo, hi in SPLITS:
            rows = [r for r in self.equity_rows if r["segment"] == seg]
            if not rows:
                out[seg] = None
                continue
            out[seg] = round(rows[-1]["equity"] - last_eq, 6)
            last_eq = rows[-1]["equity"]
        return out


def load_bars(path):
    rows = []
    with open(path, newline="") as f:
        for r in csv.DictReader(f):
            row = {"contract": r["symbol"], "datetime": r["datetime"],
                   "trading_date": r["trading_date"], "open": float(r["open"]),
                   "high": float(r["high"]), "low": float(r["low"]),
                   "close": float(r["close"]), "origin": r.get("origin", "clean")}
            for k in ("open", "high", "low", "close"):
                if not math.isfinite(row[k]):
                    raise ValueError(f"non-finite price in input: {row}")
            rows.append(row)
    return rows


def build_mapping(map_rows):
    """active_window {sym:(首活跃td,末活跃td D)}；roll_plan {生效td:(旧,新)}。"""
    eff = [(m["date"], m["pit_effective_symbol"]) for m in map_rows if m["pit_effective_symbol"]]
    window, rolls = {}, {}
    for i, (d, sym) in enumerate(eff):
        if sym not in window:
            window[sym] = [d, d]
        window[sym][0] = min(window[sym][0], d)
        window[sym][1] = max(window[sym][1], d)  # 逐映射行更新末日（含最后合约无后继 switch）
        nxt_sym = eff[i + 1][1] if i + 1 < len(eff) else None
        if nxt_sym and nxt_sym != sym and eff[i + 1][0] not in rolls:
            rolls[eff[i + 1][0]] = (sym, nxt_sym)
    return {k: tuple(v) for k, v in window.items()}, rolls


# ---- 事后标签/匹配（同 (contract,segment) 完整序列独立分组，禁止全局混用 t）----
def build_label_sequences(mapped_bars):
    """mapped bars -> {(contract, segment): [close,...]}（datetime 升序）。
    序列天然以该合约该段活跃截止/换月为界，未来5越界即不可评价。"""
    from cta_core.labels import label_false_breakouts, match_lags, lag_stats, label_summary
    seqs = {}
    for b in sorted(mapped_bars, key=lambda r: parse_dt(r["datetime"])):
        seg = segment_of(b["trading_date"])
        if seg is None:
            continue
        seqs.setdefault((b["contract"], seg), []).append(b["close"])

    class _View:
        def __init__(self, closes, contract, seg):
            self.closes, self.c, self.s = closes, contract, seg

        def at(self, i):
            if 0 <= i < len(self.closes):
                return (self.closes[i], self.c, self.s)
            return None

    return seqs, _View


def run_labels(baseline_events, filtered_events, mapped_bars):
    """逐 (contract,segment) 分组调用 labels（互不混用索引）；返回 labels/matches/stats。"""
    from cta_core.labels import label_false_breakouts, match_lags, lag_stats, label_summary
    seqs, view_cls = build_label_sequences(mapped_bars)
    label_results = {}
    for (c, seg), closes in seqs.items():
        evs = [e for e in baseline_events if e.contract == c and e.segment == seg]
        if evs:
            label_results.update(label_false_breakouts(evs, view_cls(closes, c, seg)))
    by_seg = {}
    for e in baseline_events:
        by_seg.setdefault(e.segment, []).append(e)
    for e in filtered_events:
        by_seg.setdefault(e.segment, []).append(e)
    matches = {}
    for seg in sorted({e.segment for e in baseline_events} | {e.segment for e in filtered_events}):
        b = sorted([e for e in baseline_events if e.segment == seg], key=lambda e: (e.t, e.event_id))
        f = sorted([e for e in filtered_events if e.segment == seg], key=lambda e: (e.t, e.event_id))
        matches[seg] = lag_stats(match_lags(b, f))
    summary = label_summary(label_results) if label_results else {
        "n_events": 0, "evaluable": 0, "unevaluable": 0, "false_breakout": 0,
        "no_return": 0, "false_rate": None}
    return {"labels": label_results, "matches": matches, "summary": summary}
