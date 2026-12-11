#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""baseline-only 毛差细分（trade-attribution-v1 后续，授权范围不变）。

将 tests 段 s3_bar_intervals.csv 中 category=baseline_only 的逐 bar 毛差
（tests 合计必须严格回到 -37,680）按互斥规则细分：
  delayed_entry   延迟入场   唯一重叠的滤波同合约同方向持仓腿尚未入场 (t < f.entry)
  early_exit      提前退出   唯一重叠的滤波持仓腿已经退出 (t > f.exit)
  absent          全程无对应持仓  全样本无任何同合约同方向滤波持仓腿
  undetermined    无法判定    无唯一持仓腿 / 跨段截断 / 无重叠候选 / 多候选重叠 / 时序矛盾

规则要点（互斥、按优先级）：
  1) 每根 baseline_only bar 必须唯一映射到一条 baseline 持仓腿
     (trades.csv, entry_bar<=t<=exit_bar, 含两端: 入场/退出成交均发生在信号下一 bar 的 open,
      退出 bar 仍贡献隔夜相位); 不唯一或无匹配 -> undetermined。
  2) 持仓腿入场早于测试窗起点(2026-05-06) -> undetermined(跨段截断)。
  3) 仅同合约同方向的滤波腿可建立对应关系; 换月跨合约不匹配。
  4) 候选=全样本滤波腿; 重叠=[f.entry<=L.exit 且 f.exit>=L.entry]。
     无候选->absent; 无重叠/多重叠->undetermined; 唯一重叠按 t 与 [f.entry,f.exit] 的相对位置细分。
只读取冻结输入, 不修改任何既有文件。
"""
import argparse, csv, json, os, sys, datetime as dtmod
from collections import defaultdict

GOLD = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))  # .../gold
TRADES = os.path.join(GOLD, 'backtest', 'out', 'trades.csv')
INTERVALS = os.path.join(GOLD, 'trade-attribution-v1', 'out', 's3_bar_intervals.csv')
SEGREF = os.path.join(GOLD, 'trade-attribution-v1', 'out', 's3_position_categories_by_segment.csv')

TESTS_SEGMENTS = ('test1', 'test2', 'test3')
WINDOW_START = dtmod.datetime(2026, 5, 6, 0, 0)  # test1 起点; SPLITS test1 20260506
EXPECT_SEG_GROSS = {'test1': 2920.0, 'test2': -15720.0, 'test3': -24880.0}  # 与 S3 逐段核对
EXPECT_TESTS_TOTAL = -37680.0

def parse_dt(s):
    s = s.strip().replace('T', ' ')
    if len(s) == 16:
        s += ':00'
    return dtmod.datetime.fromisoformat(s)

def load_legs(trades_path):
    """持仓腿 = trades.csv 每一行(含 ROLL 续接腿)。返回 {(group,(contract,dir)):[leg]}"""
    legs = defaultdict(list)
    with open(trades_path, newline='') as f:
        for i, r in enumerate(csv.DictReader(f)):
            leg = {
                'leg_id': f"{r['group']}-{r['contract']}-{r['entry_bar']}",
                'group': r['group'], 'contract': r['contract'], 'direction': r['direction'],
                'entry': parse_dt(r['entry_bar']), 'exit': parse_dt(r['exit_bar']),
                'entry_bar': r['entry_bar'], 'exit_bar': r['exit_bar'],
                'exit_reason': r['exit_reason'], 'raw_gross': float(r['raw_gross']),
                'net': float(r['net']), 'row': i,
            }
            legs[(r['group'], (r['contract'], r['direction']))].append(leg)
    for k in legs:
        legs[k].sort(key=lambda l: l['entry'])
    return legs

def holds(leg, t, phase):
    """持仓腿 leg 在 bar t 的指定相位是否持仓(成交时点对齐 S3 fills 模型):
    open_to_close: 入场成交在该 bar open -> 持仓 [e, x)
    close_to_open: 出场成交在该 bar open -> 隔夜相位持仓 (e, x]"""
    if phase == 'open_to_close':
        return leg['entry'] <= t < leg['exit']
    return leg['entry'] < t <= leg['exit']

def classify_intervals(bo_rows, legs, window_start=WINDOW_START):
    """对每根 baseline_only bar(含相位)分类。bo_rows 需含 contract/pos_baseline/
    datetime/phase/gross_diff_cny。返回 (results, stats)。纯函数, 合成检验直接调用。"""
    B = {(c, d): v for (g, (c, d)), v in legs.items() if g == 'baseline'}
    F = {(c, d): v for (g, (c, d)), v in legs.items() if g == 'filtered'}
    results, stats = [], defaultdict(int)
    for r in bo_rows:
        t = parse_dt(r['datetime'])
        phase = r['phase']
        d = str(int(float(r['pos_baseline'])))
        key = (r['contract'], d)
        g = float(r['gross_diff_cny'])
        cands = [L for L in B.get(key, []) if holds(L, t, phase)]
        rec = {'trading_date': r['trading_date'], 'segment': r['segment'], 'phase': phase,
               'contract': r['contract'], 'datetime': r['datetime'], 'direction': d,
               'leg_id': '', 'leg_entry': '', 'leg_exit': '', 'matched_filtered_leg': '',
               'f_entry': '', 'f_exit': '', 'gross_diff_cny': g}
        if len(cands) != 1:
            rec['class'] = 'undetermined'; rec['reason'] = f'no_unique_leg({len(cands)})'
            stats['undetermined_no_unique_leg'] += 1
        else:
            L = cands[0]
            rec['leg_id'] = L['leg_id']; rec['leg_entry'] = L['entry_bar']; rec['leg_exit'] = L['exit_bar']
            if L['entry'] < window_start:
                rec['class'] = 'undetermined'; rec['reason'] = 'cross_segment_truncation'
                stats['undetermined_cross_segment'] += 1
            else:
                fs = F.get(key, [])
                if not fs:
                    rec['class'] = 'absent'; rec['reason'] = 'no_filtered_leg_same_contract_direction'
                    stats['absent'] += 1
                else:
                    ov = [f for f in fs if f['entry'] <= L['exit'] and f['exit'] >= L['entry']]
                    if not ov:
                        rec['class'] = 'undetermined'; rec['reason'] = 'no_overlapping_candidate'
                        stats['undetermined_no_overlap'] += 1
                    elif len(ov) > 1:
                        rec['class'] = 'undetermined'; rec['reason'] = f'multi_candidate({len(ov)})'
                        stats['undetermined_multi'] += 1
                    else:
                        f = ov[0]
                        rec['matched_filtered_leg'] = f['leg_id']
                        rec['f_entry'] = f['entry_bar']; rec['f_exit'] = f['exit_bar']
                        if not holds(f, t, phase):
                            # 滤波该相位无持仓: 按 t 相对其成交区间的位置细分
                            if t <= f['entry'] if phase == 'close_to_open' else t < f['entry']:
                                rec['class'] = 'delayed_entry'; rec['reason'] = 'filtered_not_yet_entered'
                                stats['delayed_entry'] += 1
                            else:
                                rec['class'] = 'early_exit'; rec['reason'] = 'filtered_already_exited'
                                stats['early_exit'] += 1
                        else:
                            rec['class'] = 'undetermined'; rec['reason'] = 'timing_contradiction'
                            stats['undetermined_contradiction'] += 1
        results.append(rec)
    return results, stats

def summarize(results):
    seg = defaultdict(lambda: defaultdict(float))
    cnt = defaultdict(lambda: defaultdict(int))
    for r in results:
        seg[r['segment']][r['class']] += r['gross_diff_cny']
        cnt[r['segment']][r['class']] += 1
    return seg, cnt

def leg_summary(results, legs):
    """每条 baseline 持仓腿的分类汇总(含 ROLL 腿)。"""
    byleg = defaultdict(list)
    for r in results:
        if r['leg_id']:
            byleg[r['leg_id']].append(r)
    B = {(c, d): v for (g, (c, d)), v in legs.items() if g == 'baseline'}
    alllegs = {l['leg_id']: l for v in B.values() for l in v}
    rows = []
    for leg_id, rs in byleg.items():
        L = alllegs[leg_id]
        gcls = defaultdict(float); gcnt = defaultdict(int)
        for r in rs:
            gcls[r['class']] += r['gross_diff_cny']; gcnt[r['class']] += 1
        main_cls = max(gcls, key=lambda k: abs(gcls[k])) if gcls else 'undetermined'
        frec = next((r for r in rs if r['matched_filtered_leg']), None)
        delay_min = ''
        if frec:
            delay_min = round((parse_dt(frec['f_entry']) - L['entry']).total_seconds() / 60.0, 1)
        rows.append({'leg_id': leg_id, 'contract': L['contract'], 'direction': L['direction'],
                     'entry_bar': L['entry_bar'], 'exit_bar': L['exit_bar'],
                     'exit_reason': L['exit_reason'], 'leg_raw_gross_all': L['raw_gross'],
                     'main_class': main_cls, 'bo_gross': round(sum(gcls.values()), 2),
                     'bars': len(rs),
                     'gross_delayed_entry': round(gcls.get('delayed_entry', 0.0), 2),
                     'gross_early_exit': round(gcls.get('early_exit', 0.0), 2),
                     'gross_absent': round(gcls.get('absent', 0.0), 2),
                     'gross_undetermined': round(gcls.get('undetermined', 0.0), 2),
                     'matched_filtered_leg': frec['matched_filtered_leg'] if frec else '',
                     'f_entry': frec['f_entry'] if frec else '', 'f_exit': frec['f_exit'] if frec else '',
                     'delay_entry_min': delay_min})
    rows.sort(key=lambda r: r['bo_gross'])
    return rows

def sensitivity(results, legs, window_start=WINDOW_START):
    """两种替代口径的毛利差变动:
    alt_noov_after_delayed: 无重叠但全部滤波候选在该腿结束之后 -> 改判 delayed_entry
    alt_multi_nearest:      多重叠候选 -> 取与腿区间最接近的一条按原规则细分
    """
    B = {(c, d): v for (g, (c, d)), v in legs.items() if g == 'baseline'}
    F = {(c, d): v for (g, (c, d)), v in legs.items() if g == 'filtered'}
    alt1 = defaultdict(float); alt2 = defaultdict(float)
    for r in results:
        if r['class'] != 'undetermined':
            alt1[r['class']] += r['gross_diff_cny']; alt2[r['class']] += r['gross_diff_cny']
            continue
        t = parse_dt(r['datetime']); d = r['direction']; key = (r['contract'], d)
        g = r['gross_diff_cny']
        cands = [L for L in B.get(key, []) if L['entry'] < t <= L['exit']]  # 持仓时间: (信号bar, 退出信号bar]
        fs = F.get(key, [])
        # alt1: no_overlapping_candidate 且 min(f.entry) >= L.exit -> delayed
        a1 = r['class']; a2 = r['class']
        if r['reason'] == 'no_overlapping_candidate' and len(cands) == 1 and fs:
            L = cands[0]
            if min(f['entry'] for f in fs) >= L['exit']:
                a1 = 'delayed_entry' if t <= min(f['entry'] for f in fs) else r['class']
        if r['reason'].startswith('multi_candidate') and len(cands) == 1 and fs:
            L = cands[0]
            ov = [f for f in fs if f['entry'] <= L['exit'] and f['exit'] >= L['entry']]
            if ov:
                f = min(ov, key=lambda f: abs((f['entry'] - L['entry']).total_seconds()) + abs((f['exit'] - L['exit']).total_seconds()))
                if not holds(f, t, r['phase']):
                    a2 = ('delayed_entry' if (t <= f['entry'] if r['phase'] == 'close_to_open' else t < f['entry'])
                          else 'early_exit')
        alt1[a1] += g; alt2[a2] += g
    return {'alt_noov_after_delayed': dict(alt1), 'alt_multi_nearest': dict(alt2)}

def expect(cond, msg):
    if not cond:
        print(f'ASSERT FAIL: {msg}', file=sys.stderr)
        sys.exit(1)

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--outdir', default=os.path.join(os.path.dirname(os.path.abspath(__file__)), 'out'))
    a = ap.parse_args()
    os.makedirs(a.outdir, exist_ok=True)

    legs = load_legs(TRADES)
    with open(INTERVALS, newline='') as f:
        bo = [r for r in csv.DictReader(f)
              if r['category'] == 'baseline_only' and r['segment'] in TESTS_SEGMENTS]
    print(f'baseline_only tests bars: {len(bo)}')

    results, stats = classify_intervals(bo, legs)
    seg, cnt = summarize(results)

    # ---- 严格回加: 每段及 tests 分类合计必须回到 S3 的 baseline_only 毛差 ----
    ref = defaultdict(float)
    with open(SEGREF, newline='') as f:
        for r in csv.DictReader(f):
            ref[(r['segment'], r['category'])] += float(r['delta_gross'])
    for s in TESTS_SEGMENTS:
        tot = sum(seg[s].values())
        expect(abs(tot - EXPECT_SEG_GROSS[s]) < 0.01,
               f'{s} class sum {tot} != expected {EXPECT_SEG_GROSS[s]}')
        expect(abs(tot - ref[(s, 'baseline_only')]) < 0.01,
               f'{s} != s3_position_categories_by_segment')
    tests_total = sum(sum(seg[s].values()) for s in TESTS_SEGMENTS)
    expect(abs(tests_total - EXPECT_TESTS_TOTAL) < 0.01,
           f'tests total {tests_total} != {EXPECT_TESTS_TOTAL}')
    expect(stats['undetermined_no_unique_leg'] == 0, '存在无法唯一映射持仓腿的 bar')
    print('assertions OK: per-segment & tests -37,680 tie; unique leg mapping for all bars')
    print('stats:', dict(stats))

    # ---- 输出 ----
    fields = ['trading_date', 'segment', 'phase', 'contract', 'datetime', 'direction',
              'leg_id', 'leg_entry', 'leg_exit', 'matched_filtered_leg', 'f_entry', 'f_exit',
              'class', 'reason', 'gross_diff_cny']
    with open(os.path.join(a.outdir, 'bo_interval_classification.csv'), 'w', newline='') as f:
        w = csv.DictWriter(f, fieldnames=fields); w.writeheader()
        for r in results: w.writerow({k: r[k] for k in fields})

    with open(os.path.join(a.outdir, 'bo_class_summary_by_segment.csv'), 'w', newline='') as f:
        w = csv.writer(f); w.writerow(['segment', 'class', 'bars', 'gross_cny'])
        for s in TESTS_SEGMENTS:
            for c in sorted(seg[s]):
                w.writerow([s, c, cnt[s][c], round(seg[s][c], 2)])

    tests_cls = defaultdict(float); tests_cnt = defaultdict(int)
    for s in TESTS_SEGMENTS:
        for c, v in seg[s].items(): tests_cls[c] += v
        for c, n in cnt[s].items(): tests_cnt[c] += n
    with open(os.path.join(a.outdir, 'bo_class_summary_tests.csv'), 'w', newline='') as f:
        w = csv.writer(f); w.writerow(['class', 'bars', 'gross_cny', 'share_of_minus37680_pct'])
        for c in sorted(tests_cls):
            w.writerow([c, tests_cnt[c], round(tests_cls[c], 2),
                        round(tests_cls[c] / EXPECT_TESTS_TOTAL * 100, 2)])
        w.writerow(['TOTAL', sum(tests_cnt.values()), round(sum(tests_cls.values()), 2), 100.0])

    lsum = leg_summary(results, legs)
    with open(os.path.join(a.outdir, 'bo_leg_summary.csv'), 'w', newline='') as f:
        w = csv.DictWriter(f, fieldnames=list(lsum[0].keys())); w.writeheader()
        for r in lsum: w.writerow(r)

    sens = sensitivity(results, legs)
    with open(os.path.join(a.outdir, 'bo_sensitivity.csv'), 'w', newline='') as f:
        w = csv.writer(f); w.writerow(['scenario', 'class', 'gross_cny'])
        for sc, d in sens.items():
            for c in sorted(d): w.writerow([sc, c, round(d[c], 2)])

    top = sorted(lsum, key=lambda r: -abs(r['bo_gross']))[:12]
    with open(os.path.join(a.outdir, 'bo_top_cases.csv'), 'w', newline='') as f:
        w = csv.DictWriter(f, fieldnames=list(lsum[0].keys())); w.writeheader()
        for r in top: w.writerow(r)

    summary = {'tests_total_gross': round(tests_total, 2),
               'expected': EXPECT_TESTS_TOTAL,
               'per_segment': {s: round(sum(seg[s].values()), 2) for s in TESTS_SEGMENTS},
               'class_tests': {c: {'bars': tests_cnt[c], 'gross': round(tests_cls[c], 2)}
                               for c in sorted(tests_cls)},
               'stats': dict(stats), 'n_bars': len(results),
               'n_legs': len(lsum), 'sensitivity': sens}
    with open(os.path.join(a.outdir, 'bo_summary.json'), 'w') as f:
        json.dump(summary, f, ensure_ascii=False, indent=2)
    print(json.dumps(summary['class_tests'], ensure_ascii=False))

if __name__ == '__main__':
    main()
