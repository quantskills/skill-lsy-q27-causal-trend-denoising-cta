# -*- coding: utf-8 -*-
"""批次1：Kalman 递推正确性（手算、常数序列、前缀一致、未来扰动、逐根=batch）。"""
import unittest
from fractions import Fraction

from cta_core.kalman import LocalLevelKalman


def fraction_oracle(closes):
    """独立预期：Fraction 严格递推（与实现互不依赖的实现路径）。"""
    from fractions import Fraction as F
    m = p = None
    out = []
    for c in closes:
        c = F(c)
        if m is None:
            m, p = c, F(1)
        else:
            p_pred = p + F(1, 10)          # q = 0.1
            k = p_pred / (p_pred + 1)
            m = m + k * (c - m)
            p = (1 - k) * p_pred
        out.append((m, p))
    return out


class TestKalmanHandCalc(unittest.TestCase):
    def test_first_three_bars_fraction_oracle(self):
        exp = fraction_oracle([100.0, 102.0, 101.0])
        # 手算分数常量：m2=2122/21, p2=11/21, m3=34451/341, p3=131/341
        self.assertEqual(exp[1][0], Fraction(2122, 21))
        self.assertEqual(exp[1][1], Fraction(11, 21))
        self.assertEqual(exp[2][0], Fraction(34451, 341))
        self.assertEqual(exp[2][1], Fraction(131, 341))
        k = LocalLevelKalman()
        out = [k.step(c) for c in (100.0, 102.0, 101.0)]
        self.assertEqual((out[0][0], out[0][1]), (100.0, 1.0))  # 首根只初始化
        self.assertEqual(k.n, 3)
        for (em, ep), (am, ap) in zip(exp, out):
            self.assertAlmostEqual(am, float(em), places=12)
            self.assertAlmostEqual(ap, float(ep), places=12)

    def test_constant_sequence_converges_and_monotone_p(self):
        k = LocalLevelKalman()
        ps, ms = [], []
        for _ in range(300):
            m, p = k.step(50.0)
            ms.append(m); ps.append(p)
        for m in ms:
            self.assertAlmostEqual(m, 50.0, places=9)
        # p 从首根后单调不增并趋于稳态 (~0.2702)
        for i in range(2, len(ps)):
            self.assertLessEqual(ps[i], ps[i - 1] + 1e-15)
        self.assertLess(abs(ps[-1] - 0.270156), 1e-4)


class TestKalmanCausality(unittest.TestCase):
    def test_prefix_consistency_and_future_perturbation(self):
        base = [100.0, 102.0, 101.0, 103.0, 99.0, 101.5, 100.5, 102.5, 101.0, 100.0]
        k1 = LocalLevelKalman()
        full = [k1.step(c) for c in base]
        k2 = LocalLevelKalman()
        part = [k2.step(c) for c in base[:6]]
        for (m_a, p_a), (m_b, p_b) in zip(full[:6], part):
            self.assertEqual((m_a, p_a), (m_b, p_b))  # 前缀一致
        alt = base[:6] + [777.0, 1.0, 999.0, 55.0]
        k3 = LocalLevelKalman()
        alt_out = [k3.step(c) for c in alt]
        for (m_a, p_a), (m_b, p_b) in zip(full[:6], alt_out[:6]):
            self.assertEqual((m_a, p_a), (m_b, p_b))  # 改变未来不改变过去

    def test_batch_equals_serial(self):
        closes = [100.0 + i * 0.37 - (i % 7) * 1.1 for i in range(250)]
        ka = LocalLevelKalman()
        serial = [ka.step(c) for c in closes]
        kb = LocalLevelKalman()
        batch = kb.batch(closes)
        self.assertEqual(serial, batch)
        self.assertEqual(ka.n, kb.n)


if __name__ == "__main__":
    unittest.main()
