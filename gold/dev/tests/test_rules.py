# -*- coding: utf-8 -*-
"""批次2：共用规则正确性（严格突破、边界相等不触发、窗口含/不含当前根、预热120）。"""
import unittest

from cta_core.rules import (ENTER_LONG, ENTER_SHORT, EXIT_LONG, EXIT_SHORT,
                            FLAT, LONG, SHORT, NONE, RuleParams, evaluate)
from cta_core.kalman import LocalLevelKalman

P = RuleParams()  # 20/60/10/120 原值


def series(n=120, value=100.0):
    return [value] * n


class TestLongEntry(unittest.TestCase):
    def test_strict_breakout_at_bar120(self):
        xs = series(119, 100.0)
        xs.append(105.0)  # > max(past20)=100 且 > SMA(含当前)
        self.assertEqual(evaluate(xs, FLAT, 120, P), ENTER_LONG)

    def test_equality_with_channel_max_no_trigger(self):
        xs = series(100, 100.0) + [103.0] * 19 + [103.0]  # 第120根 == 过去20根最大
        self.assertEqual(len(xs), 120)
        self.assertEqual(evaluate(xs, FLAT, 120, P), NONE)

    def test_channel_excludes_current_and_uses_past20(self):
        xs = series(120, 100.0)
        xs[109] = 110.0  # 110 在过去20根窗口内（第110根）
        xs[119] = 105.0  # 上破100但未上破110
        self.assertEqual(evaluate(xs, FLAT, 120, P), NONE)

    def test_spike_outside_channel_window_does_not_block(self):
        xs = series(120, 100.0)
        xs[50] = 200.0  # 在第120根的过去20根窗口之外
        xs[119] = 105.0
        self.assertEqual(evaluate(xs, FLAT, 120, P), ENTER_LONG)

    def test_sma_level_gate_blocks_long_below_mean(self):
        xs = series(120, 100.0)
        xs[119] = 100.0  # 等于边界：多/空都不触发
        self.assertEqual(evaluate(xs, FLAT, 120, P), NONE)
        # 破通道但低于SMA：通道窗口(99..118)=100；SMA窗口(60..119)含高位段
        xs2 = series(120, 100.0)
        for i in range(60, 99):  # 39 根 110（在通道窗口之外）
            xs2[i] = 110.0
        xs2[119] = 105.0         # > max(past20)=100；独立算术 SMA=(39*110+20*100+105)/60=106.5833>105
        self.assertEqual(evaluate(xs2, FLAT, 120, P), NONE)

    def test_sma_window_membership_is_discriminating(self):
        # 119根100 + 末根101； spike 置索引59(在当前60-SMA窗口60..119之外)或60(在内)。
        # 独立算术：A: SMA=(59*100+101)/60=100.0167 <101 → 多头可入；
        #           B: SMA=(10000+58*100+101)/60=265.0167 >101 → 被SMA水平约束阻止。
        xsA = series(119, 100.0) + [101.0]
        xsA[59] = 10000.0   # 在SMA窗口之外、通道窗口(99..118)之外
        self.assertEqual(evaluate(xsA, FLAT, 120, P), ENTER_LONG)
        xsB = series(119, 100.0) + [101.0]
        xsB[60] = 10000.0   # 在SMA窗口(60..119)之内
        self.assertEqual(evaluate(xsB, FLAT, 120, P), NONE)

    def test_no_signal_before_warmup120(self):
        xs = series(119, 100.0) + [105.0]
        self.assertEqual(evaluate(xs, FLAT, 119, P), NONE)
        self.assertEqual(evaluate(xs, FLAT, 120, P), ENTER_LONG)


class TestShortEntry(unittest.TestCase):
    def test_strict_breakdown_at_bar120(self):
        xs = series(119, 100.0)
        xs.append(95.0)
        self.assertEqual(evaluate(xs, FLAT, 120, P), ENTER_SHORT)

    def test_equality_with_channel_min_no_trigger(self):
        xs = series(100, 100.0) + [97.0] * 19 + [97.0]
        self.assertEqual(evaluate(xs, FLAT, 120, P), NONE)


class TestExit(unittest.TestCase):
    def test_long_exit_below_past10_min(self):
        xs = series(120, 100.0)
        xs[119] = 95.0  # 不破过去10根最小？过去10根=100 → 95<100 触发退出
        self.assertEqual(evaluate(xs, LONG, 120, P), EXIT_LONG)

    def test_short_exit_above_past10_max(self):
        xs = series(120, 100.0)
        xs[119] = 105.0
        self.assertEqual(evaluate(xs, SHORT, 120, P), EXIT_SHORT)

    def test_exit_does_not_reverse_same_call(self):
        xs = series(120, 100.0)
        xs[119] = 90.0  # 多头退出(90<100)且同时满足空头入场(90<min20=100, 90<SMA)
        self.assertEqual(evaluate(xs, LONG, 120, P), EXIT_LONG)
        self.assertNotEqual(evaluate(xs, LONG, 120, P), ENTER_SHORT)


class TestGroupsShareRules(unittest.TestCase):
    def test_identity_equals_baseline_and_experiment_only_changes_X(self):
        closes = [100.0 + (i % 11) * 0.5 for i in range(200)]

        def runner(xs_list):
            sig, pos = [], FLAT
            for i in range(len(xs_list)):
                a = evaluate(xs_list[:i + 1], pos, i + 1, P)
                sig.append(a)
                if a == ENTER_LONG:
                    pos = LONG
                elif a == ENTER_SHORT:
                    pos = SHORT
                elif a in (EXIT_LONG, EXIT_SHORT):
                    pos = FLAT
            return sig

        baseline = runner(closes)
        identity = runner([c for c in closes])  # identity 变换
        self.assertEqual(baseline, identity)  # 完全相同

        kal = LocalLevelKalman()
        xs_exp = [kal.step(c)[0] for c in closes]
        self.assertNotEqual(xs_exp, closes)  # 实验组 X 确实不同
        experiment = runner(xs_exp)
        self.assertEqual(len(experiment), len(baseline))
        # 两组经由同一个 evaluate / runner（本文件唯一规则函数）


if __name__ == "__main__":
    unittest.main()
