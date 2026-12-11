#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""旧class静默缺陷重现（需求断言失败，保留为真实RED；观察者探针同fixture）。
本文件刻意保持RED：旧GroupLedger在缺新合约首bar时不报错、旧仓残留。
守卫落地后，本RED由 test_missing_new_first_bar_now_fail_closed（GREEN）对照。"""
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
GOLD = os.path.normpath(os.path.join(HERE, ".."))
sys.path.insert(0, os.path.join(GOLD, "backtest"))
from runner import GroupLedger, FeeTable, RuleParams  # noqa: E402

ROWS = [dict(date=d, symbol=c, open_fee=10, close_yesterday_fee=10, close_today_fee=0)
        for d in ("20260106", "20260107") for c in ("A", "B")]


def bar(c, dt, td, o, cl=None):
    return dict(contract=c, datetime=dt, trading_date=td, open=o,
                close=cl if cl is not None else o)


class TestOldClassSilentDefect(unittest.TestCase):
    def test_old_class_missing_new_bar_silent_RED(self):
        bars = [bar("A.SHF", f"2026-01-06 09:{5+i*5:02}:00", "20260106",
                    [100, 100, 100, 100, 101][i], c)
                for i, c in enumerate([100, 100, 100, 101, 101])]
        bars.append(bar("A.SHF", "2026-01-07 09:05:00", "20260107", 102, 103))
        lg = GroupLedger("baseline", FeeTable(ROWS), params=RuleParams(2, 3, 1, 3))
        with self.assertRaises(Exception):  # 需求：必须显式拒绝
            lg.run(bars, {"A.SHF": ("20260106", "20260106"),
                          "B.SHF": ("20260107", "20260107")},
                   {"20260107": ("A.SHF", "B.SHF")})
        # 执行到这里说明未抛错 -> 需求断言失败（RED）；下方断言展示残留事实
        self.assertEqual(lg.roll_events, [])           # 实际：换月未发生
        self.assertEqual(lg.states["A.SHF"]["pos"], 1)  # 实际：旧仓残留


if __name__ == "__main__":
    unittest.main(verbosity=2)
