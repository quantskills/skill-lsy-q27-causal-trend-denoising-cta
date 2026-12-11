"""成交时序语义核验器（协议 v2 §5/§7 与边界草案 B2；不计算盈亏/费用）。

事件顺序：先 on_open（执行上根已确认待执行信号，用本根**原始开盘价**），
后 on_close（本根收盘产生信号，成为 pending，下一根才允许成交）。
缺口只接受显式外部标记（bar.gap），绝不按时间差启发式检测。
持仓绝不因缺口清零；跨缺口 pending 标记 blocked/unverifiable 并保留审计；
指标重置不解除既有持仓/风险阻断。信号/成交均为本地 synthetic 语义事件。
"""

from dataclasses import dataclass, field
from datetime import datetime

from .rules import (FLAT, NONE, RuleParams, evaluate)


class BaselineX:
    """基线组：X = 原始收盘（identity）。"""

    def on_bar(self, close):
        return float(close)

    def reset(self):
        pass


class KalmanX:
    """实验组：X = 前向 Kalman 状态 m（每实例/每合约独立状态）。"""

    def __init__(self, kalman_cls):
        self._cls = kalman_cls
        self.reset()

    def on_bar(self, close):
        return self.k.step(close)[0]

    def reset(self):
        self.k = self._cls()  # 重置=全新状态（缺口后重新预热；禁止跨合约继承）


@dataclass(frozen=True)
class Bar:
    bar_id: int
    contract: str
    open_time: str
    close_time: str
    open: float
    close: float
    gap: str = None  # 显式外部缺口标记："complete" | "partial" | None


@dataclass
class Event:
    kind: str
    contract: str
    bar_id: int
    detail: dict = field(default_factory=dict)


class ContractState:
    def __init__(self, source_factory):
        self.source = source_factory()
        self.xs = []            # X 序列（当前合约、自上次指标重置）
        self.count = 0          # 自上次指标重置以来观测根数（当前根计入）
        self.position = FLAT
        self.pending = None     # {"action", "signal_bar_id", "close_time"}
        self.blocked_pending = []  # 跨缺口被阻断的信号（审计对象，永久保留）
        self.risk_blocked = False  # 既有持仓跨缺口：阻断新信号/成交，预热完成也不解除
        self.last_bar_id = 0
        self.last_close_time = None


class Engine:
    def __init__(self, source_factory, params=RuleParams()):
        self.source_factory = source_factory
        self.params = params
        self.states = {}
        self.events = []

    def state(self, contract):
        if contract not in self.states:
            self.states[contract] = ContractState(self.source_factory)
        return self.states[contract]

    def on_bar(self, bar):
        st = self.state(bar.contract)
        # --- 校验（任何失败不得改变状态） ---
        try:
            ot = datetime.fromisoformat(bar.open_time)
            ct = datetime.fromisoformat(bar.close_time)
        except (ValueError, TypeError):
            raise ValueError("open_time/close_time must be parseable ISO datetimes")
        if ot >= ct:
            raise ValueError("open_time must be strictly before close_time")
        if st.last_close_time is not None and ot < st.last_close_time:
            raise ValueError("open_time before previous bar close_time")
        if not isinstance(bar.bar_id, int) or bar.bar_id <= st.last_bar_id:
            raise ValueError("bar must be a successor (strictly increasing bar_id)")
        if bar.gap:
            if not isinstance(bar.bar_id, int):
                raise ValueError("gap bar needs integer bar_id")
        elif bar.bar_id != st.last_bar_id + 1:
            raise ValueError("non-successor bar_id without explicit gap marker")
        st.last_bar_id = bar.bar_id
        st.last_close_time = ct

        # 缺口事件（先于 on_open：跨缺口 pending 不可核验）
        if bar.gap:
            self.events.append(Event("GAP_DETECTED", bar.contract, bar.bar_id, {"gap": bar.gap}))
            if st.pending is not None:
                st.blocked_pending.append(dict(st.pending))
                self.events.append(Event("PENDING_BLOCKED", bar.contract, bar.bar_id, dict(st.pending)))
                st.pending = None
            st.source.reset()
            st.xs = []
            st.count = 0
            self.events.append(Event("INDICATORS_RESET", bar.contract, bar.bar_id, {}))
            # 保守开发边界：已有持仓或有未核验订单（blocked_pending 非空）均显式阻断，
            # 直到有独立处置；本轮不实现恢复。此为开发期约定，非最终冻结规则。
            if st.position != FLAT or st.blocked_pending:
                st.risk_blocked = True  # 永久阻断（指标预热完成也不解除）
                self.events.append(Event("RISK_BLOCKED", bar.contract, bar.bar_id,
                                         {"position": st.position,
                                          "blocked_pending": len(st.blocked_pending)}))

        # on_open：执行上根已确认信号（原始开盘价；后继bar已由 bar_id/时间检查保证）
        if st.risk_blocked and st.pending is not None:
            st.blocked_pending.append(dict(st.pending))
            self.events.append(Event("PENDING_BLOCKED", bar.contract, bar.bar_id, dict(st.pending)))
            st.pending = None
        if st.pending is not None:
            pend = st.pending
            if pend["signal_bar_id"] >= bar.bar_id:
                raise ValueError("same-bar fill rejected")
            action = pend["action"]
            if action == "ENTER_LONG":
                st.position = 1
            elif action == "ENTER_SHORT":
                st.position = -1
            else:  # EXIT_LONG / EXIT_SHORT
                st.position = FLAT
            self.events.append(Event("FILL", bar.contract, bar.bar_id,
                                     {"action": action, "price": float(bar.open),
                                      "signal_bar_id": pend["signal_bar_id"]}))
            st.pending = None

        # on_close：本根 X → 计数 → 信号（本根收盘后才可确认，下一根才允许成交）
        x = st.source.on_bar(bar.close)
        st.xs.append(x)
        st.count += 1
        if st.risk_blocked:
            return None  # 指标继续预热，但风险阻断期不出新交易信号
        action = evaluate(st.xs, st.position, st.count, self.params)
        if action != NONE:
            st.pending = {"action": action, "signal_bar_id": bar.bar_id,
                          "close_time": bar.close_time}
            self.events.append(Event("SIGNAL", bar.contract, bar.bar_id,
                                     {"action": action, "x": x, "close_time": bar.close_time}))
        return None

    def finish(self):
        """末根信号保留 pending，仅记录审计，不产生虚构成交。"""
        for contract, st in self.states.items():
            if st.pending is not None:
                self.events.append(Event("PENDING_FINAL", contract, st.last_bar_id,
                                         dict(st.pending)))
