# -*- coding: utf-8 -*-
"""数据适配器测试：有界前缀、原始OHLC、open=close-5min、缺口id/适用/消费一次/可知时刻/时区。"""
import unittest
from datetime import datetime, timedelta

from cta_core.data_adapter import (DataAdapter, GapKnowabilityError, GapRecord)
from cta_core.kalman import LocalLevelKalman

DATA = "../data/clean/contract-AU2604.csv"
CUTOFF = "2026-04-30 23:59:59"


def rec(gid="g1", known_at="2026-01-12T09:00:00", affected_from="2026-01-12T09:01:00",
        gap_type="partial", contract="AU2604.SHF"):
    return GapRecord(gap_id=gid, contract=contract, gap_type=gap_type,
                     affected_from=affected_from, known_at=known_at,
                     reason="smoke", source="test")


class TestLoadPrefix(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.adapter = DataAdapter()
        cls.bars = cls.adapter.load_prefix(DATA, max_bars=240, cutoff=CUTOFF)

    def test_bounded_prefix_and_raw_ohlc(self):
        self.assertEqual(len(self.bars), 240)
        self.assertTrue(all(b.close_time <= CUTOFF for b in self.bars))
        with open(DATA, newline="") as f:
            import csv as _csv
            first = next(_csv.DictReader(f))
        b0 = self.bars[0]
        self.assertEqual((b0.contract, b0.open, b0.close),
                         (first["symbol"], float(first["open"]), float(first["close"])))
        self.assertEqual([b.bar_id for b in self.bars], list(range(1, 241)))

    def test_open_time_is_close_label_minus_5min(self):
        for b in self.bars[:50]:
            ct = datetime.fromisoformat(b.close_time)
            self.assertEqual(ct - datetime.fromisoformat(b.open_time), timedelta(minutes=5))


class TestGapSemantics(unittest.TestCase):
    def setUp(self):
        self.adapter = DataAdapter()
        self.bars = self.adapter.load_prefix(DATA, max_bars=10, cutoff=CUTOFF)

    def test_unique_gap_id_required(self):
        a, b = rec("g1"), rec("g1")
        with self.assertRaises(ValueError):
            list(self.adapter.build_engine_feed(self.bars[:2], [a, b]))

    def test_consumed_once_at_recovery_first_bar(self):
        # affected_from = 第3根 open_time：仅该根附着缺口，后续根不再重复 reset
        r = rec(known_at=self.bars[2].open_time, affected_from=self.bars[2].open_time)
        feed = list(self.adapter.build_engine_feed(self.bars[:6], [r]))
        markers = [g for _, g in feed]
        self.assertEqual(markers, [None, None, "partial", None, None, None])

    def test_late_known_only_from_first_knowable_open_no_rewrite(self):
        # known_at 晚于前3根：前3根输出与无缺口时完全一致（不重写更早 Bar）
        base = [(b.bar_id, g) for b, g in self.adapter.build_engine_feed(self.bars[:3], [])]
        r = rec(known_at=self.bars[5].open_time, affected_from=self.bars[5].open_time)
        late = [(b.bar_id, g) for b, g in self.adapter.build_engine_feed(self.bars[:3], [r])]
        self.assertEqual(base, late)
        feed = list(self.adapter.build_engine_feed(self.bars[:6], [r]))
        self.assertEqual([g for _, g in feed][:5], [None] * 5)

    def test_unknown_known_at_fail_closed_and_never_known(self):
        r = GapRecord(gap_id="g9", contract="AU2604.SHF", gap_type="complete",
                      affected_from=self.bars[0].open_time, known_at=None,
                      reason="no reliable time grid", source="audit")
        with self.assertRaises(GapKnowabilityError):
            list(self.adapter.build_engine_feed(self.bars[:2], [r]))
        self.assertFalse(self.adapter.is_known(r))  # None 不代表已知

    def test_timezone_consistency(self):
        aware = rec(known_at="2026-01-12T09:00:00+08:00")
        with self.assertRaises(ValueError):  # naive bars + aware known_at 混用 → 拒绝
            list(self.adapter.build_engine_feed(self.bars[:2], [aware]))
        ok_aware = rec(known_at="2026-01-12T09:00:00+08:00",
                       affected_from="2026-01-12T09:01:00+08:00")
        self.assertTrue(self.adapter.timezones_consistent(  # 双 aware +08:00 一致
            "2026-01-12T09:00:00+08:00", "2026-01-12T09:01:00+08:00"))
        with self.assertRaises(ValueError):
            self.adapter.timezones_consistent("2026-01-12T09:00:00+09:00",
                                              "2026-01-12T09:01:00+08:00")

    def test_contract_mismatch_never_applies(self):
        r = rec(contract="AU2606.SHF", known_at=self.bars[0].open_time,
                affected_from=self.bars[0].open_time)
        feed = list(self.adapter.build_engine_feed(self.bars[:2], [r]))
        self.assertEqual([g for _, g in feed], [None, None])


class TestAuditSideTable(unittest.TestCase):
    def test_audit_side_table_is_offline_only(self):
        ad = DataAdapter()
        tbl = ad.audit_side_table("../reports/active-coverage-audit.csv")
        self.assertTrue(len(tbl) > 0)
        for row in tbl:
            self.assertIn("post_hoc_only", row["source"])
            self.assertIsNone(row["known_at"])  # 审计标签恒无可知时刻
        gap_like = [r for r in tbl if r["gap_type"] in ("complete", "partial")]
        not_gap = [r for r in tbl if r["gap_type"] == "not_a_source_gap"]
        self.assertTrue(gap_like and not_gap)  # 侧表同时含源缺口行与非法定时段行
        recs = [GapRecord(gap_id=r["gap_id"], contract=r["contract"], gap_type=r["gap_type"],
                          affected_from=r["affected_from"], known_at=r["known_at"],
                          reason=r["reason"], source=r["source"]) for r in gap_like]
        with self.assertRaises(GapKnowabilityError):
            list(ad.build_engine_feed(
                ad.load_prefix(DATA, max_bars=5, cutoff=CUTOFF), recs))
        self.assertTrue(all(r["known_at"] is None for r in not_gap))  # 非法定时段行同样永不可知


class TestAdapterKalmanSmoke(unittest.TestCase):
    def test_real_prefix_kalman_via_adapter(self):
        bars = DataAdapter().load_prefix(DATA, max_bars=240, cutoff=CUTOFF)
        k = LocalLevelKalman()
        xs = [k.step(b.close)[0] for b in bars]
        self.assertEqual(len(xs), 240)
        self.assertAlmostEqual(xs[0], bars[0].close, places=12)


if __name__ == "__main__":
    unittest.main()
