# -*- coding: utf-8 -*-
"""批次4：开发期真实AU合约有限前缀 smoke（Kalman因果性；不跑策略、不算收益）。

范围约束：单合约、<=240 根、datetime 截止 <= 2026-04-30（dev 段内，不触测试段）。
"""
import csv
import unittest

from cta_core.kalman import LocalLevelKalman

DATA = "../data/clean/contract-AU2604.csv"
CUTOFF = "2026-04-30 23:59:59"
MAX_BARS = 240


def load_prefix():
    rows = []
    with open(DATA, newline="") as f:
        for r in csv.DictReader(f):
            if r["datetime"] > CUTOFF:
                break
            rows.append(r)
            if len(rows) == MAX_BARS:  # 读到240根立即停，与实际范围声明一致
                break
    return rows


class TestRealDataSmoke(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rows = load_prefix()
        assert cls.rows, "no rows loaded"
        cls.closes = [float(r["close"]) for r in cls.rows]

    def test_scope_limits(self):
        self.assertLessEqual(len(self.rows), MAX_BARS)
        self.assertTrue(all(r["datetime"] <= CUTOFF for r in self.rows))
        self.assertTrue(all(r["symbol"] == "AU2604.SHF" for r in self.rows))
        self.assertEqual(self.rows[0]["trading_date"], "20260109")

    def test_prefix_consistency(self):
        k_full = LocalLevelKalman()
        full = [k_full.step(c) for c in self.closes]
        k_pre = LocalLevelKalman()
        pre = [k_pre.step(c) for c in self.closes[:200]]
        self.assertEqual(full[:200], pre)

    def test_future_perturbation_in_memory_only(self):
        alt = list(self.closes)
        for i in range(len(alt) - 30, len(alt)):
            alt[i] = alt[i] * 1.5 + 37.0  # 仅内存测试副本（尾段30根 210..239）
        k_a = LocalLevelKalman()
        out_a = k_a.batch(self.closes)          # 完整240根原序列
        k_b = LocalLevelKalman()
        out_b = k_b.batch(alt)                  # 完整240根扰动序列
        self.assertEqual(len(out_a), len(out_b), 240)
        self.assertEqual(out_a[:210], out_b[:210])   # 扰动未来不影响过去
        self.assertNotEqual(out_b[210:], out_a[210:])  # 扰动尾段输出确有改变
        self.assertEqual(self.closes[-1], float(self.rows[-1]["close"]))  # 落盘数据未改

    def test_serial_equals_batch_real(self):
        k1 = LocalLevelKalman()
        serial = [k1.step(c) for c in self.closes]
        k2 = LocalLevelKalman()
        self.assertEqual(serial, k2.batch(self.closes))


if __name__ == "__main__":
    unittest.main()
