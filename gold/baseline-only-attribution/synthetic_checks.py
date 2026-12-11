#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""baseline-only 细分的合成案例核验: 手工构造最小输入, 调用 classify.py 的真实
classify_intervals, 核对每个案例的分类与金额。全部手写期望值, 任何失败即非零退出。"""
import os, sys, datetime as dtmod
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from classify import classify_intervals, parse_dt

def leg(group, contract, d, e, x):
    return {'leg_id': f'{group}-{contract}-{e}', 'group': group, 'contract': contract,
            'direction': d, 'entry': parse_dt(e), 'exit': parse_dt(x),
            'entry_bar': e, 'exit_bar': x, 'exit_reason': 'SIGNAL',
            'raw_gross': 0.0, 'net': 0.0, 'row': 0}

def legs(*ls):
    from collections import defaultdict
    d = defaultdict(list)
    for l in ls: d[(l['group'], (l['contract'], l['direction']))].append(l)
    return d

def bar(contract, d, t, phase, g, seg='test2', td='20260701'):
    return {'trading_date': td, 'segment': seg, 'phase': phase, 'contract': contract,
            'datetime': t, 'pos_baseline': d, 'gross_diff_cny': g}

FAIL = []
def check(name, results, expect_classes, expect_total):
    got = [(r['datetime'], r['phase'], r['class'], round(r['gross_diff_cny'], 2)) for r in results]
    total = round(sum(r['gross_diff_cny'] for r in results), 2)
    ok = ([g[:3] for g in got] == [e[:3] for e in expect_classes]) and (total == expect_total)
    for r, e in zip(results, expect_classes):
        if (r['datetime'], r['phase'], r['class']) != e[:3]:
            FAIL.append(f"{name}: {r['datetime']} {r['phase']} got {r['class']} want {e[2]}")
    if total != expect_total:
        FAIL.append(f'{name}: total {total} != {expect_total}')
    print(('PASS' if ok else 'FAIL'), name, got, 'total=', total)
    return ok

# 案例1 延迟入场: 基线 [t0,t4] 多, 滤波 [t2,t4] 多; t0 o2c 与 t2 c2o 均在滤波入场成交前
L = leg('baseline', 'CU1', '1', '2026-07-01 10:00:00', '2026-07-01 10:20:00')
F1 = leg('filtered', 'CU1', '1', '2026-07-01 10:10:00', '2026-07-01 10:20:00')
res, _ = classify_intervals([
    bar('CU1', '1', '2026-07-01 10:00:00', 'open_to_close', -100.0),
    bar('CU1', '1', '2026-07-01 10:10:00', 'close_to_open', -200.0),
], legs(L, F1))
check('case1_delayed_entry', res,
      [('2026-07-01 10:00:00', 'open_to_close', 'delayed_entry'),
       ('2026-07-01 10:10:00', 'close_to_open', 'delayed_entry')], -300.0)

# 案例2 提前退出: 滤波 [t0,t2], 基线 [t0,t4]; t3 两相位均在滤波出场成交后
L2 = leg('baseline', 'CU1', '1', '2026-07-01 10:00:00', '2026-07-01 10:20:00')
F2 = leg('filtered', 'CU1', '1', '2026-07-01 10:00:00', '2026-07-01 10:10:00')
res, _ = classify_intervals([
    bar('CU1', '1', '2026-07-01 10:15:00', 'open_to_close', 150.0),
    bar('CU1', '1', '2026-07-01 10:15:00', 'close_to_open', 50.0),
], legs(L2, F2))
check('case2_early_exit', res,
      [('2026-07-01 10:15:00', 'open_to_close', 'early_exit'),
       ('2026-07-01 10:15:00', 'close_to_open', 'early_exit')], 200.0)

# 案例3 全程无对应持仓: 全样本无同合约同方向滤波腿 -> absent
L3 = leg('baseline', 'CU1', '-1', '2026-07-01 10:00:00', '2026-07-01 10:20:00')
F3 = leg('filtered', 'CU1', '1', '2026-07-01 10:00:00', '2026-07-01 10:20:00')  # 反方向不匹配
F3b = leg('filtered', 'CU2', '-1', '2026-07-01 10:00:00', '2026-07-01 10:20:00')  # 跨合约不匹配
res, _ = classify_intervals([
    bar('CU1', '-1', '2026-07-01 10:05:00', 'open_to_close', -400.0),
], legs(L3, F3, F3b))
check('case3_absent', res,
      [('2026-07-01 10:05:00', 'open_to_close', 'absent')], -400.0)

# 案例4 重叠歧义: 两条滤波腿均与基线腿重叠 -> undetermined(multi)
L4 = leg('baseline', 'CU1', '1', '2026-07-01 10:00:00', '2026-07-01 10:40:00')
F4a = leg('filtered', 'CU1', '1', '2026-07-01 10:05:00', '2026-07-01 10:15:00')
F4b = leg('filtered', 'CU1', '1', '2026-07-01 10:20:00', '2026-07-01 10:30:00')
res, _ = classify_intervals([
    bar('CU1', '1', '2026-07-01 10:25:00', 'open_to_close', 220.0),
], legs(L4, F4a, F4b))
check('case4_multi_ambiguous', res,
      [('2026-07-01 10:25:00', 'open_to_close', 'undetermined')], 220.0)

# 案例5 跨段截断: 基线腿入场早于测试窗 -> undetermined(cross_segment_truncation)
L5 = leg('baseline', 'CU1', '1', '2026-04-01 10:00:00', '2026-07-01 10:20:00')
F5 = leg('filtered', 'CU1', '1', '2026-04-01 10:00:00', '2026-07-01 10:20:00')
res, _ = classify_intervals([
    bar('CU1', '1', '2026-07-01 10:05:00', 'open_to_close', -60.0),
], legs(L5, F5), window_start=parse_dt('2026-05-06 00:00'))
check('case5_cross_segment', res,
      [('2026-07-01 10:05:00', 'open_to_close', 'undetermined')], -60.0)

# 案例6 换月: 滤波腿在下一合约 (模拟 ROLL 后新合约), 同方向但不跨合约匹配 -> absent
L6 = leg('baseline', 'CU1', '1', '2026-07-01 10:00:00', '2026-07-01 10:20:00')
F6 = leg('filtered', 'CU2', '1', '2026-07-01 10:00:00', '2026-07-01 10:20:00')
res, _ = classify_intervals([
    bar('CU1', '1', '2026-07-01 10:05:00', 'open_to_close', 80.0),
], legs(L6, F6))
check('case6_roll_no_cross_contract', res,
      [('2026-07-01 10:05:00', 'open_to_close', 'absent')], 80.0)

# 案例7 无重叠候选: 滤波同合约同方向腿在基线腿结束之后 -> undetermined(no_overlapping_candidate)
L7 = leg('baseline', 'CU1', '1', '2026-07-01 10:00:00', '2026-07-01 10:10:00')
F7 = leg('filtered', 'CU1', '1', '2026-07-01 10:30:00', '2026-07-01 10:40:00')
res, _ = classify_intervals([
    bar('CU1', '1', '2026-07-01 10:05:00', 'open_to_close', -120.0),
], legs(L7, F7))
check('case7_no_overlap', res,
      [('2026-07-01 10:05:00', 'open_to_close', 'undetermined')], -120.0)

if FAIL:
    print('\n'.join(FAIL)); sys.exit(1)
print('ALL SYNTHETIC CHECKS PASS (7 cases)')
