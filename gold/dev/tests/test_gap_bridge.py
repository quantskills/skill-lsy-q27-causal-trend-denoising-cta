# -*- coding: utf-8 -*-
"""端到端桥接测试：同一缺口输入，基线组/滤波组实际接入 Engine。

合成 120 根触发 pending → 下一根 open 前已知缺口 → 两组均应
GAP_DETECTED/PENDING_BLOCKED、无跨缺口 FILL、缺口消费一次。
未知 known_at → 不启动模拟。"""
import unittest
from datetime import datetime, timedelta
from types import SimpleNamespace

from cta_core.data_adapter import DataAdapter, GapKnowabilityError, GapRecord
from cta_core.engine import Bar, BaselineX, Engine, KalmanX
from cta_core.kalman import LocalLevelKalman

T0 = datetime(2026, 1, 9, 9, 0)


def mk(i, close=100.0, open_=100.0):
    ot = T0 + timedelta(minutes=5 * (i - 1))
    return SimpleNamespace(bar_id=i, contract="AU", open_time=ot.isoformat(),
                           close_time=(ot + timedelta(minutes=5)).isoformat(),
                           open=open_, high=max(open_, close),
                           low=min(open_, close), close=close, gap=None)


def both_groups(bars, gaps):
    out = {}
    for name, factory in (("baseline", BaselineX),
                          ("kalman", lambda: KalmanX(LocalLevelKalman))):
        eng = Engine(factory)
        for b in DataAdapter().engine_bars(bars, gaps):
            eng.on_bar(b)
        out[name] = eng
    return out


class TestBridge(unittest.TestCase):
    def setUp(self):
        self.bars = [mk(i) for i in range(1, 121)]
        self.bars[119] = mk(120, close=105.0)   # 第120根突破 → pending（count=120 达预热）
        b121 = mk(121)
        self.gap = GapRecord(gap_id="g1", contract="AU", gap_type="partial",
                             affected_from=b121.open_time, known_at=b121.open_time,
                             reason="synthetic-known-before-open", source="test")
        self.tail = [b121, mk(122), mk(123)]

    def test_bridge_yields_engine_bars_with_gap_attached(self):
        out = list(DataAdapter().engine_bars(self.bars[:1] + self.tail[:1], [self.gap]))
        self.assertTrue(all(isinstance(b, Bar) for b in out))
        self.assertIsNone(out[0].gap)             # 缺口前
        self.assertEqual(out[1].gap, "partial")   # marker 显式落到 Bar.gap

    def test_pending_blocked_across_known_gap_both_groups(self):
        res = both_groups(self.bars + self.tail, [self.gap])
        for name, eng in res.items():
            kinds = [(e.kind, e.bar_id) for e in eng.events]
            self.assertIn(("GAP_DETECTED", 121), kinds, name)
            self.assertIn(("PENDING_BLOCKED", 121), kinds, name)
            self.assertIn(("INDICATORS_RESET", 121), kinds, name)
            self.assertFalse([e for e in eng.events if e.kind == "FILL"],
                             f"{name}: 跨缺口不得成交")
            st = eng.states["AU"]
            self.assertEqual(len(st.blocked_pending), 1)
            self.assertEqual(st.blocked_pending[0]["signal_bar_id"], 120)
            self.assertTrue(st.risk_blocked)

    def test_gap_consumed_once_no_repeat_reset(self):
        eng = both_groups(self.bars + self.tail, [self.gap])["baseline"]
        resets = [e for e in eng.events if e.kind == "INDICATORS_RESET"]
        gaps = [e for e in eng.events if e.kind == "GAP_DETECTED"]
        self.assertEqual([e.bar_id for e in resets], [121])  # 122/123 不重复 reset
        self.assertEqual([e.bar_id for e in gaps], [121])

    def test_unknown_known_at_no_simulation_start(self):
        bad = GapRecord(gap_id="g9", contract="AU", gap_type="complete",
                        affected_from=self.tail[0].open_time, known_at=None,
                        reason="no reliable time grid", source="audit")
        it = DataAdapter().engine_bars(self.bars[:2], [bad])
        with self.assertRaises(GapKnowabilityError):
            next(iter(it))  # 首个 Bar 产出前即拒绝 → 不启动模拟
        for name, eng in both_groups(self.bars[:2], []).items():
            self.assertEqual(len(eng.events), 0)  # 对照：无缺口时正常接入


if __name__ == "__main__":
    unittest.main()
