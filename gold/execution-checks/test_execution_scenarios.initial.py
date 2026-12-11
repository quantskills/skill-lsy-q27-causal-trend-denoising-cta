#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""执行场景合成核验：复用冻结 GroupLedger（不改实现），每例手算预期。
S4缺新合约首bar的FAIL由观察者探针权威记录（expectedFailure 防回归转绿冒充通过）。"""
import os
import sys
import unittest
from datetime import timedelta

HERE = os.path.dirname(os.path.abspath(__file__))
GOLD = os.path.normpath(os.path.join(HERE, ".."))
sys.path.insert(0, os.path.join(GOLD, "backtest"))
from runner import GroupLedger, FeeTable, RuleParams, TICK_CNY  # noqa: E402

FEE_ROWS = [dict(date=d, symbol=c, open_fee=of, close_yesterday_fee=cy, close_today_fee=ct)
            for d, c, of, cy, ct in [
                ("20260106", "A", 10.0, 10.0, 0.0),
                ("20260107", "A", 20.0, 20.0, 0.0),   # S3档位变化：0107起 10->20
                ("20260106", "B", 10.0, 10.0, 0.0),
                ("20260107", "B", 10.0, 10.0, 0.0)]]


def bar(c, dt, td, o, cl=None):
    return dict(contract=c, datetime=dt, trading_date=td, open=o, close=cl if cl is not None else o)


class TestS1NextTradable(unittest.TestCase):
    def test_cross_session_gap_next_tradable(self):
        """日盘15:00收盘信号 -> 下一交易日夜盘21:05开盘成交（间隔6h5m，非自然5min）。"""
        # A.SHF 0106 日盘末根 15:00 收 100；0107 夜盘首根(自然 2026-01-06 21:05)开 101
        bars = [bar("A.SHF", "2026-01-06 09:05:00", "20260106", 100, 100),
                bar("A.SHF", "2026-01-06 09:10:00", "20260106", 100, 100),
                bar("A.SHF", "2026-01-06 09:15:00", "20260106", 100, 100),
                bar("A.SHF", "2026-01-06 15:00:00", "20260106", 100, 101),
                bar("A.SHF", "2026-01-06 21:05:00", "20260107", 101, 101),
                bar("A.SHF", "2026-01-06 21:10:00", "20260107", 101, 101)]
        lg = GroupLedger("t", FeeTable(FEE_ROWS), params=RuleParams(2, 3, 1, 3))
        lg.run(bars, {"A.SHF": ("20260106", "20260107")}, {})
        # 信号在 15:00（close=100 <= 上限B=100 且 >= L），fill 必须在 21:05 而非任何更早/更晚bar
        self.assertEqual(len(lg.fills), 1)
        f = lg.fills[0]
        self.assertEqual(f["datetime"], "2026-01-06 21:05:00")
        self.assertEqual(f["raw_open"], 101)                    # raw_open，非信号价100
        self.assertEqual(f["price"], 101 + 0.02)                # 买开 +1tick
        self.assertEqual(f["slip_cny"], TICK_CNY)
        gap = timedelta(hours=6, minutes=5)                     # 休市间隔，非5min
        from runner import parse_dt
        self.assertEqual(parse_dt(f["datetime"]) - parse_dt("2026-01-06 15:00:00"), gap)


class TestS2TradingDateSemantics(unittest.TestCase):
    def _run(self, bars, window):
        lg = GroupLedger("t", FeeTable(FEE_ROWS), params=RuleParams(2, 3, 1, 3))
        lg.run(bars, window, {})
        return lg

    def test_same_td_cross_midnight_is_close_today(self):
        """同交易日(0106)跨午夜：entry 21:10(自然2026-01-05) exit 00:05(自然2026-01-06)。
        自然日期已变但 trading_date 相同 -> 平今，费=0。"""
        bars = [bar("A.SHF", "2026-01-05 21:05:00", "20260106", 100, 100),
                bar("A.SHF", "2026-01-05 21:10:00", "20260106", 100, 100),
                bar("A.SHF", "2026-01-05 21:15:00", "20260106", 100, 100),
                bar("A.SHF", "2026-01-05 21:20:00", "20260106", 100, 101),
                bar("A.SHF", "2026-01-05 21:25:00", "20260106", 101, 101),
                bar("A.SHF", "2026-01-06 00:00:00", "20260106", 101, 101),
                bar("A.SHF", "2026-01-06 00:05:00", "20260106", 101, 100),
                bar("A.SHF", "2026-01-06 00:10:00", "20260106", 100, 100)]
        lg = self._run(bars, {"A.SHF": ("20260106", "20260106")})
        closes = [f for f in lg.fills if f["side"] == "CLOSE"]
        self.assertEqual(len(closes), 1)
        self.assertEqual(closes[0]["close_type"], "close_today")
        self.assertEqual(closes[0]["fee"], 0.0)
        t = lg.trades[0]
        self.assertEqual(t["entry_trading_date"], "20260106")
        self.assertEqual(t["exit_trading_date"], "20260106")
        self.assertNotEqual(t["entry_bar"][:10], t["exit_bar"][:10])  # 自然日不同

    def test_diff_td_adjacent_natural_is_close_yesterday(self):
        """跨交易日：exit fill 在 0107 夜盘首根(自然2026-01-06 21:05)，与 entry 自然日相邻
        但 trading_date 不同 -> 平昨，费=冻表close_yesterday>0（0106档10元）。"""
        bars = [bar("A.SHF", "2026-01-06 09:05:00", "20260106", 100, 100),
                bar("A.SHF", "2026-01-06 09:10:00", "20260106", 100, 100),
                bar("A.SHF", "2026-01-06 09:15:00", "20260106", 100, 100),
                bar("A.SHF", "2026-01-06 09:20:00", "20260106", 100, 101),
                bar("A.SHF", "2026-01-06 09:25:00", "20260106", 101, 101),
                bar("A.SHF", "2026-01-06 15:00:00", "20260106", 101, 100),
                bar("A.SHF", "2026-01-06 21:05:00", "20260107", 101, 101)]
        lg = self._run(bars, {"A.SHF": ("20260106", "20260107")})
        closes = [f for f in lg.fills if f["side"] == "CLOSE"]
        self.assertEqual(len(closes), 1)
        self.assertEqual(closes[0]["close_type"], "close_yesterday")
        self.assertEqual(closes[0]["fee"], 10.0)
        self.assertEqual(closes[0]["trading_date"], "20260107")


class TestS3FrozenFeeTier(unittest.TestCase):
    def test_fee_tier_change_by_date(self):
        """同一合约 A：0106 开仓费10，0107 冻表档位变20；各按其开仓交易日取值。"""
        bars = [bar("A.SHF", "2026-01-06 09:05:00", "20260106", 100, 100),
                bar("A.SHF", "2026-01-06 09:10:00", "20260106", 100, 100),
                bar("A.SHF", "2026-01-06 09:15:00", "20260106", 100, 100),
                bar("A.SHF", "2026-01-07 09:05:00", "20260107", 101, 101),
                bar("A.SHF", "2026-01-07 09:10:00", "20260107", 101, 101)]
        # 模拟两段独立持仓：第一天开平一轮、第二天再开一轮
        lg = GroupLedger("t", FeeTable(FEE_ROWS), params=RuleParams(2, 3, 1, 3))
        lg.run(bars[:3], {"A.SHF": ("20260106", "20260106")}, {})
        lg2 = GroupLedger("t", FeeTable(FEE_ROWS), params=RuleParams(2, 3, 1, 3))
        lg2.run(bars[3:], {"A.SHF": ("20260107", "20260107")}, {})
        o1 = [f for f in lg.fills if f["side"] == "OPEN"]
        o2 = [f for f in lg2.fills if f["side"] == "OPEN"]
        self.assertEqual(o1[0]["fee"], 10.0)
        self.assertEqual(o2[0]["fee"], 20.0)  # 档位变化生效


class TestS4MissingNewQuoteDefect(unittest.TestCase):
    @unittest.expectedFailure  # 已知缺陷：修正 runner 后移除本装饰器并转为正式断言
    def test_missing_new_contract_first_bar_fail_closed(self):
        """观察者权威探针(observer-missing-new-probe.json)记录的FAIL：
        旧合约有持仓、换月日新合约无任何bar时，run静默返回、旧仓残留。
        期望：显式报错。本测试当前必然失败（expectedFailure 如实呈现，不冒充通过）。"""
        rows = [dict(date=d, symbol=c, open_fee=10, close_yesterday_fee=10, close_today_fee=0)
                for d in ("20260106", "20260107") for c in ("A", "B")]
        bars = [bar("A.SHF", f"2026-01-06 09:{5+i*5:02}:00", "20260106",
                    [100, 100, 100, 100, 101][i], c)
                for i, c in enumerate([100, 100, 100, 101, 102])]
        bars.append(bar("A.SHF", "2026-01-07 09:05:00", "20260107", 102, 103))
        lg = GroupLedger("t", FeeTable(rows), params=RuleParams(2, 3, 1, 3))
        with self.assertRaises(Exception):
            lg.run(bars, {"A.SHF": ("20260106", "20260106"),
                          "B.SHF": ("20260107", "20260107")}, {"20260107": ("A.SHF", "B.SHF")})


class TestS5UnfilledTail(unittest.TestCase):
    def test_last_bar_signal_pending_no_fabricated_fill(self):
        """末根bar的ENTER信号：无下一bar则不构造成交，pending如实保留。"""
        bars = [bar("A.SHF", "2026-01-06 09:05:00", "20260106", 100, 100),
                bar("A.SHF", "2026-01-06 09:10:00", "20260106", 100, 100),
                bar("A.SHF", "2026-01-06 09:15:00", "20260106", 100, 100),
                bar("A.SHF", "2026-01-06 09:20:00", "20260106", 100, 101),
                bar("A.SHF", "2026-01-06 09:25:00", "20260106", 101, 101),
                bar("A.SHF", "2026-01-06 09:30:00", "20260106", 101, 102)]
        lg = GroupLedger("t", FeeTable(FEE_ROWS), params=RuleParams(2, 3, 1, 3))
        lg.run(bars, {"A.SHF": ("20260106", "20260106")}, {})
        opens = [f for f in lg.fills if f["side"] == "OPEN"]
        self.assertEqual(len(opens), 1)          # 只有第一处信号有下一bar
        self.assertEqual(len(lg.pending_final), 1)
        self.assertEqual(len(lg.fills), 1)       # 未虚构第二笔fill


if __name__ == "__main__":
    unittest.main(verbosity=2)
