# -*- coding: utf-8 -*-
"""批次3b：缺口（显式标记）与跨合约隔离语义。"""
import unittest

from datetime import datetime, timedelta

from cta_core.engine import Bar, BaselineX, KalmanX, Engine
from cta_core.kalman import LocalLevelKalman
from cta_core.rules import RuleParams

P = RuleParams()
_T0 = datetime(2026, 1, 9, 21, 5)


def mk(i, o=100.0, c=100.0, contract="AU", gap=None):
    ot = _T0 + timedelta(minutes=5 * (i - 1))
    return Bar(bar_id=i, contract=contract, open_time=ot.isoformat(),
               close_time=(ot + timedelta(minutes=5)).isoformat(), open=o, close=c, gap=gap)


def warmed_long_engine(n=120):
    eng = Engine(lambda: BaselineX())
    for i in range(1, n):
        eng.on_bar(mk(i))
    eng.on_bar(mk(120, 100.0, 105.0))  # 多头信号
    eng.on_bar(mk(121, 100.5, 100.5))  # 成交 → LONG
    return eng


class TestLegalBreaksNotGaps(unittest.TestCase):
    def test_weekend_lunch_without_marker_no_reset(self):
        eng = Engine(lambda: BaselineX())
        for i in range(1, 121):
            eng.on_bar(mk(i))
        self.assertEqual(eng.states["AU"].count, 120)
        eng.on_bar(Bar(121, "AU", "2026-01-16 21:05:00", "2026-01-16 21:10:00", 100.0, 105.0))
        # 跨越周末/午休但无显式缺口标记：不重置
        self.assertEqual(eng.states["AU"].count, 121)
        self.assertEqual([e for e in eng.events if e.kind == "GAP_DETECTED"], [])
        self.assertEqual(len([e for e in eng.events if e.kind == "FILL"]), 0)  # 信号在121收盘才产生
        eng.on_bar(Bar(122, "AU", "2026-01-16 21:10:00", "2026-01-16 21:15:00", 100.5, 100.5))
        self.assertEqual(eng.states["AU"].count, 122)  # 合法休市不计缺口、计数连续
        fills = [e for e in eng.events if e.kind == "FILL"]
        self.assertEqual(len(fills), 1)  # 下一根开盘正常成交


class TestExplicitGap(unittest.TestCase):
    def _gap_scenario(self, gap_kind):
        eng = warmed_long_engine()
        st = eng.states["AU"]
        self.assertEqual(st.position, 1)
        eng.on_bar(mk(122, 99.0, 104.0, gap=gap_kind))  # 显式缺口（complete/partial 同处理）
        return eng, st

    def test_complete_gap_resets_indicators_keeps_position_blocks_pending(self):
        eng, st = self._gap_scenario("complete")
        kinds = [e.kind for e in eng.events]
        self.assertIn("GAP_DETECTED", kinds)
        self.assertIn("INDICATORS_RESET", kinds)
        self.assertIn("RISK_BLOCKED", kinds)
        self.assertEqual(st.position, 1)        # 持仓不清零
        self.assertTrue(st.risk_blocked)
        self.assertEqual(st.count, 1)           # 缺口bar计入新预热（第1根）
        fills = [e for e in eng.events if e.kind == "FILL"]
        self.assertEqual(len(fills), 1)         # 缺口bar开盘价不自动成交旧pending

    def test_partial_gap_same_treatment(self):
        eng, st = self._gap_scenario("partial")
        self.assertIn("GAP_DETECTED", [e.kind for e in eng.events])
        self.assertEqual(st.position, 1)
        self.assertTrue(st.risk_blocked)

    def test_warmup_completion_does_not_lift_risk_block(self):
        eng, st = self._gap_scenario("complete")
        for i in range(123, 123 + 130):
            eng.on_bar(mk(i, 100.0, 100.0))
        self.assertGreaterEqual(st.count, 120)  # 指标预热已完成
        self.assertTrue(st.risk_blocked)        # 但既有持仓阻断不解除
        self.assertEqual(st.position, 1)

    def test_blocked_pending_never_autofills_after_gap(self):
        eng = Engine(lambda: BaselineX())
        for i in range(1, 120):
            eng.on_bar(mk(i))
        eng.on_bar(mk(120, 100.0, 105.0))       # 信号 pending（未成交）
        eng.on_bar(mk(121, 100.5, 100.5, gap="complete"))  # 缺口：pending 阻断
        n_fills = len([e for e in eng.events if e.kind == "FILL"])
        for i in range(122, 140):
            eng.on_bar(mk(i, 100.0, 100.0))
        self.assertEqual(len([e for e in eng.events if e.kind == "FILL"]), n_fills)
        self.assertEqual(eng.states["AU"].position, 0)


class TestContractIsolation(unittest.TestCase):
    def test_new_contract_fresh_state_no_cross_fill(self):
        eng = Engine(lambda: BaselineX())
        for i in range(1, 120):
            eng.on_bar(mk(i, contract="AU2604"))
        eng.on_bar(mk(120, 100.0, 105.0, contract="AU2604"))  # AU2604 pending
        for i in range(1, 3):
            eng.on_bar(mk(i, 999.0, 999.0, contract="AU2606"))  # 另一合约的报价
        st4, st6 = eng.states["AU2604"], eng.states["AU2606"]
        self.assertIsNotNone(st4.pending)        # AU2604 pending 未被新合约报价成交
        self.assertEqual(st4.position, 0)
        self.assertEqual(st6.count, 2)           # 新合约独立计数（不继承）
        self.assertEqual(st6.xs, [999.0, 999.0])  # identity：X=自身收盘，与旧合约无关

    def test_kalman_state_not_inherited_across_contracts(self):
        eng = Engine(lambda: KalmanX(LocalLevelKalman))
        eng.on_bar(mk(1, 100.0, 100.0, contract="A"))
        eng.on_bar(mk(2, 102.0, 102.0, contract="A"))
        eng.on_bar(mk(1, 500.0, 500.0, contract="B"))  # B 首根：独立初始化 m=C0
        self.assertEqual(eng.states["B"].xs, [500.0])


if __name__ == "__main__":
    unittest.main()
