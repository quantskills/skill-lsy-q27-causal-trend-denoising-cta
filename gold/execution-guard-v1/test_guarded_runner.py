#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""守卫扩展测试（先写，实现前运行应RED）。
原9场景适配副本：不改 execution-checks/ 原测试，此处带预期表复跑。"""
import math
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
GOLD = os.path.normpath(os.path.join(HERE, ".."))
sys.path.insert(0, os.path.join(GOLD, "backtest"))
sys.path.insert(0, HERE)
from runner import GroupLedger, FeeTable, RuleParams, parse_dt  # noqa: E402
from guarded_runner import GuardedGroupLedger  # noqa: E402

ROWS = [dict(date=d, symbol=c, open_fee=10, close_yesterday_fee=10, close_today_fee=0)
        for d in ("20260106", "20260107") for c in ("A", "B")]


def bar(c, dt, td, o, cl=None):
    return dict(contract=c, datetime=dt, trading_date=td, open=o,
                close=cl if cl is not None else o)


# A: 3根预热100 + 第4根突破101 -> 第5根成交(持仓)；旧pending EXIT 等
BASE = [bar("A.SHF", f"2026-01-06 09:{5+i*5:02}:00", "20260106",
            [100, 100, 100, 100, 101][i], c) for i, c in enumerate([100, 100, 100, 101, 101])]
EXP = {"20260107": {"old": "2026-01-07 09:05", "new": "2026-01-07 09:05:00"}}  # HH:MM与HH:MM:SS同刻
WINDOW = {"A.SHF": ("20260106", "20260106"), "B.SHF": ("20260107", "20260107")}
ROLLS = {"20260107": ("A.SHF", "B.SHF")}


def new_bars(open_new=200.0, cl_new=200.0, dt="2026-01-07 09:05:00", td="20260107"):
    return [bar("B.SHF", dt, td, open_new, cl_new)]


OLD = [bar("A.SHF", "2026-01-07 09:05:00", "20260107", 102, 102)]  # 旧合约首刻bar


class TestGuardRejected(unittest.TestCase):
    """守卫必须拒绝的情形（均要求 ValueError 且信息含 td/合约/时刻/原因）。"""

    def run_guard(self, bars, exp=EXP):
        lg = GuardedGroupLedger("baseline", FeeTable(ROWS), params=RuleParams(2, 3, 1, 3),
                                expected_roll_first_bar=exp)
        with self.assertRaises(ValueError) as cm:
            lg.run(bars, WINDOW, ROLLS)
        return str(cm.exception)

    def test_roll_plan_without_expected_table_rejected(self):
        lg = GuardedGroupLedger("baseline", FeeTable(ROWS), params=RuleParams(2, 3, 1, 3))
        with self.assertRaisesRegex(ValueError, "expected_roll_first_bar"):
            lg.run(BASE + new_bars(), WINDOW, ROLLS)

    def test_expected_table_missing_td_rejected(self):
        msg = self.run_guard(BASE + new_bars(), exp={})
        self.assertIn("20260107", msg)

    def test_new_first_bar_missing(self):
        msg = self.run_guard(BASE + OLD)  # 旧合约在，B无任何bar
        for part in ("20260107", "B.SHF", "09:05", "missing"):
            self.assertIn(part, msg)

    def test_new_first_bar_missing_but_later_bars_no_silent_defer(self):
        bars = BASE + OLD + [bar("B.SHF", "2026-01-07 09:10:00", "20260107", 200, 200),
                             bar("B.SHF", "2026-01-07 09:15:00", "20260107", 200, 200)]
        msg = self.run_guard(bars)
        self.assertIn("missing", msg)  # 不得悄悄延后换月

    def test_both_first_bars_missing(self):
        msg = self.run_guard(BASE)  # 新旧在0107首刻均无bar
        for part in ("20260107", "missing"):
            self.assertIn(part, msg)

    def test_wrong_trading_date_on_first_bar(self):
        bars = BASE + OLD + [bar("B.SHF", "2026-01-07 09:05:00", "20260106", 200, 200)]
        msg = self.run_guard(bars)
        self.assertIn("trading_date", msg)

    def test_duplicate_first_bar(self):
        bars = BASE + OLD + new_bars() + new_bars()
        msg = self.run_guard(bars)
        self.assertIn("duplicate", msg)

    def test_non_finite_open(self):
        bars = BASE + OLD + new_bars(open_new=float("nan"))
        msg = self.run_guard(bars)
        self.assertIn("finite", msg)

    def test_non_positive_open(self):
        bars = BASE + OLD + new_bars(open_new=0.0)
        msg = self.run_guard(bars)
        self.assertIn("positive", msg)

    def test_old_first_bar_missing(self):
        bars = BASE + new_bars()
        bars = [b for b in bars if not (b["contract"] == "A.SHF"
                                        and b["datetime"].startswith("2026-01-07"))]
        # A 无 0107 bar -> 旧合约缺首刻
        msg = self.run_guard(bars)
        self.assertIn("A.SHF", msg)
        self.assertIn("missing", msg)

    def test_old_new_labels_differ_rejected(self):
        exp = {"20260107": {"old": "2026-01-07 09:05:00", "new": "2026-01-07 09:10:00"}}
        msg = self.run_guard(BASE + OLD + new_bars(), exp=exp)
        self.assertIn("differ", msg)

    def test_earlier_bar_than_expected_rejected(self):
        bars = BASE + OLD + [bar("B.SHF", "2026-01-07 09:00:00", "20260107", 199, 199)] \
              + new_bars()
        msg = self.run_guard(bars)
        self.assertIn("earlier bar", msg)

    def test_non_numeric_open_rejected(self):
        bars = BASE + OLD + new_bars()
        bars[-1] = dict(bars[-1], open="bad")
        msg = self.run_guard(bars)
        self.assertIn("numeric", msg)

    def test_failure_preserves_ledger_state(self):
        lg = GuardedGroupLedger("baseline", FeeTable(ROWS), params=RuleParams(2, 3, 1, 3),
                                expected_roll_first_bar=EXP)
        with self.assertRaises(ValueError):
            lg.run(BASE, WINDOW, ROLLS)  # 缺新bar
        # 预检在任何记录/reset之前：run()未开始，账本保持构造后状态
        for attr in ("roll_events", "cancelled", "pending_final", "fills", "entry_events"):
            self.assertIn(getattr(lg, attr, []), ([], None))


class TestGuardAccepted(unittest.TestCase):
    def test_normal_data_accepted(self):
        bars = BASE + [bar("A.SHF", "2026-01-07 09:05:00", "20260107", 102, 102)] + new_bars()
        lg = GuardedGroupLedger("baseline", FeeTable(ROWS), params=RuleParams(2, 3, 1, 3),
                                expected_roll_first_bar=EXP)
        lg.run(bars, WINDOW, ROLLS)
        kinds = [r["leg"] for r in lg.roll_events]
        self.assertEqual(kinds, ["CLOSE_OLD", "OPEN_NEW"])

    def test_hhmm_and_hhmmss_same_instant_accepted(self):
        # EXP 的 old 用 "09:05"、new 用 "09:05:00"，正常数据应通过（同一时刻）
        self.test_normal_data_accepted()

    def test_empty_roll_plan_original_behavior(self):
        b = [bar("A.SHF", f"2026-01-06 09:{5+i*5:02}:00", "20260106", 100,
                 [100, 100, 100, 101, 101][i]) for i in range(5)]
        lg = GuardedGroupLedger("baseline", FeeTable(ROWS), params=RuleParams(2, 3, 1, 3))
        lg.run(b, {"A.SHF": ("20260106", "20260106")}, {})
        self.assertEqual(len([f for f in lg.fills if f["side"] == "OPEN"]), 1)


# ---------- 原9场景适配副本（带预期表；不改 execution-checks 原文件） ----------
from datetime import timedelta  # noqa: E402
from runner import TICK_CNY  # noqa: E402

FEE_TIER = [dict(date=d, symbol=c, open_fee=of, close_yesterday_fee=cy, close_today_fee=ct)
            for d, c, of, cy, ct in [
                ("20260106", "A", 10.0, 10.0, 0.0), ("20260107", "A", 20.0, 20.0, 0.0),
                ("20260106", "B", 10.0, 10.0, 0.0), ("20260107", "B", 10.0, 10.0, 0.0)]]


def guarded(bars, window, rolls=None, rows=None, exp=None):
    lg = GuardedGroupLedger("baseline", FeeTable(rows or FEE_TIER),
                            params=RuleParams(2, 3, 1, 3),
                            expected_roll_first_bar=exp)
    lg.run(bars, window, rolls or {})
    return lg


class TestNineScenariosAdapted(unittest.TestCase):
    def test_s1_cross_session(self):
        bars = [bar("A.SHF", "2026-01-06 09:05:00", "20260106", 100, 100),
                bar("A.SHF", "2026-01-06 09:10:00", "20260106", 100, 100),
                bar("A.SHF", "2026-01-06 09:15:00", "20260106", 100, 100),
                bar("A.SHF", "2026-01-06 15:00:00", "20260106", 100, 101),
                bar("A.SHF", "2026-01-06 21:05:00", "20260107", 103, 103),
                bar("A.SHF", "2026-01-06 21:10:00", "20260107", 103, 103)]
        lg = guarded(bars, {"A.SHF": ("20260106", "20260107")})
        f = lg.fills[0]
        self.assertEqual(f["raw_open"], 103)
        self.assertEqual(f["price"], 103 + 0.02)
        self.assertEqual(f["slip_cny"], TICK_CNY)
        self.assertEqual(parse_dt(f["datetime"]) - parse_dt("2026-01-06 15:00:00"),
                         timedelta(hours=6, minutes=5))

    def test_s2_same_td_cross_midnight_close_today(self):
        bars = [bar("A.SHF", "2026-01-05 21:05:00", "20260106", 100, 100),
                bar("A.SHF", "2026-01-05 21:10:00", "20260106", 100, 100),
                bar("A.SHF", "2026-01-05 21:15:00", "20260106", 100, 100),
                bar("A.SHF", "2026-01-05 21:20:00", "20260106", 100, 101),
                bar("A.SHF", "2026-01-05 21:25:00", "20260106", 101, 101),
                bar("A.SHF", "2026-01-06 00:00:00", "20260106", 101, 101),
                bar("A.SHF", "2026-01-06 00:05:00", "20260106", 101, 100),
                bar("A.SHF", "2026-01-06 00:10:00", "20260106", 100, 100)]
        lg = guarded(bars, {"A.SHF": ("20260106", "20260106")})
        closes = [f for f in lg.fills if f["side"] == "CLOSE"]
        self.assertEqual(closes[0]["close_type"], "close_today")
        self.assertEqual(closes[0]["fee"], 0.0)

    def test_s2_diff_td_close_yesterday(self):
        bars = [bar("A.SHF", "2026-01-06 09:05:00", "20260106", 100, 100),
                bar("A.SHF", "2026-01-06 09:10:00", "20260106", 100, 100),
                bar("A.SHF", "2026-01-06 09:15:00", "20260106", 100, 100),
                bar("A.SHF", "2026-01-06 09:20:00", "20260106", 100, 101),
                bar("A.SHF", "2026-01-06 09:25:00", "20260106", 101, 101),
                bar("A.SHF", "2026-01-06 15:00:00", "20260106", 101, 100),
                bar("A.SHF", "2026-01-06 21:05:00", "20260107", 101, 101)]
        lg = guarded(bars, {"A.SHF": ("20260106", "20260107")})
        closes = [f for f in lg.fills if f["side"] == "CLOSE"]
        self.assertEqual(closes[0]["close_type"], "close_yesterday")
        self.assertEqual(closes[0]["fee"], 20.0)  # fill交易日0107冻表档

    def test_s3_fee_tier(self):
        b1 = [bar("A.SHF", f"2026-01-06 09:{5+i*5:02}:00", "20260106", 100,
                  [100, 100, 100, 101, 101][i]) for i in range(5)]
        b2 = [bar("A.SHF", f"2026-01-07 09:{5+i*5:02}:00", "20260107", 101,
                  [101, 101, 101, 102, 102][i]) for i in range(5)]
        self.assertEqual([f for f in guarded(b1, {"A.SHF": ("20260106", "20260106")}).fills
                          if f["side"] == "OPEN"][0]["fee"], 10.0)
        self.assertEqual([f for f in guarded(b2, {"A.SHF": ("20260107", "20260107")}).fills
                          if f["side"] == "OPEN"][0]["fee"], 20.0)

    def test_s4_old_pending_cancelled_before_roll(self):
        bars = [bar("A.SHF", f"2026-01-06 09:{5+i*5:02}:00", "20260106",
                    [100, 100, 100, 100, 101][i], c)
                for i, c in enumerate([100, 100, 100, 101, 101])]
        bars.append(bar("A.SHF", "2026-01-06 15:00:00", "20260106", 101, 100))
        bars.append(bar("A.SHF", "2026-01-07 09:05:00", "20260107", 102, 102))
        bars.append(bar("B.SHF", "2026-01-07 09:05:00", "20260107", 200, 200))
        bars.append(bar("B.SHF", "2026-01-07 09:10:00", "20260107", 200, 200))
        lg = guarded(bars, WINDOW, ROLLS, rows=ROWS, exp=EXP)
        self.assertEqual(len(lg.cancelled), 1)
        self.assertEqual(parse_dt(lg.cancelled[0]["datetime"]), parse_dt("2026-01-07 09:05:00"))
        self.assertEqual([f for f in lg.fills
                          if f["reason"] == "SIGNAL" and f["side"] == "CLOSE"], [])
        self.assertEqual([r["leg"] for r in lg.roll_events], ["CLOSE_OLD", "OPEN_NEW"])

    def test_s4_old_open_missing_fail_closed(self):
        bars = [bar("A.SHF", f"2026-01-06 09:{5+i*5:02}:00", "20260106",
                    [100, 100, 100, 100, 101][i], c)
                for i, c in enumerate([100, 100, 100, 101, 101])]
        bars.append(bar("B.SHF", "2026-01-07 09:05:00", "20260107", 200, 200))
        lg = GuardedGroupLedger("baseline", FeeTable(ROWS), params=RuleParams(2, 3, 1, 3),
                                expected_roll_first_bar=EXP)
        with self.assertRaisesRegex(ValueError, "old contract.*lacks open|missing"):
            lg.run(bars, WINDOW, ROLLS)

    def test_s4_new_contract_state_isolated(self):
        bars = [bar("A.SHF", f"2026-01-06 09:{5+i*5:02}:00", "20260106", 200, 200)
                for i in range(5)]
        bars += OLD  # 守卫对旧/新首刻都要求存在（与持仓是否迁移无关）
        bars += [bar("B.SHF", "2026-01-07 09:05:00", "20260107", 100, 100),
                 bar("B.SHF", "2026-01-07 09:10:00", "20260107", 100, 100),
                 bar("B.SHF", "2026-01-07 09:15:00", "20260107", 100, 100),
                 bar("B.SHF", "2026-01-07 09:20:00", "20260107", 100, 101),
                 bar("B.SHF", "2026-01-07 09:25:00", "20260107", 101, 101)]
        lg = guarded(bars, WINDOW, ROLLS, rows=ROWS, exp=EXP)
        b_fills = [f for f in lg.fills if f["contract"] == "B.SHF"]
        self.assertEqual(len(b_fills), 1)
        self.assertEqual(b_fills[0]["datetime"], "2026-01-07 09:25:00")
        self.assertEqual(lg.roll_events, [])

    def test_s5_tail_pending_no_fabricated_fill(self):
        bars = [bar("A.SHF", f"2026-01-06 09:{5+i*5:02}:00", "20260106", 100,
                    [100, 100, 100, 101][i]) for i in range(4)]
        lg = guarded(bars, {"A.SHF": ("20260106", "20260106")})
        self.assertEqual(len(lg.fills), 0)
        self.assertEqual(len(lg.pending_final), 1)

    def test_missing_new_first_bar_now_fail_closed(self):
        """新class下观察者探针场景转绿：缺新首bar必须显式拒绝。"""
        bars = BASE + [bar("A.SHF", "2026-01-07 09:05:00", "20260107", 102, 103)]
        lg = GuardedGroupLedger("baseline", FeeTable(ROWS), params=RuleParams(2, 3, 1, 3),
                                expected_roll_first_bar=EXP)
        with self.assertRaises(ValueError):
            lg.run(bars, WINDOW, ROLLS)


if __name__ == "__main__":
    unittest.main(verbosity=2)
