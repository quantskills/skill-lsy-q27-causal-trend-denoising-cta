# -*- coding: utf-8 -*-
"""批次3a：成交时序语义（下一根原始开盘成交、同根拒绝、末根pending、退出/不加仓/不反手）。"""
import unittest

from datetime import datetime, timedelta

from cta_core.engine import Bar, BaselineX, Engine
from cta_core.rules import RuleParams

P = RuleParams()
_T0 = datetime(2026, 1, 9, 9, 0)


def mk(bar_id, o, c, contract="AU", ot=None, ct=None):
    base = _T0 + timedelta(minutes=5 * bar_id)
    return Bar(bar_id=bar_id, contract=contract,
               open_time=ot or base.isoformat(),
               close_time=ct or (base + timedelta(minutes=5)).isoformat(), open=o, close=c)


def flat_engine(n=120, value=100.0):
    eng = Engine(lambda: BaselineX())
    for i in range(1, n + 1):
        eng.on_bar(mk(i, value, value))
    return eng


class TestNextOpenFill(unittest.TestCase):
    def test_signal_at_close_fills_at_next_raw_open(self):
        eng = flat_engine(119)
        eng.on_bar(mk(120, 100.0, 105.0))  # 收盘产生多头信号
        sig = [e for e in eng.events if e.kind == "SIGNAL"]
        self.assertEqual(len(sig), 1)
        self.assertEqual(sig[0].bar_id, 120)
        fills0 = [e for e in eng.events if e.kind == "FILL"]
        self.assertEqual(fills0, [])  # 本根不成交
        eng.on_bar(mk(121, 100.5, 100.5, ot=sig[0].detail.get("close_time", "t")))
        fills = [e for e in eng.events if e.kind == "FILL"]
        self.assertEqual(len(fills), 1)
        self.assertEqual(fills[0].bar_id, 121)        # 后继 bar
        self.assertEqual(fills[0].detail["price"], 100.5)  # 原始 open，非滤波值
        self.assertEqual(fills[0].detail["signal_bar_id"], 120)
        st = eng.states["AU"]
        self.assertEqual(st.position, 1)              # 持仓来自模拟成交

    def test_next_open_may_equal_prev_close_time_but_must_be_successor(self):
        eng = flat_engine(119)
        eng.on_bar(Bar(120, "AU", "2026-01-12 10:30:00", "2026-01-12 10:35:00", 100.0, 105.0))
        eng.on_bar(Bar(121, "AU", "2026-01-12 10:35:00", "2026-01-12 10:40:00", 100.5, 100.5))
        fills = [e for e in eng.events if e.kind == "FILL"]
        self.assertEqual(len(fills), 1)  # 时间相同但为后继 bar：允许
        with self.assertRaises(ValueError):
            eng.on_bar(Bar(121, "AU", "2026-01-12T10:35:00", "2026-01-12T10:40:00",
                           100.0, 100.0))  # 同根重复（合法ISO时间）：拒绝

    def test_last_bar_signal_stays_pending_no_fictional_fill(self):
        eng = flat_engine(119)
        eng.on_bar(mk(120, 100.0, 105.0))
        eng.finish()
        finals = [e for e in eng.events if e.kind == "PENDING_FINAL"]
        self.assertEqual(len(finals), 1)
        self.assertEqual([e for e in eng.events if e.kind == "FILL"], [])


class TestExitNoPyramidNoReverse(unittest.TestCase):
    def _long_position(self):
        eng = flat_engine(119)
        eng.on_bar(mk(120, 100.0, 105.0))
        eng.on_bar(mk(121, 100.5, 100.5))
        return eng

    def test_no_pyramiding_while_long(self):
        eng = self._long_position()
        n_ev = len(eng.events)
        eng.on_bar(mk(122, 101.0, 106.0))  # 再次上破：持仓中不产生新入场
        new_sigs = [e for e in eng.events[n_ev:] if e.kind == "SIGNAL"]
        self.assertEqual(new_sigs, [])
        self.assertEqual(eng.states["AU"].position, 1)

    def test_long_exit_fills_next_open_and_no_same_bar_reverse(self):
        eng = self._long_position()
        eng.on_bar(mk(122, 101.0, 101.0))
        eng.on_bar(mk(123, 100.0, 94.0))  # < min(past10)=100 → EXIT_LONG 信号
        sig = [e for e in eng.events if e.kind == "SIGNAL" and e.bar_id == 123]
        self.assertEqual(sig[0].detail["action"], "EXIT_LONG")
        eng.on_bar(mk(124, 93.5, 93.5))   # 下一根开盘成交退出
        fills = [e for e in eng.events if e.kind == "FILL"]
        self.assertEqual(fills[-1].detail["action"], "EXIT_LONG")
        self.assertEqual(fills[-1].detail["price"], 93.5)
        self.assertEqual(eng.states["AU"].position, 0)  # 退出后空仓，未反手

    def test_short_flow_symmetric(self):
        eng = flat_engine(119)
        eng.on_bar(mk(120, 100.0, 95.0))  # ENTER_SHORT
        eng.on_bar(mk(121, 94.5, 94.5))
        self.assertEqual(eng.states["AU"].position, -1)
        eng.on_bar(mk(122, 94.0, 94.0))
        eng.on_bar(mk(123, 94.0, 106.0))  # > max(past10)=94 → EXIT_SHORT
        eng.on_bar(mk(124, 106.5, 106.5))
        self.assertEqual(eng.states["AU"].position, 0)


if __name__ == "__main__":
    unittest.main()
