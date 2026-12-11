#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""完整输入回放前置守卫（execution-guard-v1，最小新增，不改冻结账本）。

GuardedGroupLedger(GroupLedger)：在 super().run() 之前对 roll_plan 全部生效日做
完整预检。任何失败抛 ValueError（含生效交易日、合约、预期首bar收盘标签、原因），
不生成任何 signal/fill、不 reset、不变更账本状态。

预期首bar必须由调用方显式给出 expected_roll_first_bar：
    {生效td: {"old": 收盘标签, "new": 收盘标签}}   （HH:MM 与 HH:MM:SS 等价）
禁止从行情"看到的第一根"反推应到时刻。空 roll_plan 不要求预期表、原行为不变。

范围：仅完整输入回放的前置验证；不声称在线流式风控或柜台验证。
"""
import math
import os
import sys

GOLD = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
sys.path.insert(0, os.path.join(GOLD, "backtest"))
from runner import GroupLedger, RuleParams, parse_dt  # noqa: E402


class GuardedGroupLedger(GroupLedger):
    """前置守卫：super().run() 之前完整预检 roll_plan 生效日输入。
    *args/**kwargs 原样透传，保留 GroupLedger 全部默认能力（params/kalman_cls 等）。"""

    def __init__(self, *args, expected_roll_first_bar=None, **kwargs):
        super().__init__(*args, **kwargs)
        # 仅显式非None才覆盖类级绑定；None=未提供（roll_plan 非空时拒绝）
        if expected_roll_first_bar is not None:
            self.expected_roll_first_bar = expected_roll_first_bar

    @staticmethod
    def _fail(td, contract, expect_label, reason):
        raise ValueError(
            f"roll guard fail: effective_td={td} contract={contract} "
            f"expected_first_bar_close={expect_label} reason={reason}")

    def _check_one(self, contract, td, expect_label, timeline):
        exp_dt = parse_dt(expect_label)
        hits = [b for b in timeline
                if b["contract"] == contract and parse_dt(b["datetime"]) == exp_dt]
        if not hits:
            self._fail(td, contract, expect_label, "missing")
        if len(hits) > 1:
            self._fail(td, contract, expect_label, "duplicate")
        b = hits[0]
        if b["trading_date"] != td:
            self._fail(td, contract, expect_label,
                       f"trading_date={b['trading_date']} (want {td})")
        try:
            o = float(b["open"])
        except (TypeError, ValueError):
            self._fail(td, contract, expect_label, "open not numeric")
        if not math.isfinite(o):
            self._fail(td, contract, expect_label, "open not finite")
        if o <= 0:
            self._fail(td, contract, expect_label, f"open not positive ({o})")
        # 该合约在该交易日不得有比显式应到时刻更早的bar（否则原引擎会在另一时刻迁仓）
        earlier = [x for x in timeline if x["contract"] == contract
                   and x["trading_date"] == td and parse_dt(x["datetime"]) < exp_dt]
        if earlier:
            self._fail(td, contract, expect_label,
                       f"earlier bar exists at {earlier[0]['datetime']}")

    def run(self, timeline, active_window, roll_plan, mapped_set=None):
        if roll_plan:
            exp = getattr(self, "expected_roll_first_bar", None)
            if exp is None:
                raise ValueError(
                    "roll guard fail: roll_plan non-empty but expected_roll_first_bar "
                    "not provided "
                    f"(effective_tds={sorted(roll_plan)}; inferring from observed first "
                    "bar is forbidden)")
            for td, (old, new) in sorted(roll_plan.items()):
                pair = exp.get(td)
                if pair is None or "old" not in pair or "new" not in pair:
                    raise ValueError(f"roll guard fail: effective_td={td} missing entry in "
                                     "expected_roll_first_bar")
                if parse_dt(pair["old"]) != parse_dt(pair["new"]):
                    self._fail(td, f"{old}|{new}",
                               f"{pair['old']} vs {pair['new']}",
                               "old/new expected labels differ")
                self._check_one(old, td, pair["old"], timeline)
                self._check_one(new, td, pair["new"], timeline)
        return super().run(timeline, active_window, roll_plan, mapped_set=mapped_set)
