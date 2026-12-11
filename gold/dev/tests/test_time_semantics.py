# -*- coding: utf-8 -*-
"""批次5b（审阅红测）：open/close 时间可解析且有序；bar_id 跳跃（无缺口标记）拒绝。"""
import unittest
from datetime import datetime, timedelta

from cta_core.engine import Bar, BaselineX, Engine

T0 = datetime(2026, 1, 9, 21, 5)


def iso(i):
    return (T0 + timedelta(minutes=5 * (i - 1))).isoformat()


def mk(i, o=100.0, c=100.0):
    return Bar(bar_id=i, contract="AU", open_time=iso(i),
               close_time=(T0 + timedelta(minutes=5 * i)).isoformat(), open=o, close=c)


class TestTimeValidation(unittest.TestCase):
    def _warmed(self):
        eng = Engine(lambda: BaselineX())
        for i in range(1, 121):
            eng.on_bar(mk(i))
        return eng

    def test_open_before_prev_close_rejected_no_state_change(self):
        eng = self._warmed()
        st = eng.states["AU"]
        n_events, n_count = len(eng.events), st.count
        bad = Bar(121, "AU", iso(120),  # open_time == bar120 的 open_time（早于其 close）
                  (T0 + timedelta(minutes=5 * 121)).isoformat(), 100.5, 100.5)
        with self.assertRaises(ValueError):
            eng.on_bar(bad)
        self.assertEqual(len(eng.events), n_events)
        self.assertEqual(st.count, n_count)

    def test_open_ge_close_rejected(self):
        eng = self._warmed()
        bad = Bar(121, "AU", iso(121), iso(121), 100.5, 100.5)  # open == close
        with self.assertRaises(ValueError):
            eng.on_bar(bad)

    def test_equal_boundary_across_bars_allowed(self):
        eng = self._warmed()
        eng.on_bar(Bar(121, "AU", (T0 + timedelta(minutes=5 * 120)).isoformat(),  # == bar120 close
                       (T0 + timedelta(minutes=5 * 121)).isoformat(), 100.5, 105.0))
        self.assertEqual(eng.states["AU"].count, 121)

    def test_bar_id_plus_two_without_gap_rejected_and_pending_intact(self):
        eng = self._warmed()
        eng.on_bar(mk(121, 100.0, 105.0))      # 信号 pending（bar121 收盘）
        with self.assertRaises(ValueError):
            eng.on_bar(mk(123, 100.5, 100.5))  # 跳过 122 且无缺口标记
        st = eng.states["AU"]
        self.assertIsNotNone(st.pending)       # pending 未被成交/清除
        self.assertEqual(len([e for e in eng.events if e.kind == "FILL"]), 0)

    def test_long_legal_break_no_reset(self):
        eng = self._warmed()
        eng.on_bar(mk(121, 100.0, 105.0))      # 信号
        # 周末跨 3 天，顺序正确、id 连续：合法，不 reset，正常成交
        ot = datetime(2026, 1, 12, 9, 1)       # 周一早盘
        eng.on_bar(Bar(122, "AU", ot.isoformat(), (ot + timedelta(minutes=5)).isoformat(), 100.5, 100.5))
        self.assertEqual(eng.states["AU"].count, 122)
        self.assertEqual(eng.states["AU"].position, 1)
        self.assertEqual([e.kind for e in eng.events].count("GAP_DETECTED"), 0)


if __name__ == "__main__":
    unittest.main()
