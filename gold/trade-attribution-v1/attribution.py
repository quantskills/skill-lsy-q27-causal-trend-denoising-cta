#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""trade-attribution-v1 步骤1-3 v3（函数化，供合成检查直接调用）。
S1 逐日：各group对前日末权益做差(首日基数1e6)再求filtered-baseline，trading_date归属分段。
S3：真实成交事件两相位分类；旧仓隔夜用prev仓位；roll gap用ROLL CLOSE方向定位持仓，
并以merged原始行情核对raw_open。断言失败退出非0。"""
import csv
import json
import os
import sys
from collections import defaultdict

HERE = os.path.dirname(os.path.abspath(__file__))
GOLD = os.path.normpath(os.path.join(HERE, ".."))
sys.path.insert(0, os.path.join(GOLD, "backtest"))
from runner import SPLITS, segment_of, parse_dt, MULT, INITIAL_CNY  # noqa: E402


def load_out(name):
    return list(csv.DictReader(open(os.path.join(GOLD, "backtest", "out", name))))


def daily_attribution(equity_rows, fills_rows):
    """-> (rows2, seg_acc, tds)。rows2 逐日四项差；seg_acc[seg][k] 分段累计。"""
    day_end = defaultdict(dict)
    tds = []
    for r in equity_rows:
        td = r["trading_date"]
        if td not in day_end:
            tds.append(td)
        day_end[td][r["group"]] = float(r["equity"])
    day_cost = defaultdict(lambda: defaultdict(float))
    for f in fills_rows:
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
        d_gross = d_net + d_fee + d_slip
        seg = segment_of(td) or "?"
        for k, v in (("gross", d_gross), ("fee", d_fee), ("slip", d_slip), ("net", d_net)):
            seg_acc[seg][k] += v
        rows2.append({"segment": seg, "trading_date": td,
                      "delta_gross": round(d_gross, 2), "delta_fee": round(d_fee, 2),
                      "delta_slip": round(d_slip, 2), "delta_net": round(d_net, 2)})
        prev_end = dict(d)
    return rows2, seg_acc, tds


def position_categories(fills_rows, bars_rows, merged_rows=None):
    """-> (cat, cat_seg, bar_rows, roll_rows)。
    cat[(phase, category)] 毛差；bar_rows 逐bar两相位明细；roll_rows 换月gap明细(含持仓)。"""
    def cls(pb, pf):
        if pb == 0 and pf == 0:
            return "both_flat"
        sb, sf = (pb > 0) - (pb < 0), (pf > 0) - (pf < 0)
        if sb == sf and sb != 0:
            return "same_position"
        return "baseline_only" if pf == 0 else "filtered_only" if pb == 0 else "opposite"

    fbg = defaultdict(list)
    for f in fills_rows:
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
    for b in bars_rows:
        bar_by_c[b["symbol"]].append(b)
    for c in bar_by_c:
        bar_by_c[c].sort(key=lambda x: parse_dt(x["datetime"]))
    merged_open = {}
    if merged_rows:
        for m in merged_rows:
            merged_open[(m["symbol"], parse_dt(m["datetime"]))] = float(m["open"])

    cat = defaultdict(float)
    cat_seg = defaultdict(lambda: defaultdict(float))
    bar_rows, roll_rows = [], []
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
                g = (prev_f - prev_b) * (o - prev_close) * MULT
                k1 = ("close_to_open", cls(prev_b, prev_f))
                cat[k1] += g
                cat_seg[seg][k1] += g
                bar_rows.append([b["trading_date"], c, b["datetime"], seg,
                                 "close_to_open", prev_b, prev_f, k1[1],
                                 prev_close, o, round(g, 2)])
            g2 = (pf - pb) * (cl - o) * MULT
            k2 = ("open_to_close", cls(pb, pf))
            cat[k2] += g2
            cat_seg[seg][k2] += g2
            bar_rows.append([b["trading_date"], c, b["datetime"], seg,
                             "open_to_close", pb, pf, k2[1], o, cl, round(g2, 2)])
            prev_close = cl
            prev_b, prev_f = pb, pf
        # 换月旧仓gap：持仓 = 该合约该时刻ROLL CLOSE腿方向（CLOSE腿direction=持仓方向）
        for gname, posmap in (("baseline", bpos), ("filtered", fpos)):
            pass
        roll_closes = [f for f in fbg.get(("baseline", c), [])
                       if f["reason"] == "ROLL" and f["side"] == "CLOSE"]
        for f in roll_closes:
            dt = parse_dt(f["datetime"])
            prev = [b for b in seq if parse_dt(b["datetime"]) < dt]
            if not prev:
                continue
            pcl = float(prev[-1]["close"])
            ro = float(f["raw_open"])
            if merged_rows:
                mo = merged_open.get((c, dt))
                assert mo is not None and abs(mo - ro) < 1e-6, \
                    f"merged open mismatch {c} {dt}: {mo} vs {ro}"
            bf = f
            ff = next((x for x in fbg.get(("filtered", c), [])
                       if x["reason"] == "ROLL" and x["side"] == "CLOSE"
                       and parse_dt(x["datetime"]) == dt), None)
            pb = int(bf["direction"])           # ROLL CLOSE前持仓=该腿direction
            pf = int(ff["direction"]) if ff else 0
            seg = segment_of(f["trading_date"]) or "?"
            g = (pf - pb) * (ro - pcl) * MULT
            k1 = ("close_to_open", cls(pb, pf))
            cat[k1] += g
            cat_seg[seg][k1] += g
            bar_rows.append([f["trading_date"], c, f["datetime"], seg,
                             "close_to_open(roll gap)", pb, pf, k1[1], pcl, ro, round(g, 2)])
            roll_rows.append([f["trading_date"], c, f["datetime"], pb, pf,
                              pcl, ro, round(g, 2)])
    return cat, cat_seg, bar_rows, roll_rows


def main():
    OUT = sys.argv[sys.argv.index("--outdir") + 1] if "--outdir" in sys.argv \
        else os.path.join(HERE, "out")
    os.makedirs(OUT, exist_ok=True)
    FAILS = []

    def expect(name, ok, detail=""):
        print(f"[{'PASS' if ok else 'FAIL'}] {name}" + ("" if ok else f" -> {detail}"))
        if not ok:
            FAILS.append(f"{name}: {detail}")

    equity = load_out("equity.csv")
    fills = load_out("fills.csv")
    bars = list(csv.DictReader(open(
        os.path.join(GOLD, "data/supplement/mapped-candidate-bars-v2.csv"))))
    merged = list(csv.DictReader(open(
        os.path.join(GOLD, "data/supplement/merged-contract-bars-v1.csv"))))

    rows2, seg_acc, tds = daily_attribution(equity, fills)
    obs = os.path.join(GOLD, "evidence/trade-attribution-v1/observer-daily.csv")
    if os.path.exists(obs):
        od = defaultdict(lambda: [0.0] * 4)
        for r in csv.DictReader(open(obs)):
            k = od[r["trading_date"]]
            k[0] += float(r["delta_gross"]); k[1] += float(r["delta_fee"])
            k[2] += float(r["delta_slip"]); k[3] += float(r["delta_net"])
        idx = {r["trading_date"]: r for r in rows2}
        mis = [td for td in tds
               if any(abs(od[td][i] - float(idx[td][c])) > 0.51
                      for i, c in enumerate(("delta_gross", "delta_fee",
                                             "delta_slip", "delta_net")))]
        expect("S2 逐日与observer-daily对齐", not mis, f"mismatch={mis[:5]}")
    with open(os.path.join(OUT, "s2_daily_attribution.csv"), "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows2[0].keys()))
        w.writeheader()
        w.writerows(rows2)
    exp_seg = {"dev": 34490.0, "test1": 14830.0, "test2": -13460.0, "test3": -25300.0}
    seg_rows = []
    for seg, _, _ in SPLITS:
        a = seg_acc[seg]
        seg_rows.append({"segment": seg, "gross_diff": round(a["gross"], 2),
                         "fee_diff": round(a["fee"], 2), "slip_diff": round(a["slip"], 2),
                         "net_diff": round(a["net"], 2)})
        if seg in exp_seg:
            expect(f"S1 {seg} 净差", abs(a["net"] - exp_seg[seg]) < 1, f"got {a['net']:.2f}")
    tests = sum(seg_acc[s]["net"] for s in ("test1", "test2", "test3"))
    overall = sum(seg_acc[s]["net"] for s, _, _ in SPLITS)
    expect("S1 tests净差 -23930", abs(tests + 23930) < 1, f"got {tests:.2f}")
    expect("S1 overall +10560", abs(overall - 10560) < 1, f"got {overall:.2f}")
    with open(os.path.join(OUT, "s1_segment_attribution.csv"), "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(seg_rows[0].keys()))
        w.writeheader()
        w.writerows(seg_rows)
        for name, sl in (("tests", ("test1", "test2", "test3")), ("overall", None)):
            keys = sl or [s[0] for s in SPLITS]
            w.writerow({"segment": name,
                        "gross_diff": round(sum(seg_acc[k]["gross"] for k in keys), 2),
                        "fee_diff": round(sum(seg_acc[k]["fee"] for k in keys), 2),
                        "slip_diff": round(sum(seg_acc[k]["slip"] for k in keys), 2),
                        "net_diff": round(sum(seg_acc[k]["net"] for k in keys), 2)})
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

    # ---------- S3 ----------
    cat, cat_seg, bar_rows, roll_rows = position_categories(fills, bars, merged)
    expect("S3 roll gap持仓=实际(0114 -1/-1, 0720/0914 1/1)",
           {(r[1], r[2]): (r[3], r[4]) for r in roll_rows} ==
           {("AU2602.SHF", "2026-01-13 21:05:00"): (-1, -1),
            ("AU2608.SHF", "2026-07-17 21:05:00"): (1, 1),
            ("AU2610.SHF", "2026-09-11 21:05:00"): (1, 1)},
           str(roll_rows))
    with open(os.path.join(OUT, "s3_roll_gaps.csv"), "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["trading_date", "contract", "datetime", "pos_b", "pos_f",
                    "prev_close", "roll_open", "gross_diff"])
        w.writerows(roll_rows)
    with open(os.path.join(OUT, "s3_bar_intervals.csv"), "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["trading_date", "contract", "datetime", "segment", "phase",
                    "pos_baseline", "pos_filtered", "category",
                    "price_from", "price_to", "gross_diff_cny"])
        w.writerows(bar_rows)
    sess_gross = defaultdict(float)
    for r in bar_rows:
        h = parse_dt(r[2]).hour
        sess_gross[(r[0], r[1], "night" if (h >= 21 or h < 9) else "day")] += float(r[10])
    sess_cost = defaultdict(lambda: defaultdict(float))
    for f in fills:
        h = parse_dt(f["datetime"]).hour
        key = (f["trading_date"], f["contract"], "night" if (h >= 21 or h < 9) else "day")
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
    # 时段表与逐日对齐
    day_from_sess = defaultdict(float)
    for r in csv.DictReader(open(os.path.join(OUT, "s2_daily_contract_session.csv"))):
        day_from_sess[r["trading_date"]] += float(r["net_diff"])
    mis_s = [r["trading_date"] for r in rows2
             if abs(day_from_sess[r["trading_date"]] - float(r["delta_net"])) > 0.51]
    expect("S2 合约×时段表与逐日对齐", not mis_s, str(mis_s[:5]))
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
        for seg in [s[0] for s in SPLITS]:
            for phase in ("close_to_open", "open_to_close"):
                for category in ("same_position", "baseline_only", "filtered_only",
                                 "opposite", "both_flat"):
                    w.writerow([seg, phase, category,
                                round(cat_seg[seg][(phase, category)], 2)])
    tot_gross = sum(cat.values())
    s1_gross_total = sum(seg_acc[s[0]]["gross"] for s in SPLITS)
    expect("S3 总毛差=S1总毛差", abs(tot_gross - s1_gross_total) < 1,
           f"S3={tot_gross:.2f} S1={s1_gross_total:.2f}")
    for category, want in (("baseline_only", -37680.0), ("filtered_only", 14360.0),
                           ("opposite", -4000.0), ("same_position", 0.0)):
        got = sum(cat_seg[s][(ph, category)] for s in ("test1", "test2", "test3")
                  for ph in ("close_to_open", "open_to_close"))
        expect(f"S3 tests {category}={want}", abs(got - want) < 1, f"got {got:.2f}")
    obs3 = os.path.join(GOLD, "evidence/trade-attribution-v1/observer-position-categories.csv")
    if os.path.exists(obs3):
        o3 = {(r["segment"], r["phase"], r["category"]): float(r["delta_gross"])
              for r in csv.DictReader(open(obs3))}
        mis3 = []
        for seg in [s[0] for s in SPLITS] + ["ALL"]:
            for phase in ("close_to_open", "open_to_close"):
                for category in ("same_position", "baseline_only", "filtered_only",
                                 "opposite", "both_flat"):
                    want = sum(v for (s2, p2, c2), v in o3.items()
                               if p2 == phase and c2 == category) if seg == "ALL" \
                        else o3.get((seg, phase, category), 0.0)
                    got = cat[(phase, category)] if seg == "ALL" \
                        else cat_seg[seg][(phase, category)]
                    if abs(got - want) > 1:
                        mis3.append((seg, phase, category, round(got, 2), want))
        expect("S3 分类与observer-position-categories对齐", not mis3, f"mis={mis3[:5]}")

    summary = {"s1_segments": {r["segment"]: r["net_diff"] for r in seg_rows},
               "tests_net": round(tests, 2), "overall_net": round(overall, 2),
               "s3_categories": {f"{p}|{c}": round(v, 2) for (p, c), v in cat.items()},
               "roll_gaps": roll_rows, "fails": FAILS}
    json.dump(summary, open(os.path.join(OUT, "attribution_summary.json"), "w"),
              ensure_ascii=False, indent=1)
    if FAILS:
        print(f"\n{len(FAILS)} FAILURES")
        return 1
    print("\nALL PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
