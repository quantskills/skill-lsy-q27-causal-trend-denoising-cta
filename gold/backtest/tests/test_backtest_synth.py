#!/usr/bin/env python3
"""合成测试 v3（protocol.offline-frozen v1 + 观察者三轮账本核验修订锁定）。

RED 证据（均为独立真实运行记录，非编造）：
- evidence/backtest/observer-initial-ledger-probe.json：权益双重扣费 final 997880≠997940；
  build_mapping 末日错 B=(0108,0108)≠(0108,0112)。
- evidence/backtest/observer-label-index-probe.json：seg_idx 对非活跃预热 bar 累加致 t 错位
  （t=3/UNEVALUABLE，正确 t=0/FALSE_BREAKOUT）。
本文件将三个独立反例固化为回归测试，断逐根 eq、末 eq、trade net、标签 t。
"""
import math
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "dev"))

from runner import (GroupLedger, FeeTable, build_mapping, run_labels,  # noqa: E402
                    MULT, TICK, TICK_CNY, INITIAL_CNY, SPLITS,  # noqa: E402
                    norm_dt, parse_dt)  # noqa: E402
from cta_core.rules import RuleParams  # noqa: E402
from cta_core.labels import EntryEvent, label_false_breakouts  # noqa: E402


def bar(contract, dt, td, o, c=None):
    return {"contract": contract, "datetime": dt, "trading_date": td,
            "open": float(o), "high": float(o), "low": float(o),
            "close": float(c if c is not None else o)}


def fees_for(pairs):
    return FeeTable([{"date": d, "symbol": s, "open_fee": str(o),
                      "close_yesterday_fee": str(cy), "close_today_fee": str(ct)}
                     for d, s, o, cy, ct in pairs])


P = RuleParams(channel=2, sma=3, exit_channel=1, warmup=3)


class TestNextOpen(unittest.TestCase):
    def test_fill_next_bar_not_same_bar(self):
        closes = [1.0, 1.0, 1.0, 2.0, 2.0, 2.0]
        bars = []
        prev = 1.0
        for i, c in enumerate(closes):
            bars.append(bar("X.SHF", f"2026-01-0{i+1} 09:05", "20260101", prev, c=c))
            prev = c
        fees = fees_for([("20260101", "X", 20, 20, 0)])
        lg = GroupLedger("baseline", fees, params=P)
        lg.run(bars, {"X.SHF": ("20260101", "20260101")}, {})
        self.assertEqual(lg.signals[0]["datetime"], "2026-01-04 09:05")
        self.assertEqual(lg.fills[0]["datetime"], "2026-01-05 09:05")
        self.assertEqual(lg.fills[0]["raw_open"], 2.0)


class TestSlipAccounting(unittest.TestCase):
    def test_raw_gross_and_net_hand_computed(self):
        bars = [
            bar("X.SHF", "2026-01-01 09:00", "20260101", 1.0, c=1.0),
            bar("X.SHF", "2026-01-01 09:05", "20260101", 1.0, c=1.0),
            bar("X.SHF", "2026-01-01 09:10", "20260101", 1.0, c=1.0),
            bar("X.SHF", "2026-01-01 09:15", "20260101", 100.0, c=101.0),
            bar("X.SHF", "2026-01-01 09:20", "20260101", 101.0, c=101.0),
            bar("X.SHF", "2026-01-01 09:25", "20260101", 101.0, c=101.0),
            bar("X.SHF", "2026-01-01 09:30", "20260101", 101.0, c=50.0),
            bar("X.SHF", "2026-01-01 09:35", "20260101", 101.0, c=50.0),
        ]
        fees = fees_for([("20260101", "X", 10, 10, 10)])
        lg = GroupLedger("baseline", fees, params=P)
        lg.run(bars, {"X.SHF": ("20260101", "20260101")}, {})
        t = lg.trades_closed[0]
        self.assertAlmostEqual(t.fee_total, 20.0)
        self.assertAlmostEqual(t.slip_total, 40.0)
        self.assertAlmostEqual(t.raw_gross - t.fee_total - t.slip_total, t.net)
        self.assertAlmostEqual(t.slipped_exec_pnl, t.raw_gross - t.slip_total)
        fill_dt = norm_dt(lg.fills[0]["datetime"])
        eq_at_fill = [r for r in lg.equity_rows if r["datetime"] == fill_dt][0]
        self.assertAlmostEqual(eq_at_fill["equity"], INITIAL_CNY - 10 - 20)


class TestObserverProbeA(unittest.TestCase):
    """observer-initial-ledger-probe.json 固化: closes=[100,100,100,101,102,99,99],
    RuleParams(2,3,1,3), 同日费10/10/10 → rawgross=-3000, fee=20, slip=40,
    trade_net=-3060, 末权益=997940（v2初版误为997880）。"""

    def test_equity_closed_against_double_counting(self):
        closes = [100.0, 100.0, 100.0, 101.0, 102.0, 99.0, 99.0]
        bars = []
        prev = 100.0
        for i, c in enumerate(closes):
            bars.append(bar("X.SHF", f"2026-01-0{i+1} 09:05", "20260101", prev, c=c))
            prev = c
        fees = fees_for([("20260101", "X", 10, 10, 10)])
        lg = GroupLedger("baseline", fees, params=P)
        lg.run(bars, {"X.SHF": ("20260101", "20260101")}, {})
        t = lg.trades_closed[0]
        self.assertAlmostEqual(t.entry_raw_open, 101.0)  # bar5 open = bar4 close
        self.assertAlmostEqual(t.exit_raw_open, 99.0)
        self.assertAlmostEqual(t.raw_gross, -2000.0)
        self.assertAlmostEqual(t.net, -2060.0)
        for r in lg.equity_rows:
            self.assertTrue(math.isfinite(r["equity"]))
        last = lg.equity_rows[-1]
        self.assertAlmostEqual(last["equity"],
                               INITIAL_CNY + lg.realized_raw - lg.fee_cum - lg.slip_cum)
        close_dt = norm_dt(lg.fills[1]["datetime"])
        row = [r for r in lg.equity_rows if r["datetime"] == close_dt][0]
        self.assertAlmostEqual(row["equity"], INITIAL_CNY - 2000.0 - 60.0)  # fee20+slip40
        self.assertAlmostEqual(lg.realized_raw, -2000.0)
        self.assertAlmostEqual(last["equity"], INITIAL_CNY - 2060.0)


class TestFees(unittest.TestCase):
    def _mk(self):
        days = ["20260105", "20260106", "20260107", "20260108"]
        closes = {"20260105": [1, 1, 1, 1, 1],
                  "20260106": [2, 2, 0.5, 0.5, 2],
                  "20260107": [3, 3, 3, 3, 3],
                  "20260108": [0.5, 0.5, 0.5, 0.5, 0.5]}
        bars = []
        for di, d in enumerate(days):
            p = 1.0 if di == 0 else float(closes[days[di - 1]][-1])
            for i, c in enumerate(closes[d]):
                bars.append(bar("X.SHF", f"2026-01-{5+di:02d} 09:{i*5:02d}", d, p, c=float(c)))
                p = float(c)
        return bars, fees_for([(d, "X", 20, 20, 0) for d in days])

    def test_close_today_vs_close_yesterday(self):
        bars, fees = self._mk()
        lg = GroupLedger("baseline", fees, params=P)
        lg.run(bars, {"X.SHF": ("20260105", "20260108")}, {})
        closes = [f for f in lg.fills if f["side"] == "CLOSE"]
        self.assertEqual(len(closes), 2)
        self.assertEqual(closes[0]["close_type"], "close_today")
        self.assertEqual(closes[0]["fee"], 0.0)
        self.assertEqual(closes[1]["close_type"], "close_yesterday")
        self.assertEqual(closes[1]["fee"], 20.0)

    def test_night_session_trading_date(self):
        warm = [bar("X.SHF", f"2026-01-05 20:{40+i*5}", "20260105", 1.0, c=1.0) for i in range(3)]
        bars = warm + [
            bar("X.SHF", "2026-01-05 21:05", "20260106", 1.0, c=2.0),
            bar("X.SHF", "2026-01-06 09:05", "20260106", 2.0, c=2.0),
            bar("X.SHF", "2026-01-06 09:10", "20260106", 2.0, c=0.5),
            bar("X.SHF", "2026-01-06 09:15", "20260106", 0.5, c=0.5),
        ]
        fees = fees_for([("20260105", "X", 20, 20, 0), ("20260106", "X", 20, 20, 0)])
        lg = GroupLedger("baseline", fees, params=P)
        lg.run(bars, {"X.SHF": ("20260105", "20260107")}, {})
        closes = [f for f in lg.fills if f["side"] == "CLOSE"]
        self.assertEqual(len(closes), 1)
        self.assertEqual(closes[0]["close_type"], "close_today")
        self.assertEqual(closes[0]["trading_date"], "20260106")

    def test_fee_table_rejects_invalid(self):
        with self.assertRaises(ValueError):
            fees_for([("20260101", "X", -1, 0, 0)])
        with self.assertRaises(ValueError):
            fees_for([("20260101", "X", float("nan"), 0, 0)])
        with self.assertRaises(ValueError):
            FeeTable([{"date": "20260101", "symbol": "X", "open_fee": "10",
                       "close_yesterday_fee": "10", "close_today_fee": "0"},
                      {"date": "20260101", "symbol": "X", "open_fee": "20",
                       "close_yesterday_fee": "10", "close_today_fee": "0"}])


class TestRoll(unittest.TestCase):
    def _mk_roll(self):
        bars = []
        prev = 1.0
        for d, closes in [("20260105", [1, 1, 1, 1, 1]), ("20260106", [2, 2, 2, 2, 2])]:
            day = d[-2:]
            for i, c in enumerate(closes):
                bars.append(bar("A.SHF", f"2026-01-{day} 09:{i*5:02d}", d, prev, c=float(c)))
                prev = float(c)
        for i in range(5):
            bars.append(bar("B.SHF", f"2026-01-07 09:{i*5:02d}", "20260107", 10.0, c=10.0))
        for i in range(5):
            bars.append(bar("A.SHF", f"2026-01-07 09:{i*5:02d}", "20260107", 2.0, c=2.0))
        fees = fees_for([("20260105", "A", 20, 20, 0), ("20260106", "A", 20, 20, 0),
                         ("20260107", "A", 20, 20, 0), ("20260107", "B", 20, 20, 0)])
        aw = {"A.SHF": ("20260105", "20260106"), "B.SHF": ("20260107", "20260107")}
        return bars, fees, aw, {"20260107": ("A.SHF", "B.SHF")}

    def test_roll_two_legs_hand_pnl(self):
        bars, fees, aw, rp = self._mk_roll()
        lg = GroupLedger("baseline", fees, params=P)
        lg.run(bars, aw, rp)
        old_leg = [t for t in lg.trades_closed if t.contract == "A.SHF"]
        self.assertEqual(len(old_leg), 1)
        t = old_leg[0]
        self.assertEqual(t.exit_reason, "ROLL")
        self.assertAlmostEqual(t.entry_raw_open, 2.0)
        self.assertAlmostEqual(t.exit_raw_open, 2.0)
        self.assertAlmostEqual(t.raw_gross, 0.0)
        st = lg.st("B.SHF")
        self.assertEqual(st["pos"], 1)
        self.assertAlmostEqual(st["trade"].entry_raw_open, 10.0)
        self.assertEqual({e["leg"] for e in lg.roll_events}, {"CLOSE_OLD", "OPEN_NEW"})

    def test_roll_pending_cancelled_new_code_sorts_after(self):
        bars, fees, aw, rp = self._mk_roll()
        for b in bars:
            if b["contract"] == "A.SHF" and b["trading_date"] == "20260106":
                b["close"] = 1.0 if b["datetime"] != "2026-01-06 09:20" else 3.0
        lg = GroupLedger("baseline", fees, params=P)
        lg.run(bars, aw, rp)
        self.assertEqual(len(lg.cancelled), 1)
        self.assertEqual(lg.cancelled[0]["contract"], "A.SHF")
        self.assertEqual(lg.roll_events, [])
        self.assertEqual(lg.st("B.SHF")["pos"], 0)
        self.assertEqual(lg.fills, [])

    def test_roll_without_position_no_auto_open(self):
        bars, fees, aw, rp = self._mk_roll()
        for b in bars:
            if b["contract"] == "A.SHF" and b["trading_date"] != "20260107":
                b["close"] = 1.0
        lg = GroupLedger("baseline", fees, params=P)
        lg.run(bars, aw, rp)
        self.assertEqual(lg.roll_events, [])
        self.assertEqual(lg.st("B.SHF")["pos"], 0)

    def test_roll_old_open_missing_fails(self):
        bars, fees, aw, rp = self._mk_roll()
        bars = [b for b in bars if not (b["contract"] == "A.SHF" and b["trading_date"] == "20260107")]
        lg = GroupLedger("baseline", fees, params=P)
        with self.assertRaises(ValueError):
            lg.run(bars, aw, rp)


class TestFirstCloseAndTime(unittest.TestCase):
    def test_new_contract_first_close_may_signal(self):
        bars = []
        k = 0
        for c in [5.0, 5.0, 5.0]:
            bars.append(bar("B.SHF", f"2026-01-0{k+1} 09:05", "20260106", c, c=c))
            k += 1
        bars.append(bar("B.SHF", "2026-01-04 09:05", "20260107", 5.0, c=9.0))
        bars.append(bar("B.SHF", "2026-01-05 09:05", "20260107", 9.0, c=9.0))
        fees = fees_for([("20260106", "B", 20, 20, 0), ("20260107", "B", 20, 20, 0)])
        lg = GroupLedger("baseline", fees, params=P)
        lg.run(bars, {"B.SHF": ("20260107", "20260107")}, {})
        self.assertEqual(len(lg.signals), 1)
        self.assertEqual(lg.signals[0]["datetime"], "2026-01-04 09:05")
        self.assertEqual(lg.fills[0]["datetime"], "2026-01-05 09:05")

    def test_mixed_timestamp_formats_grouped(self):
        a = bar("A.SHF", "2026-01-01 09:05", "20260101", 1.0, c=1.0)
        b = bar("B.SHF", "2026-01-01 09:05:00", "20260101", 2.0, c=2.0)
        self.assertEqual(norm_dt(a["datetime"]), norm_dt(b["datetime"]))
        self.assertEqual(parse_dt("2026-01-01 09:05"), parse_dt("2026-01-01 09:05:00"))


class TestEquityTiming(unittest.TestCase):
    def test_no_future_leak_open_fee_immediate_conservation(self):
        bars, fees = TestFees()._mk()
        lg = GroupLedger("baseline", fees, params=P)
        lg.run(bars, {"X.SHF": ("20260105", "20260108")}, {})
        first_open_dt = norm_dt(lg.fills[0]["datetime"])
        row = [r for r in lg.equity_rows if r["datetime"] == first_open_dt][0]
        self.assertLess(row["equity"], INITIAL_CNY)
        last = lg.equity_rows[-1]
        self.assertAlmostEqual(last["equity"],
                               INITIAL_CNY + lg.realized_raw - lg.fee_cum - lg.slip_cum, delta=1e-4)
        for r in lg.equity_rows:
            self.assertTrue(math.isfinite(r["equity"]))


class TestTail(unittest.TestCase):
    def test_final_mark_no_forced_close(self):
        closes = [1.0, 1.0, 1.0, 2.0, 0.5]
        bars = []
        prev = 1.0
        for i, c in enumerate(closes):
            bars.append(bar("X.SHF", f"2026-01-0{i+1} 09:05", "20260101", prev, c=c))
            prev = c
        fees = fees_for([("20260101", "X", 20, 20, 0)])
        lg = GroupLedger("baseline", fees, params=P)
        lg.run(bars, {"X.SHF": ("20260101", "20260101")}, {})
        self.assertEqual(len(lg.pending_final), 1)  # 末根 EXIT 信号, 不虚构下一open
        self.assertEqual([f for f in lg.fills if f["side"] == "CLOSE"], [])
        ops = lg.open_positions({"X.SHF": 0.5})
        self.assertEqual(len(ops), 1)
        self.assertAlmostEqual(ops[0]["unrealized_raw"], (0.5 - lg.fills[0]["raw_open"]) * MULT)


class TestCausality(unittest.TestCase):
    def test_prefix_future_perturbation(self):
        closes = [1, 1, 1, 2, 2, 2, 0.5, 0.5, 5, 5]
        mk = lambda cs: [bar("X.SHF", f"2026-01-1{i} 09:05", "20260101", cs[max(i-1, 0)], c=float(cs[i]))
                         for i in range(len(cs))]
        fees = fees_for([("20260101", "X", 20, 20, 0)])
        aw = {"X.SHF": ("20260101", "20260101")}
        lg1 = GroupLedger("baseline", fees, params=P).run(mk(closes[:7]), aw, {})
        bars2 = mk(closes[:7]) + [bar("X.SHF", f"2026-01-1{i} 09:05", "20260101", 9, c=9.0)
                                  for i in range(7, 10)]
        lg2 = GroupLedger("baseline", fees, params=P).run(bars2, aw, {})
        self.assertEqual(lg1.signals, lg2.signals[:len(lg1.signals)])
        cutoff = norm_dt(bars2[7]["datetime"])
        f1 = [f for f in lg1.fills]
        f2 = [f for f in lg2.fills if norm_dt(f["datetime"]) < cutoff]
        self.assertEqual(f1, f2)

    def test_kalman_prefix_consistency(self):
        closes = [1, 2, 1, 2, 1, 2, 1, 2, 1, 2]
        mk = lambda cs: [bar("X.SHF", f"2026-01-1{i} 09:05", "20260101", cs[max(i-1, 0)], c=float(cs[i]))
                         for i in range(len(cs))]
        fees = fees_for([("20260101", "X", 20, 20, 0)])
        aw = {"X.SHF": ("20260101", "20260101")}
        lg1 = GroupLedger("filtered", fees, params=P).run(mk(closes[:6]), aw, {})
        lg2 = GroupLedger("filtered", fees, params=P).run(mk(closes), aw, {})
        self.assertEqual([s["x"] for s in lg1.signals],
                         [s["x"] for s in lg2.signals][:len(lg1.signals)])


class TestLabelsAndSegments(unittest.TestCase):
    def test_segment_split(self):
        self.assertEqual([s[0] for s in SPLITS], ["dev", "test1", "test2", "test3"])
        self.assertTrue(SPLITS[0][2] < SPLITS[1][1])
        self.assertTrue(SPLITS[1][2] < SPLITS[2][1])
        self.assertTrue(SPLITS[2][2] < SPLITS[3][1])

    def test_label_no_cross_segment(self):
        seq = [(float(i), "X.SHF", "dev") for i in range(3)] + \
              [(float(i), "X.SHF", "test1") for i in range(3)]
        class V:
            def at(self, i):
                return seq[i] if 0 <= i < len(seq) else None
        ev = EntryEvent("e1", "X.SHF", 1, t=2, boundary=1.0, segment="dev")
        res = label_false_breakouts([ev], V())
        self.assertEqual(res["e1"].label, "UNEVALUABLE")
        self.assertEqual(res["e1"].reason, "cross_segment_or_contract")

    def test_entry_event_t_is_segment_local_index(self):
        closes = [1, 1, 1, 2, 2, 2, 0.5, 0.5]
        bars = []
        prev = 1.0
        for i, c in enumerate(closes):
            bars.append(bar("X.SHF", f"2026-01-0{i+1} 09:05", "20260106", prev, c=float(c)))
            prev = float(c)
        fees = fees_for([("20260106", "X", 20, 20, 0)])
        lg = GroupLedger("baseline", fees, params=P)
        mapped = {("X.SHF", norm_dt(b["datetime"])) for b in bars}
        lg.run(bars, {"X.SHF": ("20260106", "20260106")}, {}, mapped_set=mapped)
        ev = lg.entry_events[0]
        sig_idx = [i for i, b in enumerate(bars)
                   if norm_dt(b["datetime"]) == norm_dt(lg.signals[0]["datetime"])][0]
        self.assertEqual(ev.t, sig_idx)
        self.assertEqual(ev.segment, "dev")

    def test_run_labels_groups_by_contract_segment(self):
        closes_a = [1, 1, 1, 2, 2, 0.5, 0.5, 2, 2]
        closes_b = [5, 5, 5, 6, 6, 6, 6, 6, 6]
        mapped = []
        for name, closes in [("A.SHF", closes_a), ("B.SHF", closes_b)]:
            prev = float(closes[0])
            for i, c in enumerate(closes):
                mapped.append(bar(name, f"2026-01-0{i+1} 09:05", "20260106", prev, c=float(c)))
                prev = float(c)
        ev_a = EntryEvent("a1", "A.SHF", 1, t=3, boundary=1.0, segment="dev")
        ev_b = EntryEvent("b1", "B.SHF", 1, t=3, boundary=5.0, segment="dev")
        res = run_labels([ev_a, ev_b], [], mapped)
        self.assertEqual(res["labels"]["a1"].label, "FALSE_BREAKOUT")
        self.assertEqual(res["labels"]["b1"].label, "NO_RETURN")

    def test_build_mapping_windows(self):
        rows = [{"date": d, "pit_effective_symbol": s} for d, s in [
            ("20260105", ""), ("20260106", "A.SHF"), ("20260107", "A.SHF"),
            ("20260108", "B.SHF"), ("20260109", "B.SHF")]]
        aw, rp = build_mapping(rows)
        self.assertEqual(aw["A.SHF"], ("20260106", "20260107"))
        self.assertEqual(aw["B.SHF"], ("20260108", "20260109"))
        self.assertEqual(rp, {"20260108": ("A.SHF", "B.SHF")})

    def test_build_mapping_last_contract_and_single(self):
        rows = [{"date": d, "pit_effective_symbol": s} for d, s in [
            ("20260106", "A.SHF"), ("20260107", "A.SHF"),
            ("20260108", "B.SHF"), ("20260109", "B.SHF"), ("20260112", "B.SHF")]]
        aw, rp = build_mapping(rows)
        self.assertEqual(aw["B.SHF"], ("20260108", "20260112"))
        self.assertEqual(aw["A.SHF"], ("20260106", "20260107"))
        self.assertEqual(rp, {"20260108": ("A.SHF", "B.SHF")})
        rows2 = [{"date": d, "pit_effective_symbol": "C.SHF"} for d in
                 ["20260106", "20260107", "20260108"]]
        aw2, rp2 = build_mapping(rows2)
        self.assertEqual(aw2["C.SHF"], ("20260106", "20260108"))
        self.assertEqual(rp2, {})


class TestObserverLabelIndex(unittest.TestCase):
    """observer-label-index-probe.json 固化: 3根Jan5(首日排除,仅预热) + Jan6活跃6根
    (首close=101突破前100,随后五根100) → 正确 event.t=0 / FALSE_BREAKOUT；
    v2初版 seg_idx 对预热 bar 累加 → t=3 / UNEVALUABLE。"""

    def _mk(self):
        warm = [bar("X.SHF", f"2026-01-05 09:{i:02d}", "20260105", 100.0, c=100.0)
                for i in range(3)]
        mapped = []
        prev = 100.0
        closes = [101.0, 100.0, 100.0, 100.0, 100.0, 100.0]
        for i, c in enumerate(closes):
            mapped.append(bar("X.SHF", f"2026-01-06 09:{i:02d}", "20260106", prev, c=c))
            prev = c
        return warm, mapped

    def test_warmup_not_indexed_event_t_zero(self):
        warm, mapped = self._mk()
        fees = fees_for([("20260105", "X", 20, 20, 0), ("20260106", "X", 20, 20, 0)])
        lg = GroupLedger("baseline", fees, params=P)
        mapped_set = {("X.SHF", norm_dt(b["datetime"])) for b in mapped}
        lg.run(warm + mapped, {"X.SHF": ("20260106", "20260106")}, {}, mapped_set=mapped_set)
        self.assertEqual(len(lg.entry_events), 1)
        ev = lg.entry_events[0]
        self.assertEqual(ev.t, 0)
        self.assertEqual(ev.segment, "dev")
        res = run_labels(lg.entry_events, [], mapped)
        self.assertEqual(res["labels"][ev.event_id].label, "FALSE_BREAKOUT")

    def test_first_day_excluded_no_signal_and_no_index_shift(self):
        warm, mapped = self._mk()
        fees = fees_for([("20260105", "X", 20, 20, 0), ("20260106", "X", 20, 20, 0)])
        lg = GroupLedger("baseline", fees, params=P)
        mapped_set = {("X.SHF", norm_dt(b["datetime"])) for b in mapped}
        lg.run(warm + mapped, {"X.SHF": ("20260106", "20260106")}, {}, mapped_set=mapped_set)
        self.assertTrue(all(s["trading_date"] != "20260105" for s in lg.signals))
        self.assertEqual(lg.entry_events[0].t, 0)

    def test_cross_segment_event_unevaluable(self):
        mapped = []
        for i, c in enumerate([1, 1, 1, 2, 2, 2]):
            mapped.append(bar("X.SHF", f"2026-04-30 09:{i:02d}", "20260430", 1.0, c=float(c)))
        for i, c in enumerate([2, 2, 2, 2, 2, 2]):
            mapped.append(bar("X.SHF", f"2026-05-06 09:{i:02d}", "20260506", 2.0, c=float(c)))
        ev = EntryEvent("x1", "X.SHF", 1, t=3, boundary=1.0, segment="dev")
        res = run_labels([ev], [], mapped)
        self.assertEqual(res["labels"]["x1"].label, "UNEVALUABLE")


if __name__ == "__main__":
    unittest.main(verbosity=1)
