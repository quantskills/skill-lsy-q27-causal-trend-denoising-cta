# -*- coding: utf-8 -*-
"""事后评价器测试：假突破标签（连续索引+1..+5、等号、保守完整窗口）与滞后匹配。"""
import math
import unittest

from cta_core.labels import (EntryEvent, LabelError, label_false_breakouts,
                             lag_stats, label_summary, match_lags)


def ev(eid, t, direction=1, contract="AU", segment=0, boundary=100.0):
    return EntryEvent(event_id=eid, contract=contract, direction=direction,
                      t=t, boundary=boundary, segment=segment)


class BarsView:
    """索引视图：idx -> (close, contract, segment)；缺号即缺失（不得拿第6根补第5根）。"""

    def __init__(self, mapping):
        self.m = dict(mapping)

    @classmethod
    def linear(cls, closes, contract="AU", segment=0):
        return cls({i: (c, contract, segment) for i, c in enumerate(closes)})

    def at(self, i):
        return self.m.get(i)


class TestFalseBreakoutLabel(unittest.TestCase):
    def test_long_and_short_return_with_equality(self):
        b = BarsView.linear([100.0] * 10); b.m[5] = (100.0, "AU", 0)  # C == B
        self.assertEqual(label_false_breakouts([ev("e", 0)], b)["e"].label, "FALSE_BREAKOUT")
        b2 = BarsView.linear([100.0] * 10); b2.m[5] = (99.9, "AU", 0)
        self.assertEqual(label_false_breakouts([ev("e2", 0)], b2)["e2"].label, "FALSE_BREAKOUT")
        bs = BarsView.linear([100.0] * 10); bs.m[3] = (100.0, "AU", 0)  # C==B 在窗口内
        self.assertEqual(label_false_breakouts([ev("s", 0, direction=-1)], bs)["s"].label,
                         "FALSE_BREAKOUT")

    def test_no_return(self):
        # 独立核算：窗口索引1..5 = [101,102,103,104,105]，全部 > B=100 → NO_RETURN
        b = BarsView.linear([100.0, 101.0, 102.0, 103.0, 104.0, 105.0] + [106.0] * 4)
        self.assertEqual(label_false_breakouts([ev("n", 0)], b)["n"].label, "NO_RETURN")

    def test_incomplete_window_unevaluable_even_if_early_return(self):
        b = BarsView.linear([99.0, 100.0, 100.0])
        r = label_false_breakouts([ev("u", 0)], b)["u"]
        self.assertEqual(r.label, "UNEVALUABLE")
        self.assertIn("incomplete", r.reason)

    def test_missing_index_cannot_backfill_with_sixth(self):
        # 索引1..4存在、5缺失、6存在：不得拿6补作第5根 → UNEVALUABLE
        b = BarsView({0: (100.0, "AU", 0), 1: (100.0, "AU", 0), 2: (100.0, "AU", 0),
                      3: (100.0, "AU", 0), 4: (100.0, "AU", 0), 6: (99.0, "AU", 0)})
        r = label_false_breakouts([ev("m", 0)], b)["m"]
        self.assertEqual(r.label, "UNEVALUABLE")
        self.assertIn("incomplete", r.reason)

    def test_cross_segment_or_contract_unevaluable(self):
        b = BarsView.linear([100.0] * 10); b.m[3] = (99.0, "AU", 1)
        self.assertEqual(label_false_breakouts([ev("x", 0)], b)["x"].label, "UNEVALUABLE")
        b2 = BarsView.linear([100.0] * 10); b2.m[3] = (99.0, "AG", 0)
        self.assertEqual(label_false_breakouts([ev("y", 0)], b2)["y"].label, "UNEVALUABLE")

    def test_nan_never_success(self):
        b = BarsView.linear([100.0] * 10); b.m[4] = (math.nan, "AU", 0)
        self.assertEqual(label_false_breakouts([ev("n1", 0)], b)["n1"].label, "UNEVALUABLE")
        with self.assertRaises(LabelError):
            label_false_breakouts([ev("n2", 0, boundary=math.nan)], b)

    def test_labels_do_not_affect_engine_state(self):
        """合成 fixture：窗口内未来扰动确实改变标签；同一 Engine 输入/状态不变。
        （真实前缀 Engine 输入属此前轮次，已如实披露；本批 smoke 仅限适配器/Kalman。）"""
        from cta_core.engine import BaselineX, Engine
        from datetime import datetime, timedelta
        from cta_core.engine import Bar
        T0 = datetime(2026, 1, 9, 9, 0)
        bars = [Bar(i + 1, "AU", (T0 + timedelta(minutes=5 * i)).isoformat(),
                    (T0 + timedelta(minutes=5 * i + 5)).isoformat(), 100.0, 100.0)
                for i in range(20)]
        eng = Engine(lambda: BaselineX())
        for b in bars:
            eng.on_bar(b)
        snap = (eng.states["AU"].count, eng.states["AU"].position,
                eng.states["AU"].pending, len(eng.events))
        # 独立核算：t=2,B=100；基线窗口3..7=[101]*5 → NO_RETURN；
        # 扰动索引5→99.0（窗口内）→ 含 C<=100 → FALSE_BREAKOUT
        view = BarsView.linear([100.0] * 3 + [101.0] * 5 + [100.0] * 12)
        r1 = label_false_breakouts([ev("z", 2)], view)
        alt = BarsView(dict(view.m)); alt.m[5] = (99.0, "AU", 0)
        r2 = label_false_breakouts([ev("z", 2)], alt)
        self.assertEqual(r1["z"].label, "NO_RETURN")
        self.assertEqual(r2["z"].label, "FALSE_BREAKOUT")   # 窗口内扰动确实改变标签
        self.assertEqual((eng.states["AU"].count, eng.states["AU"].position,
                          eng.states["AU"].pending, len(eng.events)), snap)  # Engine 不受影响


class TestLagMatching(unittest.TestCase):
    def test_window_edges_t_t5_t6(self):
        base = [ev("b0", 0), ev("b5", 10), ev("b6", 20)]
        filt = [ev("f0", 0), ev("f5", 15), ev("f6", 26)]  # t+6 恰在窗口外
        res = match_lags(base, filt)
        self.assertEqual(res.lags, [0, 5])
        self.assertEqual([p for p in res.pairs if p[0] == "b6"], [])  # t+6 未成对
        self.assertEqual(res.unmatched_baseline, ["b6"])
        self.assertEqual(res.unmatched_filtered, ["f6"])

    def test_two_baselines_compete_one_filtered_first_come(self):
        res = match_lags([ev("b1", 0), ev("b2", 1)], [ev("f1", 2)])
        self.assertEqual(res.lags, [2])
        self.assertEqual(res.unmatched_baseline, ["b2"])  # 不择优

    def test_direction_contract_segment_must_match(self):
        base = [ev("b1", 0)]
        filt = [ev("w1", 1, direction=-1), ev("w2", 1, contract="AG"), ev("w3", 1, segment=9)]
        res = match_lags(base, filt)
        self.assertEqual(res.lags, [])
        self.assertEqual(len(res.unmatched_filtered), 3)

    def test_same_t_stable_sort_by_id_and_stream_scoped_duplicates(self):
        res = match_lags([ev("b2", 5), ev("b1", 5)], [ev("f1", 6)])
        self.assertEqual(res.lags, [1])
        self.assertEqual(res.unmatched_baseline, ["b2"])
        self.assertIn("sorted_by", res.rule)
        with self.assertRaises(LabelError):   # 流内重复拒绝
            match_lags([ev("d", 0), ev("d", 1)], [ev("f", 1)])
        # 不同流 id 各自独立：同 id 名分别存在于两流不冲突
        res2 = match_lags([ev("x", 0)], [ev("x", 2)])
        self.assertEqual(res2.lags, [2])

    def test_nan_and_negative_lag_rejected(self):
        bad = EntryEvent(event_id="n", contract="AU", direction=1,
                         t=math.nan, boundary=100.0)
        with self.assertRaises(LabelError):
            match_lags([bad], [ev("f", 1)])
        res = match_lags([ev("b", 5)], [ev("f", 4)])  # f.t<b.t：合法未匹配候选
        self.assertEqual(res.lags, [])
        self.assertEqual(res.unmatched_filtered, ["f"])
        self.assertEqual(res.unmatched_baseline, ["b"])

    def test_empty_match_reports_no_lag_not_zero(self):
        res = match_lags([ev("b", 0)], [])
        st = lag_stats(res)
        self.assertIsNone(st["median"])
        self.assertIsNone(st["p90"])
        self.assertEqual(st["n_match"], 0)

    def test_percentile_hand_computed_and_lag_is_index_diff(self):
        # 合法窗构造：基线 t=0,10,20,...；滤波 t+lag 且 lag<=5 → 全部匹配
        lags_true = [0, 1, 2, 3, 4, 5, 0, 1, 2, 3]
        base = [ev(f"b{i}", i * 10) for i in range(10)]
        filt = [ev(f"f{i}", i * 10 + lags_true[i]) for i in range(10)]
        res = match_lags(base, filt)
        self.assertEqual(res.lags, lags_true)        # lag = 共同段 bar 索引差
        st = lag_stats(res)
        # 手工核算：sorted=[0,0,1,1,2,2,3,3,4,5]；median=(2+2)/2=2.0
        # p90: rank=(10-1)*0.9=8.1 → idx8=4, idx9=5 → 4+0.1*(5-4)=4.1
        self.assertEqual(st["median"], 2.0)
        self.assertAlmostEqual(st["p90"], 4.1, places=12)
        self.assertEqual(st["p90_method"], "linear_rank_(n-1)q")


class TestObserverRegressions(unittest.TestCase):
    def test_infinite_boundary_rejected(self):
        for v in (math.inf, -math.inf):
            with self.subTest(v=v):
                with self.assertRaises(LabelError):
                    label_false_breakouts([ev("i", 0, boundary=v)],
                                          BarsView.linear([100.0] * 8))

    def test_infinite_future_close_unevaluable(self):
        b = BarsView.linear([101.0] * 8); b.m[4] = (math.inf, "AU", 0)
        r = label_false_breakouts([ev("u", 0)], b)
        self.assertEqual(r["u"].label, "UNEVALUABLE")
        self.assertEqual(r["u"].reason, "non_finite_close")

    def test_duplicate_label_id_rejected(self):
        with self.assertRaises(LabelError):
            label_false_breakouts([ev("d", 0), ev("d", 1)], BarsView.linear([100.0] * 8))

    def test_boolean_index_rejected(self):
        with self.assertRaises(LabelError):
            match_lags([EntryEvent("bb", "AU", 1, True, 100.0)], [])

    def test_pairs_traceable_and_coverage_denominators(self):
        res = match_lags([ev("b0", 0), ev("b1", 1)], [ev("f0", 2)])
        self.assertEqual(res.pairs, [("b0", "f0", 2)])
        st = lag_stats(res)
        self.assertEqual(st["coverage"], 0.5)
        self.assertEqual(st["n_baseline"], 2)
        self.assertEqual(st["n_filtered"], 1)
        st0 = lag_stats(match_lags([], []))
        self.assertIsNone(st0["coverage"])  # 空分母 None

    def test_label_summary_denominators(self):
        # 独立核算：a@t=0 窗口1..5 含99 → FALSE_BREAKOUT；c@t=6 窗口7..11=[101]*5 → NO_RETURN
        b = BarsView({**{i: (100.0, "AU", 0) for i in range(7)},
                      4: (99.0, "AU", 0),
                      **{i: (101.0, "AU", 0) for i in range(7, 12)}})
        results = label_false_breakouts([ev("a", 0), ev("c", 6)], b)
        s = label_summary(results)
        self.assertEqual(s["n_events"], 2)
        self.assertEqual((s["evaluable"], s["unevaluable"]), (2, 0))
        self.assertEqual(s["false_breakout"], 1)
        self.assertEqual(s["no_return"], 1)
        self.assertAlmostEqual(s["false_rate"], 0.5, places=12)


if __name__ == "__main__":
    unittest.main()
