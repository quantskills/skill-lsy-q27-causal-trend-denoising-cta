#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""trade-attribution-v1 步骤4-5：事件配对跟踪 / 测试期拖累诊断。
事件ID时间一律 parse_dt 规范化后 join（HH:MM/T/秒等价）。断言失败退出非0。"""
import csv
import json
import os
import re
import sys
from collections import defaultdict

HERE = os.path.dirname(os.path.abspath(__file__))
GOLD = os.path.normpath(os.path.join(HERE, ".."))
OUT = sys.argv[sys.argv.index("--outdir") + 1] if "--outdir" in sys.argv \
    else os.path.join(HERE, "out")
sys.path.insert(0, os.path.join(GOLD, "backtest"))
from runner import parse_dt, segment_of, MULT  # noqa: E402

FAILS = []


def expect(name, ok, detail=""):
    print(f"[{'PASS' if ok else 'FAIL'}] {name}" + ("" if ok else f" -> {detail}"))
    if not ok:
        FAILS.append(f"{name}: {detail}")


def load(name):
    return list(csv.DictReader(open(os.path.join(GOLD, "backtest", "out", name))))


def event_key(eid):
    m = re.match(r"(baseline|filtered)-(.+)-(\d{4}-\d{2}-\d{2}[ T]\d{2}:\d{2}(?::\d{2})?)$", eid)
    return (m.group(1), m.group(2), parse_dt(m.group(3))) if m else None


def main():
    os.makedirs(OUT, exist_ok=True)
    pairs = load("pairs.csv")
    ce = load("common_events.csv")
    signals = load("signals.csv")
    events = load("events.csv")
    trades = load("trades.csv")
    fills = load("fills.csv")
    bars = list(csv.DictReader(open(
        os.path.join(GOLD, "data/supplement/mapped-candidate-bars-v2.csv"))))
    bar_by_c = defaultdict(dict)
    for b in bars:
        bar_by_c[b["symbol"]][parse_dt(b["datetime"])] = b

    # ---------- 计数验收（观察者参照：522/760/238/135，1416链+1pending=1417） ----------
    expect("S4 pairs=522", len(pairs) == 522, str(len(pairs)))
    expect("S4 common_events=760", len(ce) == 760, str(len(ce)))
    unmatched_b = [r for r in ce if r["kept_by_filtered"] == "no"]
    expect("S4 未匹配基线事件=238", len(unmatched_b) == 238, str(len(unmatched_b)))
    matched_f_ids = {event_key(r["filtered_event_id"]) for r in pairs}
    roll_open_dts = {parse_dt(r["datetime"]) for r in events
                     if r["kind"] == "ROLL_OPEN_NEW"}
    f_open = [s for s in signals if s["group"] == "filtered" and s["action"] == "OPEN"
              and parse_dt(s["datetime"]) not in roll_open_dts]
    unmatched_f = [s for s in f_open
                   if ("filtered", s["contract"], parse_dt(s["datetime"])) not in matched_f_ids]
    expect("S4 未匹配滤波事件=135", len(unmatched_f) == 135, str(len(unmatched_f)))
    tail_pending = [r for r in events if r["kind"] == "PENDING_FINAL"]
    expect("S4 末尾pending=1", len(tail_pending) == 1, str(len(tail_pending)))

    # ---------- 链构造：ROLL 续接（6段），链净和=净实现 ----------
    tr_by_group = defaultdict(list)
    for t in trades:
        tr_by_group[t["group"]].append(t)
    for g in tr_by_group:
        tr_by_group[g].sort(key=lambda t: parse_dt(t["entry_bar"]))

    def chains(group):
        out, cur = [], None
        for t in tr_by_group[group]:
            if cur is None:
                cur = dict(t, legs=[t])
                continue
            if cur["exit_reason"] == "ROLL" and parse_dt(cur["exit_bar"]) == parse_dt(t["entry_bar"]):
                cur["legs"].append(t)
                for f in ("exit_bar", "exit_trading_date", "exit_raw_open", "exit_reason"):
                    cur[f] = t[f]
                for f in ("raw_gross", "slipped_exec_pnl", "fee_total", "slip_total", "net"):
                    cur[f] = str(float(cur[f]) + float(t[f]))  # 链净额=各腿之和
                cur["status"] = "CLOSED"
            else:
                out.append(cur)
                cur = dict(t, legs=[t])
        if cur:
            out.append(cur)
        return out

    ch = {g: chains(g) for g in ("baseline", "filtered")}
    n_roll_cont = sum(1 for g in ch for c in ch[g] if len(c["legs"]) > 1)
    expect("S4 alpha链=1416 (762+660-6续接)", len(ch["baseline"]) + len(ch["filtered"]) == 1416,
           f"{len(ch['baseline'])}+{len(ch['filtered'])}")
    expect("S4 换月续接=6段", n_roll_cont == 6, str(n_roll_cont))
    ns = {g: round(sum(float(c["net"]) for c in ch[g]), 2) for g in ch}
    expect("S4 链净和=33470/44030", ns["baseline"] == 33470.0 and ns["filtered"] == 44030.0, str(ns))

    unattr = []
    # 信号 -> 链：每(组,合约) OPEN信号与链entry_bar按时间FIFO 1:1（信号在bar收盘，成交在下一bar）
    ch_by_key = {}
    sig_by_gc = defaultdict(list)
    for s_ in signals:
        if s_["action"] == "OPEN":
            sig_by_gc[(s_["group"], s_["contract"])].append(parse_dt(s_["datetime"]))
    for g in ch:
        by_c = defaultdict(list)
        for c in ch[g]:
            by_c[c["contract"]].append(c)
        for c_, lst in by_c.items():
            lst.sort(key=lambda c: parse_dt(c["entry_bar"]))
            sigs = sorted(sig_by_gc.get((g, c_), []))
            if len(sigs) != len(lst):
                unattr.append({"pair": f"{g}/{c_}",
                               "reason": f"signals {len(sigs)} != chains {len(lst)}"})
                continue
            for sd, c in zip(sigs, lst):
                ch_by_key[(g, c_, sd)] = c

    # ---------- 逐对明细：MFE/MAE close路径 + OHLC上界 ----------
    def mae_mfe(chain):
        d = int(chain["direction"])
        entry = float(chain["entry_exec_price"])
        closes, highs, lows = [], [], []
        for leg in chain["legs"]:
            bc = bar_by_c.get(leg["contract"], {})
            dts = sorted(k for k in bc if parse_dt(leg["entry_bar"]) <= k <= parse_dt(leg["exit_bar"]))
            for k in dts:
                closes.append(float(bc[k]["close"]))
                highs.append(float(bc[k]["high"]))
                lows.append(float(bc[k]["low"]))
        if not closes:
            return 0, 0, 0, 0, 0
        mfe_c = max(d * (c - entry) for c in closes)
        mae_c = min(d * (c - entry) for c in closes)
        mfe_h = max(d * (h - entry) for h in highs)   # 有利方向OHLC上界
        mae_l = min(d * (l - entry) for l in lows)    # 不利方向OHLC下界
        return (round(mfe_c * MULT, 2), round(mae_c * MULT, 2),
                round(mfe_h * MULT, 2), round(mae_l * MULT, 2), len(closes))

    def entry_exit(chain):
        return (chain["entry_bar"], chain["exit_bar"], int(chain["direction"]),
                float(chain["net"]), parse_dt(chain["exit_bar"]) - parse_dt(chain["entry_bar"]))

    rows4 = []
    for r in pairs:
        kb, kf = event_key(r["baseline_event_id"]), event_key(r["filtered_event_id"])
        cb, cf = ch_by_key.get(kb), ch_by_key.get(kf)
        if cb is None or cf is None:
            unattr.append({"pair": r["baseline_event_id"], "reason": "chain lookup failed"})
            continue
        seg = r["segment"]
        eb, xb, db, nb, _ = entry_exit(cb)
        ef, xf, df, nf, _ = entry_exit(cf)
        mfe_b, mae_b, mfeh_b, mael_b, hb = mae_mfe(cb)
        mfe_f, mae_f, mfeh_f, mael_f, hf = mae_mfe(cf)
        lag = int(r["lag_bars"])
        entry_delay = parse_dt(ef) - parse_dt(eb)
        exit_delay = parse_dt(xf) - parse_dt(xb)
        cross_seg = cb["legs"][0]["entry_trading_date"] != cb["exit_trading_date"]
        row = {"segment": seg, "baseline_event_id": r["baseline_event_id"],
               "filtered_event_id": r["filtered_event_id"], "lag_bars": lag,
               "b_entry": eb, "b_exit": xb, "b_dir": db, "b_net": nb,
               "b_hold_bars": hb, "b_mfe_close": mfe_b, "b_mae_close": mae_b,
               "b_mfe_ohlc_ub": mfeh_b, "b_mae_ohlc_lb": mael_b,
               "f_entry": ef, "f_exit": xf, "f_dir": df, "f_net": nf,
               "f_hold_bars": hf, "f_mfe_close": mfe_f, "f_mae_close": mae_f,
               "f_mfe_ohlc_ub": mfeh_f, "f_mae_ohlc_lb": mael_f,
               "roll_chain": "yes" if len(cb["legs"]) > 1 or len(cf["legs"]) > 1 else "no",
               "cross_td": "yes" if cross_seg else "no",
               "entry_delay_bars": lag,
               "exit_delay_bars": max(0, int(exit_delay.total_seconds() // 300)),
               "dir_agree": "yes" if db == df else "no"}
        rows4.append(row)
    expect("S4 配对全部可归因", not unattr, str(unattr[:3]))
    cols = list(rows4[0].keys())
    with open(os.path.join(OUT, "s4_pairs_detail.csv"), "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=cols)
        w.writeheader()
        w.writerows(rows4)

    # 未匹配清单（含末尾未成交；仅描述，不强行配对）
    with open(os.path.join(OUT, "s4_unmatched_baseline_238.csv"), "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(unmatched_b[0].keys()))
        w.writeheader()
        w.writerows(unmatched_b)
    with open(os.path.join(OUT, "s4_unmatched_filtered_135.csv"), "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["contract", "datetime", "trading_date", "segment", "note"])
        for s in unmatched_f:
            w.writerow([s["contract"], s["datetime"], s["trading_date"], s["segment"],
                        "tail_pending" if any(parse_dt(s["datetime"]) == parse_dt(t["datetime"])
                                              and t["kind"] == "PENDING_FINAL" for t in events)
                        else "filtered_out"])

    # ---------- S5 拖累诊断（test2/test3；描述性，不与仓位会计分解混加） ----------
    diag = []
    for row in rows4:
        if row["segment"] not in ("test2", "test3"):
            continue
        causes = []
        d = row["b_dir"]
        if row["lag_bars"] > 0 and row["dir_agree"] == "yes":
            # 入场延迟期价格漂移（close路径，entry bar close vs filtered entry bar close）
            cb_ = bar_by_c.get(row["baseline_event_id"].split("-")[1], {})
            drift = 0.0
            bkc = event_key(row["baseline_event_id"])
            fkc = event_key(row["filtered_event_id"])
            b0 = cb_.get(bkc[2]); f0 = cb_.get(fkc[2])
            if b0 and f0:
                drift = d * (float(f0["close"]) - float(b0["close"])) * MULT
            if drift < 0:
                causes.append(("entry_delay_adverse", round(drift, 2)))
        if row["exit_delay_bars"] > 0 and row["dir_agree"] == "yes":
            xb0 = bar_by_c.get(row["baseline_event_id"].split("-")[1], {})
            bk2 = event_key(row["baseline_event_id"]); fk2 = event_key(row["filtered_event_id"])
            bx = xb0.get(parse_dt(row["b_exit"])); fx = xb0.get(parse_dt(row["f_exit"]))
            adv = 0.0
            if bx and fx:
                adv = d * (float(fx["close"]) - float(bx["close"])) * MULT
            if adv < 0:
                causes.append(("filtered_later_exit_adverse", round(adv, 2)))
        if row["dir_agree"] == "no":
            causes.append(("opposite_direction", round(row["f_net"] - row["b_net"], 2)))
        net_diff = round(row["f_net"] - row["b_net"], 2)
        if net_diff < 0 or causes:
            diag.append({**{k: row[k] for k in ("segment", "baseline_event_id", "lag_bars",
                                                "b_entry", "b_exit", "b_net", "f_entry",
                                                "f_exit", "f_net", "dir_agree",
                                                "roll_chain", "cross_td")},
                         "net_diff": net_diff,
                         "causes": ";".join(f"{c}:{v}" for c, v in causes) or "other"})
    diag.sort(key=lambda r: r["net_diff"])
    with open(os.path.join(OUT, "s5_test23_pair_diag.csv"), "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(diag[0].keys()))
        w.writeheader()
        w.writerows(diag)
    agg = defaultdict(float)
    cnt = defaultdict(int)
    for r in diag:
        for part in (r["causes"] or "other").split(";"):
            c = part.split(":")[0]
            agg[c] += float(part.split(":")[1]) if ":" in part else 0.0
            cnt[c] += 1
    with open(os.path.join(OUT, "s5_cause_summary.csv"), "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["cause", "n_pairs", "adverse_amount_cny_close_path"])
        for c in sorted(agg, key=lambda x: agg[x]):
            w.writerow([c, cnt[c], round(agg[c], 2)])
    # 基线独有事件（238）在test2/3的链净和 —— 单独列示，不与pairs混加
    ub_test = defaultdict(float)
    for r in unmatched_b:
        if r["segment"] in ("test2", "test3"):
            k = event_key(r["event_id"].replace("event", "baseline", 1)
                          if r["event_id"].startswith("event") else r["event_id"])
            cb = ch_by_key.get(k) if k else None
            if cb:
                ub_test[r["segment"]] += float(cb["net"])
    with open(os.path.join(OUT, "s5_unmatched_baseline_chain_net_test23.csv"), "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["segment", "unmatched_baseline_chain_net_sum"])
        for s, v in sorted(ub_test.items()):
            w.writerow([s, round(v, 2)])

    # ---------- 图：test2/3 最拖累3对的 close路径 + 入场标记 ----------
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    pal = {"bg": "#0e1827", "surface": "#1b293c", "text": "#ecf2fa", "muted": "#acbcd0",
           "border": "#38485e", "accent": "#9bbff1", "s2": "#c9b1ff", "warn": "#f3ce8e",
           "danger": "#ff9f9c", "ok": "#88d9b2"}
    top3 = [r for r in diag if r["dir_agree"] == "yes"][:3]
    fig, axes = plt.subplots(len(top3), 1, figsize=(10, 3.2 * len(top3)),
                             facecolor=pal["bg"])
    if len(top3) == 1:
        axes = [axes]
    for ax, r in zip(axes, top3):
        bkc = event_key(r["baseline_event_id"])
        contract = bkc[1]
        bc = bar_by_c.get(contract, {})
        d0 = parse_dt(r["b_entry"]) - __import__("datetime").timedelta(hours=6)
        d1 = parse_dt(r["f_exit"]) + __import__("datetime").timedelta(hours=2)
        dts = sorted(k for k in bc if d0 <= k <= d1)
        xs = list(range(len(dts)))
        ys = [float(bc[k]["close"]) for k in dts]
        ax.plot(xs, ys, color=pal["accent"], lw=1.2, label=f"{contract} close")
        for kdt, tag, col in ((parse_dt(r["b_entry"]), "b_in", pal["ok"]),
                              (parse_dt(r["b_exit"]), "b_out", pal["ok"]),
                              (parse_dt(r["f_entry"]), "f_in", pal["s2"]),
                              (parse_dt(r["f_exit"]), "f_out", pal["s2"])):
            if kdt in bc:
                i = dts.index(kdt)
                ax.axvline(i, color=col, ls="--", lw=0.8)
                ax.annotate(tag, (i, ys[i]), color=col, fontsize=8)
        ax.set_title(f"{r['segment']} {r['baseline_event_id']} net_diff={r['net_diff']}",
                     color=pal["text"], fontsize=9)
        ax.set_facecolor(pal["surface"])
        ax.tick_params(colors=pal["muted"], labelsize=7)
        for s in ax.spines.values():
            s.set_color(pal["border"])
    fig.text(0.01, 0.005, "close path; green=baseline, purple=filtered; MFE/MAE use close path, "
             "OHLC bound columns in s4_pairs_detail.csv", color=pal["muted"], fontsize=8)
    fig.tight_layout()
    fig.savefig(os.path.join(OUT, "s5_top_drag_pairs.png"), dpi=110,
                facecolor=pal["bg"])
    print("chart: s5_top_drag_pairs.png")

    json.dump({"pairs": len(rows4), "unmatched_baseline": len(unmatched_b),
               "unmatched_filtered": len(unmatched_f), "chains": ns,
               "roll_continuations": n_roll_cont,
               "cause_summary": {c: [cnt[c], round(agg[c], 2)] for c in agg},
               "fails": FAILS},
              open(os.path.join(OUT, "events_summary.json"), "w"), ensure_ascii=False, indent=1)
    if FAILS:
        print(f"\n{len(FAILS)} FAILURES")
        return 1
    print("\nALL PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
