# -*- coding: utf-8 -*-
"""批次5a（审阅红测）：risk_blocked 必须阻止新信号/成交；blocked_pending 保留审计。"""
import unittest
from datetime import datetime, timedelta

from cta_core.engine import Bar, BaselineX, Engine
from cta_core.rules import RuleParams

P = RuleParams()
T0 = datetime(2026, 1, 9, 21, 5)


def mk(i, o=100.0, c=100.0, contract="AU", gap=None):
    ot = T0 + timedelta(minutes=5 * (i - 1))
    ct = ot + timedelta(minutes=5)
    return Bar(bar_id=i, contract=contract, open_time=ot.isoformat(),
               close_time=ct.isoformat(), open=o, close=c, gap=gap)


class TestRiskBlockSuppressesTrading(unittest.TestCase):
    def test_position_carried_over_gap_no_new_signal_or_fill(self):
        eng = Engine(lambda: BaselineX())
        for i in range(1, 120):
            eng.on_bar(mk(i))
        eng.on_bar(mk(120, 100.0, 105.0))   # ENTER_LONG 信号
        eng.on_bar(mk(121, 100.5, 100.5))   # 成交 → LONG
        eng.on_bar(mk(122, 99.0, 104.0, gap="complete"))
        st = eng.states["AU"]
        self.assertTrue(st.risk_blocked)
        n_sig = len([e for e in eng.events if e.kind == "SIGNAL"])
        n_fill = len([e for e in eng.events if e.kind == "FILL"])
        for i in range(123, 123 + 130):     # 重预热 >=120 根
            eng.on_bar(mk(i, 100.0, 100.0))
        # 再喂 10 根下跌触发 10 通道退出 + 后继 open
        for j in range(253, 263):
            eng.on_bar(mk(j, 100.0, 90.0))
        eng.on_bar(mk(263, 89.5, 89.5))
        self.assertEqual(st.position, 1)    # 持仓保留
        self.assertEqual(len([e for e in eng.events if e.kind == "SIGNAL"]), n_sig)
        self.assertEqual(len([e for e in eng.events if e.kind == "FILL"]), n_fill)

    def test_flat_pending_preserved_as_blocked_audit(self):
        eng = Engine(lambda: BaselineX())
        for i in range(1, 120):
            eng.on_bar(mk(i))
        eng.on_bar(mk(120, 100.0, 105.0))           # pending，未成交
        eng.on_bar(mk(121, 100.5, 100.5, gap="partial"))
        st = eng.states["AU"]
        self.assertEqual(len(st.blocked_pending), 1)  # 转入 blocked 审计对象
        self.assertEqual(st.blocked_pending[0]["signal_bar_id"], 120)
        for i in range(122, 252):                    # 预热完成也不恢复该 pending
            eng.on_bar(mk(i, 100.0, 100.0))
        self.assertEqual(len([e for e in eng.events if e.kind == "FILL"]), 0)
        self.assertEqual(len(st.blocked_pending), 1)

    def test_pending_gap_retains_risk_block_after_rewarm(self):
        """观察者回归：flat+pending 跨缺口 → risk_blocked=True；
        130根预热 + 新突破 + 后继 open 仍无 SIGNAL/FILL（保守开发边界，本轮不实现恢复）。"""
        eng = Engine(lambda: BaselineX())
        for i in range(1, 120):
            eng.on_bar(mk(i))
        eng.on_bar(mk(120, 100.0, 105.0))           # pending，未成交（flat）
        eng.on_bar(mk(121, 100.5, 100.5, gap="complete"))
        st = eng.states["AU"]
        self.assertTrue(st.risk_blocked)            # 有未核验订单也须显式阻断
        n = len(eng.events)
        for i in range(122, 252):                    # 重预热 130 根
            eng.on_bar(mk(i, 100.0, 100.0))
        eng.on_bar(mk(252, 100.0, 105.0))           # 新突破
        eng.on_bar(mk(253, 100.5, 100.5))           # 后继 open
        self.assertFalse([e for e in eng.events[n:] if e.kind in ("FILL", "SIGNAL")])
        self.assertEqual(st.position, 0)
        self.assertTrue(st.risk_blocked)            # 不因预热自动解除


if __name__ == "__main__":
    unittest.main()
