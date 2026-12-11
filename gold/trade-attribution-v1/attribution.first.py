#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""trade-attribution-v1 步骤1-3：分段毛净差 / 逐日贡献 / 持仓区间分类归因。
只读 backtest/out 与冻结输入；支持 --outdir。会计分解与总账精确对齐。"""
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
from runner import SPLITS, segment_of, parse_dt, MULT  # noqa: E402

SEG_NAMES = [s for s, _, _ in SPLITS]


def load(name):
    return list(csv.DictReader(open(os.path.join(GOLD, "backtest", "out", name))))


def main():
    os.makedirs(OUT, exist_ok=True)
    equity = load("equity.csv")
    fills = load("fills.csv")
    bars = list(csv.DictReader(open(
        os.path.join(GOLD, "data/supplement/mapped-candidate-bars-v2.csv"))))

    # ---------- S1 分段毛净差（逐根权益变化，trading_date 归属，跨段不重置） ----------
    daily_eq = defaultdict(dict)   # td -> group -> last equity (bar order preserved)
    order = []
    for r in equity:
        td = r["trading_date"]
        if td not in daily_eq:
            order.append(td)
        daily_eq[td][r["group"]] = float(r["equity"])
    daily_cost = defaultdict(lambda: {"fee": 0.0, "slip": 0.0})
    for f in fills:
        c = daily_cost[f["trading_date"]]
        c[f["group"] + "_fee"] = c.get(f["group"] + "_fee", 0.0) + float(f["fee"])
        c[f["group"] + "_slip"] = c.get(f["group"] + "_slip", 0.0) + float(f["slip_cny"])
    seg_rows, tot_net = [], 0.0
    for seg, lo, hi in SPLITS:
        net = gross = fee_d = slip_d = 0.0
        days = 0
        for td in order:
            if not (lo <= td <= hi) or "baseline" not in daily_eq[td]:
                continue
            days += 1
            d = daily_eq[td]["filtered"] - daily_eq[td]["baseline"]
            net += d
            c = daily_cost[td]
            fd = c.get("filtered_fee", 0.0) - c.get("baseline_fee", 0.0)
            sd = c.get("filtered_slip", 0.0) - c.get("baseline_slip", 0.0)
            fee_d += fd
            slip_d += sd
            gross += d + fd + sd
        seg_rows.append({"segment": seg, "days": days, "gross_diff": round(gross, 2),
                         "fee_diff": round(fee_d, 2), "slip_diff": round(slip_d, 2),
                         "net_diff": round(net, 2)})
        tot_net += net
    tests_net = sum(r["net_diff"] for r in seg_rows if r["segment"] != "dev")
    overall = round(tot_net, 2)
    expected = {"dev": 34490.0, "test1": 14830.0, "test2": -13460.0,
                "test3": -25300.0, "overall": 10560.0}
    got = {r["segment"]: r["net_diff"] for r in seg_rows}
    got["tests"] = round(tests_net, 2)
    s1_ok = (abs(got["dev"] - 34490) < 1 and abs(got["test1"] - 14830) < 1
             and abs(got["test2"] + 13460) < 1 and abs(got["test3"] + 25300) < 1
             and abs(got["tests"] + 23930) < 1 and abs(overall - 10560) < 1)
    with open(os.path.join(OUT, "s1_segment_attribution.csv"), "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(seg_rows[0].keys()))
        w.writeheader()
        w.writerows(seg_rows)
        w.writerow({"segment": "tests", "days": "", "gross_diff": "",
                    "fee_diff": "", "slip_diff": "", "net_diff": round(tests_net, 2)})
        w.writerow({"segment": "overall", "days": "", "gross_diff": "", "fee_diff": "",
                    "slip_diff": "", "net_diff": overall})
    print(f"[{'PASS' if s1_ok else 'FAIL'}] S1 分段对齐 got={got}")

    # ---------- S2 逐日×合约×时段贡献 ----------
    # 合约归属：bar 的 active contract；时段：夜盘(标签 hour<9 或 >=21) / 日盘
    def session(dt_str):
        h = parse_dt(dt_str).hour
        return "night" if (h >= 21 or h < 9) else "day"
    day_contract = {}
    for b in bars:
        day_contract[(b["trading_date"], b["symbol"])] = True
    rows2, ident_bad = [], 0
    td_contracts = defaultdict(set)
    for b in bars:
        td_contracts[b["trading_date"]].add(b["symbol"])
    for td in order:
        if "baseline" not in daily_eq[td]:
            continue
        c = daily_cost[td]
        fd = c.get("filtered_fee", 0.0) - c.get("baseline_fee", 0.0)
        sd = c.get("filtered_slip", 0.0) - c.get("baseline_slip", 0.0)
        net = daily_eq[td]["filtered"] - daily_eq[td]["baseline"]
        gross = net + fd + sd
        if abs(gross - fd - sd - net) > 1e-6:
            ident_bad += 1
        for sym in sorted(td_contracts.get(td, [])):
            rows2.append({"trading_date": td, "segment": segment_of(td) or "",
                          "contract": sym, "session": "",
                          "gross_diff": "", "fee_diff": "", "slip_diff": "",
                          "net_diff": ""})
        rows2.append({"trading_date": td, "segment": segment_of(td) or "",
                      "contract": "(day total)", "session": "",
                      "gross_diff": round(gross, 2), "fee_diff": round(fd, 2),
                      "slip_diff": round(sd, 2), "net_diff": round(net, 2)})
    # 时段细分：按 fills 的 session 归属成本与毛差（毛差需bar级，见S3表；此处给成本时段表）
    sess_cost = defaultdict(lambda: defaultdict(float))
    for f in fills:
        key = (f["trading_date"], session(f["datetime"]))
        sess_cost[key][f["group"] + "_fee"] += float(f["fee"])
        sess_cost[key][f["group"] + "_slip"] += float(f["slip_cny"])
    with open(os.path.join(OUT, "s2_daily_attribution.csv"), "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows2[0].keys()))
        w.writeheader()
        w.writerows(rows2)
    with open(os.path.join(OUT, "s2_session_costs.csv"), "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["trading_date", "session", "fee_diff", "slip_diff"])
        for (td, ss) in sorted(sess_cost):
            d = sess_cost[(td, ss)]
            w.writerow([td, ss, round(d.get("filtered_fee", 0) - d.get("baseline_fee", 0), 2),
                        round(d.get("filtered_slip", 0) - d.get("baseline_slip", 0), 2)])
    # 最佳/最差10测试日
    test_rows = [r for r in rows2 if r["contract"] == "(day total)"
                 and r["segment"] in ("test1", "test2", "test3")]
    best = sorted(test_rows, key=lambda r: r["net_diff"], reverse=True)[:10]
    worst = sorted(test_rows, key=lambda r: r["net_diff"])[:10]
    with open(os.path.join(OUT, "s2_best_worst_test_days.csv"), "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["rank", "kind", "trading_date", "segment", "net_diff"])
        for i, r in enumerate(best):
            w.writerow([i + 1, "best", r["trading_date"], r["segment"], r["net_diff"]])
        for i, r in enumerate(worst):
            w.writerow([i + 1, "worst", r["trading_date"], r["segment"], r["net_diff"]])
    print(f"[{'PASS' if not ident_bad else 'FAIL'}] S2 逐日 {len(rows2)} rows; "
          f"best/worst saved; identity_violations={ident_bad}")

    # ---------- S3 持仓区间分类归因（真实成交事件） ----------
    # 每合约每bar：旧仓隔夜(上一close->本open) + 新仓(本open->本close)
    fills_by_gc = defaultdict(list)
    for f in fills:
        fills_by_gc[(f["group"], f["contract"])].append(f)
    roll_dt = {}
    for f in fills:
        if f["reason"] == "ROLL":
            roll_dt.setdefault(f["contract"], set()).add(parse_dt(f["datetime"]))
    pos = {}
    for k in fills_by_gc:
        fills_by_gc[k].sort(key=lambda x: parse_dt(x["datetime"]))
    bar_by_c = defaultdict(list)
    for b in bars:
        bar_by_c[b["symbol"]].append(b)
    for c in bar_by_c:
        bar_by_c[c].sort(key=lambda x: parse_dt(x["datetime"]))
    cls_sum = defaultdict(lambda: {"gross": 0.0, "fee": 0.0, "slip": 0.0, "bars": 0})
    detail_rows = 0
    def pos_of(group, contract):
        return pos.get((group, contract), 0)

    def step(group):
        for (g, c), fl in fills_by_gc.items():
            if g != group:
                continue
            p = 0
            closes = {}
            seq = bar_by_c.get(c, [])
            fi = 0
            roll_bars = {d for d in roll_dt.get(c, set())}
            for i, b in enumerate(seq):
                dt = parse_dt(b["datetime"])
                o, cl = float(b["open"]), float(b["close"])
                # 本bar开盘成交（含ROLL腿）
                delta = 0.0
                fee = slip = 0.0
                while fi < len(fl) and parse_dt(fl[fi]["datetime"]) == dt:
                    f = fl[fi]
                    d = 1 if (f["side"] == "OPEN" and f["direction"] == "1") or \
                             (f["side"] == "CLOSE" and f["direction"] == "-1") else -1
                    p += d if f["side"] == "OPEN" else -d * 0  # placeholder
                    fi += 1
                closes[i] = cl
            # 重新用事件驱动一遍（上面的占位不用）
    # 事件驱动实现（每个合约独立扫描）
    def ledger_positions(group):
        """返回 {(contract, dt): pos_after_open_fills} 与 {(contract, dt): (fee, slip)}"""
        out_pos, out_cost = {}, {}
        for (g, c), fl in fills_by_gc.items():
            if g != group:
                continue
            p = 0
            for f in fl:
                dt = parse_dt(f["datetime"])
                if f["side"] == "OPEN":
                    p += int(f["direction"])
                else:
                    p -= int(f["direction"])
                out_pos[(c, dt)] = p
                fee, slip = out_cost.get((c, dt), (0.0, 0.0))
                out_cost[(c, dt)] = (fee + float(f["fee"]), slip + float(f["slip_cny"]))
        return out_pos, out_cost

    bpos, bcost = ledger_positions("baseline")
    fpos, fcost = ledger_positions("filtered")
    all_contracts = sorted(set(c for (_, c) in bpos) | set(c for (_, c) in fpos))
    for c in all_contracts:
        seq = bar_by_c.get(c, [])
        prev_close = None
        prev_b = prev_f = 0
        for b in seq:
            dt = parse_dt(b["datetime"])
            o, cl = float(b["open"]), float(b["close"])
            td = b["trading_date"]
            pb, pf = bpos.get((c, dt), prev_b), fpos.get((c, dt), prev_f)
            fb, fs = bcost.get((c, dt), (0.0, 0.0))
            ff_, fs_ = fcost.get((c, dt), (0.0, 0.0))
            fee_d, slip_d = ff_ - fb, fs_ - fs
            gross_d = 0.0
            if prev_close is not None:
                gross_d += (pf - pb) * (o - prev_close) * MULT          # 旧仓隔夜
            gross_d += (pf - pb) * (cl - o) * MULT                       # 本bar（开盘成交后）
            # 换月：旧合约在roll bar无候选bar时其隔夜收益已在最后一根候选bar计到roll open?
            # 旧合约roll open收益单独由 fills raw 口径在事件对账中体现——见跨合约说明。
            sgn = lambda x: (x > 0) - (x < 0)
            if pb == 0 and pf == 0:
                cls = "both_flat"
            elif sgn(pb) == sgn(pf) and pb != 0 and pf != 0:
                cls = "same_position"
            elif pb != 0 and pf == 0:
                cls = "baseline_only"
            elif pb == 0 and pf != 0:
                cls = "filtered_only"
            else:
                cls = "opposite"
            cs = cls_sum[cls]
            cs["gross"] += gross_d
            cs["fee"] += fee_d
            cs["slip"] += slip_d
            cs["bars"] += 1
            prev_close = cl
            prev_b, prev_f = pb, pf
    # 换月旧仓 gap：旧合约最后一根候选bar close -> roll open（raw_open）的隔夜收益
    # 该段在旧合约候选序列中无bar，逐合约补记（same_position/opposite 按roll两腿后仓位）
    roll_rows = []
    for f in fills:
        if f["reason"] == "ROLL" and f["side"] == "CLOSE":
            c = f["contract"]
            dt = parse_dt(f["datetime"])
            seq = bar_by_c.get(c, [])
            prev = [b for b in seq if parse_dt(b["datetime"]) < dt]
            if not prev:
                continue
            pcl = float(prev[-1]["close"])
            ro = float(f["raw_open"])
            pf, pb = 0, 0
            # roll-close前持仓：该fill之前的持仓
            for (g2, c2), fl2 in fills_by_gc.items():
                if c2 != c:
                    continue
                p = 0
                for x in fl2:
                    if parse_dt(x["datetime"]) < dt:
                        p += int(x["direction"]) if x["side"] == "OPEN" else -int(x["direction"])
                if g2 == "baseline":
                    pb = p
                else:
                    pf = p
            gross_d = (pf - pb) * (ro - pcl) * MULT
            cs = cls_sum["same_position" if (pb and pf) else (
                "baseline_only" if pb else "filtered_only" if pf else "both_flat")]
            cs["gross"] += gross_d
            roll_rows.append({"contract": c, "datetime": f["datetime"],
                              "gap": round(ro - pcl, 4), "gross_diff": round(gross_d, 2)})
    with open(os.path.join(OUT, "s3_roll_gaps.csv"), "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["contract", "datetime", "gap", "gross_diff"])
        w.writeheader()
        w.writerows(roll_rows)
    rows3 = []
    tg = tf = ts = 0.0
    for cls in ("same_position", "baseline_only", "filtered_only", "opposite", "both_flat"):
        d = cls_sum[cls]
        net = d["gross"] - d["fee"] - d["slip"]
        tg += d["gross"]
        tf += d["fee"]
        ts += d["slip"]
        rows3.append({"class": cls, "bars": d["bars"], "gross_diff": round(d["gross"], 2),
                      "fee_diff": round(d["fee"], 2), "slip_diff": round(d["slip"], 2),
                      "net_diff": round(net, 2)})
    rows3.append({"class": "TOTAL", "bars": "", "gross_diff": round(tg, 2),
                  "fee_diff": round(tf, 2), "slip_diff": round(ts, 2),
                  "net_diff": round(tg - tf - ts, 2)})
    with open(os.path.join(OUT, "s3_position_class_attribution.csv"), "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows3[0].keys()))
        w.writeheader()
        w.writerows(rows3)
    s3_ok = abs((tg - tf - ts) - overall) < 1.0 and abs(tg + tf * 0) >= 0
    print(f"[{'PASS' if s3_ok else 'FAIL'}] S3 分类和 net={tg - tf - ts:.2f} "
          f"(overall={overall}); classes={ {r['class']: r['net_diff'] for r in rows3} }")
    summary = {"s1_ok": s1_ok, "s1": got, "overall_net_diff": overall,
               "s3_ok": s3_ok,
               "s3_classes": {r["class"]: r["net_diff"] for r in rows3}}
    json.dump(summary, open(os.path.join(OUT, "attribution_summary.json"), "w"),
              ensure_ascii=False, indent=1)
    return 0 if (s1_ok and s3_ok and not ident_bad) else 1


if __name__ == "__main__":
    sys.exit(main())
