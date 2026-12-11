#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""独立核验(baseline-only-attribution): 不复用 classify.py 的分类逻辑,
从冻结输入独立重算三项:
  V1 tests 段 baseline_only 逐 bar 毛差合计 == -37,680 且逐段 == S3 分类表;
  V2 分类输出逐段/逐类加总严格一致、行数与输入 bar 数一致、每根 bar 有且仅有一条持仓腿;
  V3 全新临时 out 重跑 classify.py, 产物与已交付 out/ 字节一致(重放一致性)。
任何一项失败即非零退出。结果写 observer-verification.json。"""
import csv, json, os, subprocess, sys, tempfile, datetime as dtmod
from collections import defaultdict

GOLD = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BASE = os.path.join(GOLD, 'baseline-only-attribution')
OUT = os.path.join(BASE, 'out')
EVID = os.path.join(GOLD, 'evidence', 'baseline-only-attribution')
TRADES = os.path.join(GOLD, 'backtest', 'out', 'trades.csv')
INTERVALS = os.path.join(GOLD, 'trade-attribution-v1', 'out', 's3_bar_intervals.csv')
SEGREF = os.path.join(GOLD, 'trade-attribution-v1', 'out', 's3_position_categories_by_segment.csv')
TESTS = ('test1', 'test2', 'test3')

def parse_dt(s):
    s = s.strip().replace('T', ' ')
    if len(s) == 16: s += ':00'
    return dtmod.datetime.fromisoformat(s)

report = {'ok': True, 'checks': {}}
def check(name, cond, detail=''):
    report['checks'][name] = {'pass': bool(cond), 'detail': detail}
    print(('PASS' if cond else 'FAIL'), name, detail)
    if not cond: report['ok'] = False

# V1: 独立重算
seg_ref = defaultdict(float)
with open(SEGREF, newline='') as f:
    for r in csv.DictReader(f): seg_ref[(r['segment'], r['category'])] += float(r['delta_gross'])
bo = [r for r in csv.DictReader(open(INTERVALS)) if r['category'] == 'baseline_only' and r['segment'] in TESTS]
indep = defaultdict(float)
for r in bo: indep[r['segment']] += float(r['gross_diff_cny'])
for s in TESTS:
    check(f'V1_{s}', abs(indep[s] - seg_ref[(s, 'baseline_only')]) < 0.01,
          f"{indep[s]} vs s3 {seg_ref[(s,'baseline_only')]}")
tot = sum(indep.values())
check('V1_tests_total', abs(tot - (-37680.0)) < 0.01, f'{tot}')

# V2: 交付产物自洽
cls_rows = list(csv.DictReader(open(os.path.join(OUT, 'bo_interval_classification.csv'))))
check('V2_rowcount', len(cls_rows) == len(bo), f'{len(cls_rows)} vs {len(bo)}')
per_seg = defaultdict(lambda: defaultdict(float))
for r in cls_rows: per_seg[r['segment']][r['class']] += float(r['gross_diff_cny'])
sum_csv = sum(float(r['gross_diff_cny']) for r in cls_rows)
check('V2_total_tie', abs(sum_csv - tot) < 0.01, f'{sum_csv} vs {tot}')
smry = list(csv.DictReader(open(os.path.join(OUT, 'bo_class_summary_by_segment.csv'))))
tie = all(abs(per_seg[r['segment']][r['class']] - float(r['gross_cny'])) < 0.01 for r in smry)
check('V2_segment_table_tie', tie and len(smry) == sum(len(v) for v in per_seg.values()))
tests_smry = list(csv.DictReader(open(os.path.join(OUT, 'bo_class_summary_tests.csv'))))
tt = [r for r in tests_smry if r['class'] == 'TOTAL'][0]
check('V2_tests_table_minus37680', abs(float(tt['gross_cny']) - (-37680.0)) < 0.01, tt['gross_cny'])
# 每根 bar 唯一持仓腿(独立重查 trades)
blegs = defaultdict(list)
for r in csv.DictReader(open(TRADES)):
    if r['group'] == 'baseline':
        blegs[(r['contract'], r['direction'])].append((parse_dt(r['entry_bar']), parse_dt(r['exit_bar'])))
def holds(e, x, t, phase):
    return (e <= t < x) if phase == 'open_to_close' else (e < t <= x)
bad = 0
for r in cls_rows:
    t = parse_dt(r['datetime'])
    n = sum(1 for (e, x) in blegs[(r['contract'], r['direction'])] if holds(e, x, t, r['phase']))
    if n != 1: bad += 1
check('V2_unique_leg_all_bars', bad == 0, f'bad={bad}')
# leg_id 与冻结 trades.csv 一致(独立重查 entry_bar 存在性)
legkeys = {(r['contract'], r['direction'], r['entry_bar'])
           for r in csv.DictReader(open(TRADES)) if r['group'] == 'baseline'}
mism = 0
for r in cls_rows:
    if r['leg_id']:
        parts = r['leg_id'].split('-', 2)  # baseline-<contract>-<entry_bar>
        if len(parts) != 3 or parts[0] != 'baseline' or (parts[1], r['direction'], parts[2]) not in legkeys:
            mism += 1
check('V2_leg_id_tie_trades', mism == 0, f'mism={mism}')

# V3: 重放字节一致
with tempfile.TemporaryDirectory() as tmp:
    p = subprocess.run([sys.executable, os.path.join(BASE, 'classify.py'), '--outdir', tmp],
                       capture_output=True, text=True)
    check('V3_replay_exit', p.returncode == 0, p.stderr[-300:] if p.returncode else '')
    diffs = []
    for fn in sorted(os.listdir(OUT)):
        a = open(os.path.join(OUT, fn), 'rb').read()
        b = open(os.path.join(tmp, fn), 'rb').read()
        if a != b: diffs.append(fn)
    check('V3_replay_byte_identical', not diffs, f'diff={diffs}')

with open(os.path.join(EVID, 'observer-verification.json'), 'w') as f:
    json.dump(report, f, ensure_ascii=False, indent=2)
print('OVERALL', 'PASS' if report['ok'] else 'FAIL')
sys.exit(0 if report['ok'] else 1)
