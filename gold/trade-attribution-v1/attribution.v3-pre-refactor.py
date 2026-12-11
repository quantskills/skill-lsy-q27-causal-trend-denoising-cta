#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""trade-attribution-v1 步骤1-3：分段毛净差 / 逐日贡献 / 持仓区间分类归因。
只读冻结输入；--outdir 输出中间表。所有汇总断言失败退出非0。不用残差凑账。"""
import csv
import json
import os
import sys
from collections import defaultdict

HERE = os.path.dirname(os.path.abspath(__file__))
GOLD = os.path.normpath(os.path.join(HERE, ".."))
OUT = sys.argv[sys.argv.index("--outdir") + 1] if "--outdir" in sys.argv \
    else os.path.join(HERE, "out")
sys.path.insert(0, os.path.join(GOLD, "backtest"))
from runner import SPLITS, segment_of, parse_dt, MULT, INITIAL_CNY  # noqa: E402

FAILS = []


def expect(name, ok, detail=""):
    print(f"[{'PASS' if ok else 'FAIL'}] {name}" + ("" if ok else f" -> {detail}"))
    if not ok:
        FAILS.append(f"{name}: {detail}")


def load(name):
    return list(csv.DictReader(open(os.path.join(GOLD, "backtest", "out", name))))


def main():
    os.makedirs(OUT, exist_ok=True)
    equity = load("equity.csv")
    fills = load("fills.csv")
    bars = list(csv.DictReader(open(
        os.path.join(GOLD, "data/supplement/mapped-candidate-bars-v2.csv"))))

    # ---------- S1/S2 逐日（先各自group对前日末权益做差，首日基数1e6） ----------
    day_end = defaultdict(dict)
    tds = []
    for r in equity:
        td = r["trading_date"]
        if td not in day_end:
            tds.append(td)
        day_end[td][r["group"]] = float(r["equity"])
    day_cost = defaultdict(lambda: defaultdict(float))
    for f in fills:
        c = day_cost[f["trading_date"]]
        c[f["group"] + "_fee"] += float(f["fee"])
        c[f["group"] + "_slip"] += float(f["slip_cny"])
    rows2, seg_acc = [], {s[0]: defaultdict(float) for s in SPLITS}
    prev_end = {"baseline": INITIAL_CNY, "filtered": INITIAL_CNY}
    for td in tds:
        d = day_end[td]
        d_net = (d["filtered"] - prev_end["filtered"]) - (d["baseline"] - prev_end["baseline"])
        c = day_cost[td]
        d_fee = c["filtered_fee"] - c["baseline_fee"]
        d_slip = c["filtered_slip"] - c["baseline_slip"]
        d_gross = d_net + d_fee + d_slip  # 恒等式；与观察者daily口径一致(net+fee+slip)
        seg = segment_of(td) or "?"
        for k, v in (("gross", d_gross), ("fee", d_fee), ("slip", d_slip), ("net", d_net)):
            seg_acc[seg][k] += v
        rows2.append({"segment": seg, "trading_date": td,
                      "delta_gross": round(d_gross, 2), "delta_fee": round(d_fee, 2),
                      "delta_slip": round(d_slip, 2), "delta_net": round(d_net, 2)})
        prev_end = dict(d)
    # 与观察者 observer-daily.csv 逐日对齐（按其 (td) 聚合所有合约行）
    obs = os.path.join(GOLD, "evidence/trade-attribution-v1/observer-daily.csv")
    if os.path.exists(obs):
        od = defaultdict(lambda: [0.0, 0.0, 0.0, 0.0])
        for r in csv.DictReader(open(obs)):
            k = od[r["trading_date"]]
            k[0] += float(r["delta_gross"]); k[1] += float(r["delta_fee"])
            k[2] += float(r["delta_slip"]); k[3] += float(r["delta_net"])
        mis = [td for td in tds
               if any(abs(od[td][i] - v) > 0.51 for i, v in
                      enumerate((rows2[tds.index(td)]["delta_gross"],
                                 rows2[tds.index(td)]["delta_fee"],
                                 rows2[tds.index(td)]["delta_slip"],
                                 rows2[tds.index(td)]["delta_net"])))]
        expect("S2 逐日与observer-daily对齐", not mis, f"mismatch_days={mis[:5]}")
    with open(os.path.join(OUT, "s2_daily_attribution.csv"), "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows2[0].keys()))
        w.writeheader()
        w.writerows(rows2)
    # S1 分段汇总
    exp_seg = {"dev": (None, 34490.0), "test1": (None, 14830.0),
               "test2": (None, -13460.0), "test3": (None, -25300.0)}
    seg_rows = []
    for seg, _, _ in SPLITS:
        a = seg_acc[seg]
        seg_rows.append({"segment": seg, "gross_diff": round(a["gross"], 2),
                         "fee_diff": round(a["fee"], 2), "slip_diff": round(a["slip"], 2),
                         "net_diff": round(a["net"], 2)})
        if seg in exp_seg:
            expect(f"S1 {seg} 净差", abs(a["net"] - exp_seg[seg][1]) < 1,
                   f"got {a['net']:.2f}")
    tests = sum(seg_acc[s]["net"] for s in ("test1", "test2", "test3"))
    overall = sum(seg_acc[s]["net"] for s, _, _ in SPLITS)
    expect("S1 tests净差 -23930", abs(tests + 23930) < 1, f"got {tests:.2f}")
    expect("S1 overall +10560", abs(overall - 10560) < 1, f"got {overall:.2f}")
    with open(os.path.join(OUT, "s1_segment_attribution.csv"), "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(seg_rows[0].keys()))
        w.writeheader()
        w.writerows(seg_rows)
        w.writerow({"segment": "tests", "gross_diff": round(sum(seg_acc[s]['gross'] for s in ('test1','test2','test3')),2),
                    "fee_diff": round(sum(seg_acc[s]['fee'] for s in ('test1','test2','test3')),2),
                    "slip_diff": round(sum(seg_acc[s]['slip'] for s in ('test1','test2','test3')),2),
                    "net_diff": round(tests,2)})
        w.writerow({"segment": "overall", "gross_diff": round(sum(a['gross'] for a in seg_acc.values()),2),
                    "fee_diff": round(sum(a['fee'] for a in seg_acc.values()),2),
                    "slip_diff": round(sum(a['slip'] for a in seg_acc.values()),2),
                    "net_diff": round(overall,2)})
    # 最佳/最差10测试日
    test_rows = [r for r in rows2 if r["segment"] in ("test1", "test2", "test3")]
    best = sorted(test_rows, key=lambda r: r["delta_net"], reverse=True)[:10]
    worst = sorted(test_rows, key=lambda r: r["delta_net"])[:10]
    with open(os.path.join(OUT, "s2_best_worst_test_days.csv"), "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["rank", "kind", "trading_date", "segment", "delta_net"])
        for i, r in enumerate(best):
            w.writerow([i + 1, "best", r["trading_date"], r["segment"], r["delta_net"]])
        for i, r in enumerate(worst):
            w.writerow([i + 1, "worst", r["trading_date"], r["segment"], r["delta_net"]])

    # ---------- S3 持仓区间分类（旧仓隔夜用prev仓位；两价格相位分别分类） ----------
    fbg = defaultdict(list)
    for f in fills:
        fbg[(f["group"], f["contract"])].append(f)
    for k in fbg:
        fbg[k].sort(key=lambda x: parse_dt(x["datetime"]))

    def positions(group):
        out = {}
        for (g, c), fl in fbg.items():
            if g != group:
                continue
            p = 0
            for x in fl:
                dt = parse_dt(x["datetime"])
                p += int(x["direction"]) if x["side"] == "OPEN" else -int(x["direction"])
                out[(c, dt)] = p
        return out

    bpos, fpos = positions("baseline"), positions("filtered")
    bar_by_c = defaultdict(list)
    for b in bars:
        bar_by_c[b["symbol"]].append(b)
    for c in bar_by_c:
        bar_by_c[c].sort(key=lambda x: parse_dt(x["datetime"]))

    def cls(pb, pf):
        if pb == 0 and pf == 0:
            return "both_flat"
        sb, sf = (pb > 0) - (pb < 0), (pf > 0) - (pf < 0)
        if sb == sf and sb != 0:
            return "same_position"
        if pb != 0 and pf == 0:
            return "baseline_only"
        if pb == 0 and pf != 0:
            return "filtered_only"
        return "opposite"

    cat = defaultdict(float)          # (phase, category) -> gross diff
    cat_seg = defaultdict(lambda: defaultdict(float))
    bar_rows = []                     # S3 逐bar两相位明细
    sess_gross = defaultdict(float)   # (td, contract, session) -> gross diff
    contracts = sorted({k[0] for k in bpos} | {k[0] for k in fpos})
    for c in contracts:
        seq = bar_by_c.get(c, [])
        prev_close = None
        prev_b = prev_f = 0
        for b in seq:
            dt = parse_dt(b["datetime"])
            o, cl = float(b["open"]), float(b["close"])
            seg = segment_of(b["trading_date"]) or "?"
            pb = bpos.get((c, dt), prev_b)
            pf = fpos.get((c, dt), prev_f)
            if prev_close is not None:
                g = (prev_f - prev_b) * (o - prev_close) * MULT   # 旧仓隔夜：prev仓位
                k1 = ("close_to_open", cls(prev_b, prev_f))
                cat[k1] += g
                cat_seg[seg][k1] += g
                bar_rows.append([td_seg := b["trading_date"], c, b["datetime"], seg,
                                 "close_to_open", prev_b, prev_f, k1[1],
                                 prev_close, o, round(g, 2)])
                h = parse_dt(b["datetime"]).hour
                sess_gross[(b["trading_date"], c, "night" if (h >= 21 or h < 9) else "day")] += g
            g2 = (pf - pb) * (cl - o) * MULT                       # 本open成交后->本close
            k2 = ("open_to_close", cls(pb, pf))
            cat[k2] += g2
            cat_seg[seg][k2] += g2
            bar_rows.append([b["trading_date"], c, b["datetime"], seg,
                             "open_to_close", pb, pf, k2[1], o, cl, round(g2, 2)])
            h2 = parse_dt(b["datetime"]).hour
            sess_gross[(b["trading_date"], c, "night" if (h2 >= 21 or h2 < 9) else "day")] += g2
            prev_close = cl
            prev_b, prev_f = pb, pf
        # 换月旧仓：最后一根mapped close -> roll open（raw_open=merged原始开盘价）
        roll_closes = [f for f in fbg.get(("baseline", c), [])
                       if f["reason"] == "ROLL" and f["side"] == "CLOSE"]
        for f in roll_closes:
            dt = parse_dt(f["datetime"])
            prev = [b for b in seq if parse_dt(b["datetime"]) < dt]
            if not prev:
                continue
            pcl = float(prev[-1]["close"])
            ro = float(f["raw_open"])
            seg = segment_of(f["trading_date"]) or "?"
            pb = bpos.get((c, parse_dt(prev[-1]["datetime"])), 0)
            pf = fpos.get((c, parse_dt(prev[-1]["datetime"])), 0)
            g = (pf - pb) * (ro - pcl) * MULT
            k1 = ("close_to_open", cls(pb, pf))
            cat[k1] += g
            cat_seg[seg][k1] += g
            bar_rows.append([f["trading_date"], c, f["datetime"], seg,
                             "close_to_open(roll gap)", pb, pf, k1[1], pcl, ro, round(g, 2)])
            hr = dt.hour
            sess_gross[(f["trading_date"], c, "night" if (hr >= 21 or hr < 9) else "day")] += g
    with open(os.path.join(OUT, "s3_bar_intervals.csv"), "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["trading_date", "contract", "datetime", "segment", "phase",
                    "pos_baseline", "pos_filtered", "category",
                    "price_from", "price_to", "gross_diff_cny"])
        w.writerows(bar_rows)
    # S2 合约×时段毛差 + 费滑（net=gross-fee-slip 与逐日对齐）
    sess_cost = defaultdict(lambda: defaultdict(float))
    for f in fills:
        h = parse_dt(f["datetime"]).hour
        key = (f["trading_date"], f["contract"],
               "night" if (h >= 21 or h < 9) else "day")
        sess_cost[key][f["group"] + "_fee"] += float(f["fee"])
        sess_cost[key][f["group"] + "_slip"] += float(f["slip_cny"])
    with open(os.path.join(OUT, "s2_daily_contract_session.csv"), "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["trading_date", "segment", "contract", "session",
                    "gross_diff", "fee_diff", "slip_diff", "net_diff"])
        for key in sorted(sess_cost.keys() | sess_gross.keys()):
            td, c, ss = key
            g = sess_gross.get(key, 0.0)
            d = sess_cost.get(key, {})
            fd = d.get("filtered_fee", 0.0) - d.get("baseline_fee", 0.0)
            sd = d.get("filtered_slip", 0.0) - d.get("baseline_slip", 0.0)
            w.writerow([td, segment_of(td) or "", c, ss, round(g, 2), round(fd, 2),
                        round(sd, 2), round(g - fd - sd, 2)])
    rows3 = []
    for phase in ("close_to_open", "open_to_close"):
        for category in ("same_position", "baseline_only", "filtered_only",
                         "opposite", "both_flat"):
            rows3.append({"segment": "ALL", "phase": phase, "category": category,
                          "delta_gross": round(cat[(phase, category)], 2)})
    with open(os.path.join(OUT, "s3_position_categories.csv"), "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows3[0].keys()))
        w.writeheader()
        w.writerows(rows3)
    with open(os.path.join(OUT, "s3_position_categories_by_segment.csv"), "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["segment", "phase", "category", "delta_gross"])
        for seg in (s[0] for s in SPLITS):
            for phase in ("close_to_open", "open_to_close"):
                for category in ("same_position", "baseline_only", "filtered_only",
                                 "opposite", "both_flat"):
                    w.writerow([seg, phase, category,
                                round(cat_seg[seg][(phase, category)], 2)])
    tot_gross = sum(cat.values())
    s1_gross_total = sum(seg_acc[s[0]]['gross'] for s in SPLITS)
    expect("S3 总毛差=S1总毛差(=总净差+费差+滑点差)",
           abs(tot_gross - s1_gross_total) < 1,
           f"S3={tot_gross:.2f} S1={s1_gross_total:.2f}")
    # 测试期分类对齐观察者
    obs_t = {"baseline_only": -37680.0, "filtered_only": 14360.0,
             "opposite": -4000.0, "same_position": 0.0}
    for category, want in obs_t.items():
        got = sum(cat_seg[s][(ph, category)] for s in ("test1", "test2", "test3")
                  for ph in ("close_to_open", "open_to_close"))
        expect(f"S3 tests {category}={want}", abs(got - want) < 1, f"got {got:.2f}")
    # 全表对齐 observer-position-categories.csv
    obs3 = os.path.join(GOLD, "evidence/trade-attribution-v1/observer-position-categories.csv")
    if os.path.exists(obs3):
        mis3 = []
        o3 = {(r["segment"], r["phase"], r["category"]): float(r["delta_gross"])
              for r in csv.DictReader(open(obs3))}
        for seg in [x[0] for x in SPLITS] + ["ALL"]:
            for phase in ("close_to_open", "open_to_close"):
                for category in ("same_position", "baseline_only", "filtered_only",
                                 "opposite", "both_flat"):
                    if seg == "ALL":
                        got = cat[(phase, category)]
                    else:
                        got = cat_seg[seg][(phase, category)]
                    if seg == "ALL":
                        want = sum(v for (s2, p2, c2), v in o3.items()
                                   if p2 == phase and c2 == category)
                    else:
                        want = o3.get((seg, phase, category), 0.0)
                    if want is None or abs(got - want) > 1:
                        mis3.append((seg, phase, category, got, want))
        expect("S3 分类与observer-position-categories对齐", not mis3, f"mis={mis3[:5]}")

    summary = {"s1_segments": {r["segment"]: r["net_diff"] for r in seg_rows},
               "tests_net": round(tests, 2), "overall_net": round(overall, 2),
               "s3_categories": {f"{p}|{c}": round(v, 2) for (p, c), v in cat.items()},
               "fails": FAILS}
    json.dump(summary, open(os.path.join(OUT, "attribution_summary.json"), "w"),
              ensure_ascii=False, indent=1)
    if FAILS:
        print(f"\n{len(FAILS)} FAILURES")
        return 1
    print("\nALL PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
