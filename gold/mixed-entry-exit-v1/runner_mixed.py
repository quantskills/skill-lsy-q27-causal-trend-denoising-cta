#!/usr/bin/env python3
"""入场/退出分离对照引擎 v1（mixed-entry-exit-v1，2026-11-03）。

四组（用户授权，机制对照实验）：
  A 原始入场/原始退出   B Kalman入场/Kalman退出
  C 原始入场/Kalman退出 D Kalman入场/原始退出

机制：每组每合约维护**两条同步逐根更新的因果序列**：
  xs_e（入场序列，由 entry_src ∈ {raw, kalman} 驱动，供 20 通道 + 60-SMA 用）
  xs_x（退出序列，由 exit_src ∈ {raw, kalman} 驱动，供 10 退出通道用）
两序列每根 bar 同时更新（各自 Kalman 只用当时及之前的自身 close，无未来）；
同一合约只有一份持仓/pending/账本状态，规则语义与冻结 evaluate 逐字等价
（退化情形 xs_e is xs_x 时与冻结两组行为完全一致，由 A/B 对齐核验背书）。

本模块**不修改任何冻结文件**：继承 backtest/runner.py 的 GroupLedger 账本原语
（_open_trade/_close_trade/_exec_price/Trade/FeeTable/segment_pnls/open_positions），
仅重写 run() 的信号更新部分；冻结 runner.py 的 run 原样保留、原输出不受影响。
evaluate_mixed 与冻结 rules.evaluate 逻辑逐字对应（唯一差别：入口用 xs_e、
退出用 xs_x；退化时恒等于冻结行为）。

降级声明同冻结协议：shift(1) 代理映射 + 事后完整行情的条件化离线回放；
非 PIT、非实盘、非模拟赛验证。
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
GOLD = os.path.normpath(os.path.join(HERE, ".."))
sys.path.insert(0, os.path.join(GOLD, "backtest"))
sys.path.insert(0, os.path.join(GOLD, "dev"))

from runner import (GroupLedger, RuleParams, parse_dt, norm_dt,  # noqa: E402
                    segment_of, INITIAL_CNY, MULT)  # noqa: E402
from cta_core.rules import (FLAT, LONG, SHORT, NONE, ENTER_LONG, ENTER_SHORT,  # noqa: E402
                            EXIT_LONG, EXIT_SHORT)  # noqa: E402
from cta_core.kalman import LocalLevelKalman  # noqa: E402
from cta_core.labels import EntryEvent  # noqa: E402

# 四组定义（顺序即报告顺序）
GROUPS = [
    ("A_raw_raw", "raw", "raw"),
    ("B_kal_kal", "kalman", "kalman"),
    ("C_raw_kal", "raw", "kalman"),
    ("D_kal_raw", "kalman", "raw"),
]


def evaluate_mixed(xs_e, xs_x, position, count, params=RuleParams()):
    """入场用 xs_e（20通道+60SMA），退出用 xs_x（10通道）。与冻结 evaluate 逐字对应。

    xs_e is xs_x（A/B 组）时输出与冻结 rules.evaluate 完全一致。
    """
    if count < params.warmup:
        return NONE
    if position == LONG:
        if xs_x[-1] < min(xs_x[-(params.exit_channel + 1):-1]):
            return EXIT_LONG
        return NONE
    if position == SHORT:
        if xs_x[-1] > max(xs_x[-(params.exit_channel + 1):-1]):
            return EXIT_SHORT
        return NONE
    # FLAT：空仓才入场；先退出不在同根反手（持仓分支已先行返回）
    if len(xs_e) < params.channel + 1 or len(xs_e) < params.sma:
        return NONE
    if xs_e[-1] > max(xs_e[-(params.channel + 1):-1]) and \
            xs_e[-1] > sum(xs_e[-params.sma:]) / params.sma:
        return ENTER_LONG
    if xs_e[-1] < min(xs_e[-(params.channel + 1):-1]) and \
            xs_e[-1] < sum(xs_e[-params.sma:]) / params.sma:
        return ENTER_SHORT
    return NONE


class MixedLedger(GroupLedger):
    """入场/退出输入可分离的账本。继承冻结账本的全部成交/费用/权益原语。"""

    def __init__(self, name, fee_table, entry_src, exit_src, slip_ticks=1,
                 fee_mult=1.0, params=RuleParams(), kalman_cls=LocalLevelKalman):
        assert entry_src in ("raw", "kalman") and exit_src in ("raw", "kalman")
        super().__init__(name, fee_table, slip_ticks=slip_ticks, fee_mult=fee_mult,
                         params=params, kalman_cls=kalman_cls)
        self.entry_src = entry_src
        self.exit_src = exit_src

    # ---- 状态：每合约两条序列 + 一份持仓/账本（同步逐根更新）----
    def st(self, contract):
        if contract not in self.states:
            self.states[contract] = {
                "xs_e": [], "xs_x": [], "count": 0, "pos": FLAT,
                "pending": None, "trade": None,
                "k_e": self.kalman_cls() if self.entry_src == "kalman" else None,
                "k_x": self.kalman_cls() if self.exit_src == "kalman" else None,
            }
        return self.states[contract]

    def run(self, timeline, active_window, roll_plan, mapped_set=None):
        """与冻结 GroupLedger.run 相同的三阶段循环；仅阶段C的序列更新与
        evaluate 调用改为双序列版本。成交/换月/权益/标签索引语义不变。"""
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
            # ---- 阶段C：双序列收盘更新 → 混合规则信号 → 当时权益 ----
            for bar in bars:
                c = bar["contract"]
                st = self.st(c)
                close = bar["close"]
                # 两条序列同步逐根更新；各自 Kalman 只用当时及之前的自身 close
                x_e = float(close) if self.entry_src == "raw" else st["k_e"].step(close)[0]
                x_x = float(close) if self.exit_src == "raw" else st["k_x"].step(close)[0]
                st["xs_e"].append(x_e)
                st["xs_x"].append(x_x)
                st["count"] += 1
                td = bar["trading_date"]
                seg = segment_of(td)
                # 标签索引 t：仅 mapped bar 累加 (contract,segment) 索引（与冻结一致）
                if mapped_set is None or (c, norm_dt(bar["datetime"])) in mapped_set:
                    key = (c, seg)
                    t_idx = self.seg_idx.get(key, 0)
                    self.seg_idx[key] = t_idx + 1
                else:
                    t_idx = None
                first_td, last_td = active_window[c]
                if first_td <= td <= last_td:
                    action = evaluate_mixed(st["xs_e"], st["xs_x"], st["pos"],
                                            st["count"], self.params)
                    if action != NONE:
                        st["pending"] = {"action": action, "signal_dt": bar["datetime"],
                                         "signal_bar": bar["datetime"]}
                        self.signals.append({"group": self.name, "contract": c,
                                             "datetime": bar["datetime"], "trading_date": td,
                                             "action": action, "x": x_e, "segment": seg})
                        if action in (ENTER_LONG, ENTER_SHORT) and seg is not None:
                            n = self.params.channel
                            window = st["xs_e"][-(n + 1):-1]  # 入场通道边界用入场序列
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
