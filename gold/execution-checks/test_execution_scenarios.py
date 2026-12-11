#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""执行场景合成核验：复用冻结 GroupLedger（不改实现），每例手算预期。
命名用 "baseline"（其他名称走 Kalman 路径，raw 手算不适用）。
最小入场序列（观察者探针有效形态）：3根预热收盘 100 + 第4根突破收盘 101
-> 第5根开盘成交。S4缺新合约首bar的FAIL由观察者探针权威记录，本套件不转绿。
初稿留存 test_execution_scenarios.initial.py。"""
import os
import sys
import unittest
from datetime import timedelta

HERE = os.path.dirname(os.path.abspath(__file__))
GOLD = os.path.normpath(os.path.join(HERE, ".."))
sys.path.insert(0, os.path.join(GOLD, "backtest"))
from runner import GroupLedger, FeeTable, RuleParams, TICK_CNY, parse_dt  # noqa: E402

FEE_ROWS = [dict(date=d, symbol=c, open_fee=of, close_yesterday_fee=cy, close_today_fee=ct)
            for d, c, of, cy, ct in [
                ("20260106", "A", 10.0, 10.0, 0.0),
                ("20260107", "A", 20.0, 20.0, 0.0),   # S3档位变化：0107起 10->20
                ("20260106", "B", 10.0, 10.0, 0.0),
                ("20260107", "B", 10.0, 10.0, 0.0)]]


ROWS_AB = [dict(date=d, symbol=c, open_fee=10, close_yesterday_fee=10, close_today_fee=0)
           for d in ("20260106", "20260107") for c in ("A", "B")]


def bar(c, dt, td, o, cl=None):
    return dict(contract=c, datetime=dt, trading_date=td, open=o, close=cl if cl is not None else o)


def run(bars, window, rolls=None):
    lg = GroupLedger("baseline", FeeTable(FEE_ROWS), params=RuleParams(2, 3, 1, 3))
    lg.run(bars, window, rolls or {})
    return lg


class TestS1NextTradable(unittest.TestCase):
    def test_cross_session_gap_next_tradable(self):
        """日盘15:00突破信号 -> 下一交易日夜盘21:05开盘成交（间隔6h5m，非自然5min）。"""
        bars = [bar("A.SHF", "2026-01-06 09:05:00", "20260106", 100, 100),
                bar("A.SHF", "2026-01-06 09:10:00", "20260106", 100, 100),
                bar("A.SHF", "2026-01-06 09:15:00", "20260106", 100, 100),
                bar("A.SHF", "2026-01-06 15:00:00", "20260106", 100, 101),
                bar("A.SHF", "2026-01-06 21:05:00", "20260107", 103, 103),
                bar("A.SHF", "2026-01-06 21:10:00", "20260107", 103, 103)]
        lg = run(bars, {"A.SHF": ("20260106", "20260107")})
        self.assertEqual(len(lg.fills), 1)
        f = lg.fills[0]
        self.assertEqual(f["datetime"], "2026-01-06 21:05:00")
        self.assertEqual(f["raw_open"], 103)              # raw_open，非信号收盘101
        self.assertEqual(f["price"], 103 + 0.02)          # 买开 +1tick
        self.assertEqual(f["slip_cny"], TICK_CNY)
        self.assertEqual(parse_dt(f["datetime"]) - parse_dt("2026-01-06 15:00:00"),
                         timedelta(hours=6, minutes=5))


class TestS2TradingDateSemantics(unittest.TestCase):
    def test_same_td_cross_midnight_is_close_today(self):
        """同交易日(0106)跨午夜：entry 21:25(自然01-05) exit 00:10(自然01-06)。
        trading_date 相同 -> 平今，费=0。"""
        bars = [bar("A.SHF", "2026-01-05 21:05:00", "20260106", 100, 100),
                bar("A.SHF", "2026-01-05 21:10:00", "20260106", 100, 100),
                bar("A.SHF", "2026-01-05 21:15:00", "20260106", 100, 100),
                bar("A.SHF", "2026-01-05 21:20:00", "20260106", 100, 101),
                bar("A.SHF", "2026-01-05 21:25:00", "20260106", 101, 101),
                bar("A.SHF", "2026-01-06 00:00:00", "20260106", 101, 101),
                bar("A.SHF", "2026-01-06 00:05:00", "20260106", 101, 100),
                bar("A.SHF", "2026-01-06 00:10:00", "20260106", 100, 100)]
        lg = run(bars, {"A.SHF": ("20260106", "20260106")})
        closes = [f for f in lg.fills if f["side"] == "CLOSE"]
        self.assertEqual(len(closes), 1)
        self.assertEqual(closes[0]["close_type"], "close_today")
        self.assertEqual(closes[0]["fee"], 0.0)
        t = lg.trades_closed[0]
        self.assertEqual(t.entry_trading_date, "20260106")
        self.assertEqual(t.exit_trading_date, "20260106")
        self.assertNotEqual(t.entry_bar[:10], t.exit_bar[:10])  # 自然日不同

    def test_diff_td_adjacent_natural_is_close_yesterday(self):
        """跨交易日：exit fill 在 0107 夜盘首根(自然2026-01-06 21:05)，与 entry 自然日
        相邻但 trading_date 不同 -> 平昨，费=0107冻表档 20 元（非0106的10元）。"""
        bars = [bar("A.SHF", "2026-01-06 09:05:00", "20260106", 100, 100),
                bar("A.SHF", "2026-01-06 09:10:00", "20260106", 100, 100),
                bar("A.SHF", "2026-01-06 09:15:00", "20260106", 100, 100),
                bar("A.SHF", "2026-01-06 09:20:00", "20260106", 100, 101),
                bar("A.SHF", "2026-01-06 09:25:00", "20260106", 101, 101),
                bar("A.SHF", "2026-01-06 15:00:00", "20260106", 101, 100),
                bar("A.SHF", "2026-01-06 21:05:00", "20260107", 101, 101)]
        lg = run(bars, {"A.SHF": ("20260106", "20260107")})
        closes = [f for f in lg.fills if f["side"] == "CLOSE"]
        self.assertEqual(len(closes), 1)
        self.assertEqual(closes[0]["close_type"], "close_yesterday")
        self.assertEqual(closes[0]["fee"], 20.0)  # 按 fill 的交易日 0107 冻表档
        self.assertEqual(closes[0]["trading_date"], "20260107")


class TestS3FrozenFeeTier(unittest.TestCase):
    def test_fee_tier_change_by_date(self):
        """A 合约：0106 开仓费10，0107 冻表档变20；各按其开仓交易日取值。"""
        b1 = [bar("A.SHF", f"2026-01-06 09:{5+i*5:02}:00", "20260106", 100,
                  [100, 100, 100, 101, 101][i]) for i in range(5)]
        b2 = [bar("A.SHF", f"2026-01-07 09:{5+i*5:02}:00", "20260107", 101,
                  [101, 101, 101, 102, 102][i]) for i in range(5)]
        lg1 = run(b1, {"A.SHF": ("20260106", "20260106")})
        lg2 = run(b2, {"A.SHF": ("20260107", "20260107")})
        self.assertEqual([f for f in lg1.fills if f["side"] == "OPEN"][0]["fee"], 10.0)
        self.assertEqual([f for f in lg2.fills if f["side"] == "OPEN"][0]["fee"], 20.0)


class TestS4Roll(unittest.TestCase):
    def test_old_pending_cancelled_before_roll(self):
        """换月时旧pending先取消、旧仓平完才新开（两腿同刻、先平后开）。"""
        rows = [dict(date=d, symbol=c, open_fee=10, close_yesterday_fee=10, close_today_fee=0)
                for d in ("20260106", "20260107") for c in ("A", "B")]
        bars = [bar("A.SHF", f"2026-01-06 09:{5+i*5:02}:00", "20260106",
                    [100, 100, 100, 100, 101][i], c)
                for i, c in enumerate([100, 100, 100, 101, 101])]
        bars.append(bar("A.SHF", "2026-01-06 15:00:00", "20260106", 101, 100))  # 收100触发EXIT_LONG
        bars.append(bar("A.SHF", "2026-01-07 09:05:00", "20260107", 102, 102))  # 旧合约roll必需开盘价
        bars.append(bar("B.SHF", "2026-01-07 09:05:00", "20260107", 200, 200))
        bars.append(bar("B.SHF", "2026-01-07 09:10:00", "20260107", 200, 200))
        lg = GroupLedger("baseline", FeeTable(rows), params=RuleParams(2, 3, 1, 3))
        lg.run(bars, {"A.SHF": ("20260106", "20260106"), "B.SHF": ("20260107", "20260107")},
               {"20260107": ("A.SHF", "B.SHF")})
        canc = lg.cancelled
        self.assertEqual(len(canc), 1)
        self.assertEqual(parse_dt(canc[0]["datetime"]), parse_dt("2026-01-07 09:05:00"))  # 换月时刻
        self.assertEqual(parse_dt(canc[0].get("signal_bar", canc[0].get("dt", ""))),
                         parse_dt("2026-01-06 15:00:00"))  # 信号源
        sig_close_fills = [f for f in lg.fills if f["reason"] == "SIGNAL" and f["side"] == "CLOSE"]
        self.assertEqual(sig_close_fills, [])                          # 旧SIGNAL平仓未执行
        kinds = [r["leg"] for r in lg.roll_events]
        self.assertEqual(kinds, ["CLOSE_OLD", "OPEN_NEW"])             # 先平后开
        self.assertEqual(lg.fills[-2]["side"], "CLOSE")
        self.assertEqual(lg.fills[-1]["side"], "OPEN")

    def test_roll_old_open_missing_fails(self):
        """缺旧合约生效日开盘价：fail-closed（已固化于既有25测试，此处独立复验）。"""
        rows = [dict(date=d, symbol=c, open_fee=10, close_yesterday_fee=10, close_today_fee=0)
                for d in ("20260106", "20260107") for c in ("A", "B")]
        bars = [bar("A.SHF", f"2026-01-06 09:{5+i*5:02}:00", "20260106",
                    [100, 100, 100, 100, 101][i], c)
                for i, c in enumerate([100, 100, 100, 101, 101])]
        bars.append(bar("B.SHF", "2026-01-07 09:05:00", "20260107", 200, 200))
        lg = GroupLedger("baseline", FeeTable(rows), params=RuleParams(2, 3, 1, 3))
        with self.assertRaisesRegex(ValueError, "old contract.*lacks open"):
            lg.run(bars, {"A.SHF": ("20260106", "20260106"),
                          "B.SHF": ("20260107", "20260107")},
                   {"20260107": ("A.SHF", "B.SHF")})

    def test_new_contract_state_isolated(self):
        """新合约自有历史状态：A 全程200无突破（空仓、不迁仓、无需旧报价）；
        B 前三根100预热、第4根收101触发突破、第5根成交。若 B 混入 A 的200历史，
        101 不触发突破 -> b_fills=0 本例即失败。仅证明 per-contract 序列隔离，
        不夸大为滤波PIT证明。"""
        bars = [bar("A.SHF", f"2026-01-06 09:{5+i*5:02}:00", "20260106", 200, 200)
                for i in range(5)]
        bars += [bar("B.SHF", "2026-01-07 09:05:00", "20260107", 100, 100),
                 bar("B.SHF", "2026-01-07 09:10:00", "20260107", 100, 100),
                 bar("B.SHF", "2026-01-07 09:15:00", "20260107", 100, 100),
                 bar("B.SHF", "2026-01-07 09:20:00", "20260107", 100, 101),
                 bar("B.SHF", "2026-01-07 09:25:00", "20260107", 101, 101)]
        lg = GroupLedger("baseline", FeeTable(ROWS_AB), params=RuleParams(2, 3, 1, 3))
        lg.run(bars, {"A.SHF": ("20260106", "20260106"),
                      "B.SHF": ("20260107", "20260107")}, {"20260107": ("A.SHF", "B.SHF")})
        b_fills = [f for f in lg.fills if f["contract"] == "B.SHF"]
        self.assertEqual(len(b_fills), 1)
        self.assertEqual(b_fills[0]["datetime"], "2026-01-07 09:25:00")  # B 自身突破生效
        self.assertEqual(lg.roll_events, [])  # A 空仓：无迁移

    def test_missing_new_contract_first_bar_fail_closed(self):
        """已知缺陷（观察者权威探针 FAIL）：缺新合约首bar时 run 静默、旧仓残留。
        需求未满足=FAIL；本测试保持真实失败，不以 expectedFailure 转绿冒充通过。
        修正 runner 后本测试转 PASS。"""
        rows = [dict(date=d, symbol=c, open_fee=10, close_yesterday_fee=10, close_today_fee=0)
                for d in ("20260106", "20260107") for c in ("A", "B")]
        bars = [bar("A.SHF", f"2026-01-06 09:{5+i*5:02}:00", "20260106",
                    [100, 100, 100, 100, 101][i], c)
                for i, c in enumerate([100, 100, 100, 101, 101])]
        bars.append(bar("A.SHF", "2026-01-07 09:05:00", "20260107", 102, 103))
        lg = GroupLedger("baseline", FeeTable(rows), params=RuleParams(2, 3, 1, 3))
        with self.assertRaises(Exception):
            lg.run(bars, {"A.SHF": ("20260106", "20260106"),
                          "B.SHF": ("20260107", "20260107")},
                   {"20260107": ("A.SHF", "B.SHF")})


class TestS5UnfilledTail(unittest.TestCase):
    def test_last_bar_signal_pending_no_fabricated_fill(self):
        """末根bar突破信号：无下一bar则不构造成交，pending=1、fills=0。"""
        bars = [bar("A.SHF", f"2026-01-06 09:{5+i*5:02}:00", "20260106", 100,
                    [100, 100, 100, 101][i]) for i in range(4)]
        lg = run(bars, {"A.SHF": ("20260106", "20260106")})
        self.assertEqual(len(lg.fills), 0)           # 未虚构fill
        self.assertEqual(len(lg.pending_final), 1)   # pending如实保留
        self.assertEqual(lg.pending_final[0]["action"], "ENTER_LONG")


if __name__ == "__main__":
    unittest.main(verbosity=2)
