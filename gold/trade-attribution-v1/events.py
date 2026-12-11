#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""trade-attribution-v1 步骤4-5 v2：事件配对/全事件链明细/拖累诊断。
信号=ENTER_LONG/ENTER_SHORT；逐信号FIFO匹配下一未用 SIGNAL OPEN 成交并验证同合约无中间bar；
pending单列。链MFE/MAE按每腿自身entry、此前腿累计raw PnL成链路径，不跨合约减价；
退出bar仅含exit open。描述性价格项与tests MTM不混加。断言失败退出非0。"""
import csv
import datetime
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
    bars = list(csv.DictReader(open(
        os.path.join(GOLD, "data/supplement/mapped-candidate-bars-v2.csv"))))
    bar_dts = defaultdict(list)
    bar_by_c = defaultdict(dict)
    for b in bars:
        d = parse_dt(b["datetime"])
        bar_dts[b["symbol"]].append(d)
        bar_by_c[b["symbol"]][d] = b
    for c in bar_dts:
        bar_dts[c].sort()

    # ---------- 信号 -> 成交（FIFO，验证同合约无中间bar；pending单列） ----------
    entry_signals = defaultdict(list)     # (group, contract) -> [(dt, action)]
    for s in signals:
        if s["action"] in ("ENTER_LONG", "ENTER_SHORT"):
            entry_signals[(s["group"], s["contract"])].append(
                (parse_dt(s["datetime"]), s["action"], s["trading_date"], s["segment"]))
    open_fills = defaultdict(list)        # (group, contract) -> fill rows (reason SIGNAL, OPEN)
    for t in trades:
        pass
    fills = load("fills.csv")
    for f in fills:
        if f["reason"] == "SIGNAL" and f["side"] == "OPEN":
            open_fills[(f["group"], f["contract"])].append(f)

    sig2fill = {}     # (group, contract, sig_dt) -> fill row
    pending = []      # 无成交的入场信号
    interbar_viol = []
    for key, sigs in entry_signals.items():
        sigs.sort()
        fl = sorted(open_fills.get(key, []), key=lambda f: parse_dt(f["datetime"]))
        fi = 0
        for sd, act, td, seg in sigs:
            used = None
            while fi < len(fl):
                cand = fl[fi]
                fi += 1
                if parse_dt(cand["datetime"]) > sd:
                    used = cand
                    break
            if used is None:
                pending.append({"group": key[0], "contract": key[1],
                                "signal_dt": sd.isoformat(" "), "action": act})
                continue
            fd = parse_dt(used["datetime"])
            between = [d for d in bar_dts.get(key[1], [])
                       if sd < d < fd]
            if between:
                interbar_viol.append((key, sd, fd))
            sig2fill[(key[0], key[1], sd)] = used
    expect("S4 信号-成交无中间bar违规", not interbar_viol, str(interbar_viol[:3]))
    expect("S4 末尾pending=1", len(pending) == 1, str(len(pending)))

    # ---------- 链：ROLL续接6段；腿独立累加，不改写首腿 ----------
    tr_by_group = defaultdict(list)
    for t in trades:
        tr_by_group[t["group"]].append(t)
    for g in tr_by_group:
        tr_by_group[g].sort(key=lambda t: parse_dt(t["entry_bar"]))

    def build_chains(group):
        out = []
        for t in tr_by_group[group]:
            if out and out[-1]["exit_reason"] == "ROLL" and \
               parse_dt(out[-1]["exit_bar"]) == parse_dt(t["entry_bar"]):
                out[-1]["legs"].append(t)
                for f in ("exit_bar", "exit_trading_date", "exit_raw_open", "exit_reason"):
                    out[-1][f] = t[f]
            else:
                c = dict(t)
                c["legs"] = [t]
                out.append(c)
        return out

    ch = {g: build_chains(g) for g in ("baseline", "filtered")}
    for g in ch:
        for c in ch[g]:
            for f in ("raw_gross", "slipped_exec_pnl", "fee_total", "slip_total", "net"):
                c[f] = str(sum(float(leg[f]) for leg in c["legs"]))  # 腿独立求和
    n_roll = sum(1 for g in ch for c in ch[g] if len(c["legs"]) > 1)
    expect("S4 alpha链=1416", len(ch["baseline"]) + len(ch["filtered"]) == 1416,
           f"{len(ch['baseline'])}+{len(ch['filtered'])}")
    expect("S4 换月续接=6段", n_roll == 6, str(n_roll))
    for g in ch:  # 链聚合逐项与原总和对齐
        for f, want in (("raw_gross", None), ("fee_total", None),
                        ("slip_total", None), ("net", None)):
            s_ch = sum(float(c[f]) for c in ch[g])
            s_tr = sum(float(t[f]) for t in tr_by_group[g])
            expect(f"S4 链{g}.{f}=原总和", abs(s_ch - s_tr) < 0.01,
                   f"{s_ch:.2f} vs {s_tr:.2f}")
    ns = {g: round(sum(float(c["net"]) for c in ch[g]), 2) for g in ch}
    expect("S4 链净和=33470/44030", ns["baseline"] == 33470.0 and ns["filtered"] == 44030.0, str(ns))

    # ---------- 链路径 MFE/MAE（每腿自身entry；此前腿累计raw PnL；exit bar仅open） ----------
    def chain_stats(chain):
        """观察者口径：raw累计、含起点0与每腿期末exit-open/carry；exit bar不进high/low/close。
        -> (mfe_close, mae_close, mfe_ohlc, mae_ohlc, exposure_bars, hold_points)"""
        d = int(chain["direction"])
        cum = 0.0
        path = [0.0]
        hi = [0.0]
        lo = [0.0]
        nb = 0
        for t in chain["legs"]:
            en = float(t["entry_raw_open"])
            ed = parse_dt(t["entry_bar"])
            xd = parse_dt(t["exit_bar"])
            path.append(cum)
            hi.append(cum)
            lo.append(cum)
            for b in bar_by_c.get(t["contract"], {}).values():
                k = parse_dt(b["datetime"])
                if ed <= k < xd:
                    vclose = cum + d * (float(b["close"]) - en) * MULT
                    vfav = cum + d * ((float(b["high"]) if d == 1 else float(b["low"])) - en) * MULT
                    vadv = cum + d * ((float(b["low"]) if d == 1 else float(b["high"])) - en) * MULT
                    path.append(vclose)
                    hi.append(vfav)
                    lo.append(vadv)
                    nb += 1
            cum += float(t["raw_gross"])
            path.append(cum)   # 腿末=exit open标记（exit bar可能不在mapped表）
            hi.append(cum)
            lo.append(cum)
        return (round(max(path), 2), round(min(path), 2), round(max(hi), 2),
                round(min(lo), 2), nb, len(path))

    def chain_row(group, chain):
        st = chain_stats(chain)
        return {
            "group": group, "contract": chain["contract"],
            "entry_td": chain["legs"][0]["entry_trading_date"],
            "exit_td": chain["exit_trading_date"],
            "segment": segment_of(chain["legs"][0]["entry_trading_date"]) or "",
            "entry_bar": chain["entry_bar"], "exit_bar": chain["exit_bar"],
            "direction": chain["direction"],
            "entry_raw_open": chain["entry_raw_open"], "exit_raw_open": chain["exit_raw_open"],
            "raw_gross": round(float(chain["raw_gross"]), 2),
            "fee_total": round(float(chain["fee_total"]), 2),
            "slip_total": round(float(chain["slip_total"]), 2),
            "net": round(float(chain["net"]), 2),
            "hold_points": st[5],
            "exposure_bars": st[4],
            "mfe_close_path": st[0], "mae_close_path": st[1],
            "mfe_ohlc_bound": st[2], "mae_ohlc_bound": st[3],
            "n_legs": len(chain["legs"]),
            "fill_status": "filled"}

    all_rows = [chain_row(g, c) for g in ch for c in ch[g]]
    for p_ in pending:
        all_rows.append({"group": p_["group"], "contract": p_["contract"],
                         "entry_td": "", "exit_td": "",
                         "segment": "", "entry_bar": p_["signal_dt"],
                         "exit_bar": "", "direction": "",
                         "entry_raw_open": "", "exit_raw_open": "",
                         "raw_gross": 0.0, "fee_total": 0.0, "slip_total": 0.0, "net": 0.0,
                         "hold_points": 1, "exposure_bars": 0,
                         "mfe_close_path": 0.0, "mae_close_path": 0.0,
                         "mfe_ohlc_bound": 0.0, "mae_ohlc_bound": 0.0, "n_legs": 0,
                         "fill_status": "pending_no_fill"})
    expect("S4 全部入场事件=1417(1416链+1pending)", len(all_rows) == 1417, str(len(all_rows)))
    with open(os.path.join(OUT, "s4_event_chains_all.csv"), "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(all_rows[0].keys()))
        w.writeheader()
        w.writerows(all_rows)

    # 事件id -> 链（经 信号->成交->trade）
    fill2chain = {}
    for g in ch:
        for c in ch[g]:
            for leg in c["legs"]:
                fill2chain[(g, leg["contract"], parse_dt(leg["entry_bar"]))] = c

    def chain_of_event(eid):
        k = event_key(eid)
        if not k:
            return None, "bad id"
        g, c, sd = k
        f = sig2fill.get((g, c, sd))
        if f is None:
            return None, "pending_or_no_fill"
        return fill2chain.get((g, c, parse_dt(f["datetime"]))), "ok"

    # ---------- 逐对明细（522） ----------
    rows4, unattr = [], []
    for r in pairs:
        cb, rb = chain_of_event(r["baseline_event_id"])
        cf, rf = chain_of_event(r["filtered_event_id"])
        if cb is None or cf is None:
            unattr.append({"pair": r["baseline_event_id"], "reason": f"{rb}/{rf}"})
            continue
        kb, kf = event_key(r["baseline_event_id"]), event_key(r["filtered_event_id"])
        sb, sf = chain_stats(cb), chain_stats(cf)
        d = int(cb["direction"])
        seg_e = segment_of(cb["legs"][0]["entry_trading_date"]) or "?"
        b_x = segment_of(cb["exit_trading_date"]) != seg_e
        f_x = segment_of(cf["exit_trading_date"]) != (segment_of(cf["legs"][0]["entry_trading_date"]) or "?")
        # 描述性价格项（不与MTM混加）：同合约可比；换月退出合约不同->n/a
        entry_px_diff = d * (float(cf["entry_raw_open"]) - float(cb["entry_raw_open"])) * MULT \
            if cf["contract"] == cb["contract"] else None
        same_exit_c = cb["legs"][-1]["contract"] == cf["legs"][-1]["contract"]
        exit_px_diff = d * (float(cf["exit_raw_open"]) - float(cb["exit_raw_open"])) * MULT \
            if same_exit_c else None
        rows4.append({
            "segment": r["segment"], "baseline_event_id": r["baseline_event_id"],
            "filtered_event_id": r["filtered_event_id"], "lag_bars": int(r["lag_bars"]),
            "b_entry_bar": cb["entry_bar"], "b_exit_bar": cb["exit_bar"],
            "b_dir": d, "b_net": round(float(cb["net"]), 2),
            "b_hold_points": sb[5], "b_exposure_bars": sb[4],
            "b_mfe_close": sb[0], "b_mae_close": sb[1],
            "b_mfe_ohlc": sb[2], "b_mae_ohlc": sb[3],
            "f_entry_bar": cf["entry_bar"], "f_exit_bar": cf["exit_bar"],
            "f_dir": int(cf["direction"]), "f_net": round(float(cf["net"]), 2),
            "f_hold_points": sf[5], "f_exposure_bars": sf[4],
            "f_mfe_close": sf[0], "f_mae_close": sf[1],
            "f_mfe_ohlc": sf[2], "f_mae_ohlc": sf[3],
            "roll_chain": "yes" if len(cb["legs"]) > 1 or len(cf["legs"]) > 1 else "no",
            "b_cross_segment": "yes" if b_x else "no",
            "f_cross_segment": "yes" if f_x else "no",
            "entry_delay_sec": (kf[2] - kb[2]).total_seconds(),
            "exit_delay_sec": (parse_dt(cf["exit_bar"]) - parse_dt(cb["exit_bar"])).total_seconds(),
            "entry_px_diff_cny": round(entry_px_diff, 2) if entry_px_diff is not None else "n/a(roll)",
            "exit_px_diff_cny": round(exit_px_diff, 2) if exit_px_diff is not None else "n/a(roll)",
            "dir_agree": "yes" if d == int(cf["direction"]) else "no",
            "net_diff": round(float(cf["net"]) - float(cb["net"]), 2)})
    expect("S4 配对全部可归因", not unattr, str(unattr[:3]))
    with open(os.path.join(OUT, "s4_pairs_detail.csv"), "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows4[0].keys()))
        w.writeheader()
        w.writerows(rows4)

    # ---------- 未匹配 238/135 全明细（成交状态/入退出/净/持仓/MFE） ----------
    def detail_rows_for(group, event_ids, source):
        out = []
        for eid in event_ids:
            c, why = chain_of_event(eid)
            if c is None:
                k = event_key(eid)
                out.append({"group": group, "event_id": eid, "source": source,
                            "fill_status": why, "entry_bar": "", "exit_bar": "",
                            "direction": "", "net": "", "hold_points": "",
                            "mfe_close": "", "mae_close": "", "roll_chain": ""})
                continue
            st = chain_stats(c)
            out.append({"group": group, "event_id": eid, "source": source,
                        "fill_status": "filled", "entry_bar": c["entry_bar"],
                        "exit_bar": c["exit_bar"], "direction": c["direction"],
                        "net": round(float(c["net"]), 2), "hold_points": st[5],
                        "exposure_bars": st[4],
                        "mfe_close": st[0], "mae_close": st[1],
                        "roll_chain": "yes" if len(c["legs"]) > 1 else "no"})
        return out

    unmatched_b = [r for r in ce if r["kept_by_filtered"] == "no"]
    expect("S4 未匹配基线=238", len(unmatched_b) == 238, str(len(unmatched_b)))
    seg_by_eid = {r["event_id"]: (r["segment"], r["t"] if "t" in r else "")
                  for r in unmatched_b}
    ub_rows = detail_rows_for("baseline", [r["event_id"] for r in unmatched_b], "common_events")
    matched_f_ids = {event_key(r["filtered_event_id"]) for r in pairs}
    f_all = {("filtered", s["contract"], parse_dt(s["datetime"])) for s in signals
             if s["group"] == "filtered" and s["action"] in ("ENTER_LONG", "ENTER_SHORT")}
    unm_f_ids = [fid for fid in f_all if fid not in matched_f_ids]
    uf_rows = detail_rows_for(
        "filtered",
        [f"filtered-{c}-{d.isoformat(' ')}" for (g, c, d) in sorted(unm_f_ids)], "signals")
    expect("S4 未匹配滤波=135", len(uf_rows) == 135, str(len(uf_rows)))
    with open(os.path.join(OUT, "s4_unmatched_detail.csv"), "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list((ub_rows + uf_rows)[0].keys()))
        w.writeheader()
        w.writerows(ub_rows + uf_rows)

    # ---------- S5 拖累诊断（test2/3，描述性） ----------
    diag = []
    for row in rows4:
        if row["segment"] not in ("test2", "test3"):
            continue
        causes = []
        if row["dir_agree"] == "no":
            causes.append(("opposite_direction", row["net_diff"]))
        if isinstance(row["entry_px_diff_cny"], float) and row["lag_bars"] > 0 \
                and row["entry_px_diff_cny"] > 0:
            causes.append(("entry_delay_adverse_px", row["entry_px_diff_cny"]))
        if isinstance(row["exit_px_diff_cny"], float) and row["exit_delay_sec"] > 0 \
                and row["exit_px_diff_cny"] < 0:   # 退出价差<0才是不利（幅度保留负号）
            causes.append(("filtered_later_exit_adverse_px", row["exit_px_diff_cny"]))
        if row["net_diff"] < 0 or causes:
            diag.append({**{k: row[k] for k in
                            ("segment", "baseline_event_id", "filtered_event_id", "lag_bars",
                             "b_entry_bar", "b_dir",
                             "b_exit_bar", "b_net", "f_entry_bar", "f_exit_bar", "f_dir", "f_net",
                             "dir_agree", "roll_chain",
                             "b_cross_segment", "f_cross_segment",
                             "entry_px_diff_cny", "exit_px_diff_cny")},
                         "net_diff": row["net_diff"],
                         "causes": ";".join(f"{c}:{v}" for c, v in causes) or "other_negative"})
    diag.sort(key=lambda r: r["net_diff"])
    with open(os.path.join(OUT, "s5_test23_pair_diag.csv"), "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(diag[0].keys()))
        w.writeheader()
        w.writerows(diag)
    agg, cnt = defaultdict(float), defaultdict(int)
    for r in diag:
        for part in r["causes"].split(";"):
            c = part.split(":")[0]
            cnt[c] += 1
            if ":" in part:
                try:
                    agg[c] += float(part.split(":")[1])
                except ValueError:
                    pass
    with open(os.path.join(OUT, "s5_cause_summary.csv"), "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["cause", "n_pairs", "amount_cny_descriptive_only"])
        for c in sorted(cnt, key=lambda x: agg[x]):
            w.writerow([c, cnt[c], round(agg[c], 2)])
    # 基线独有事件（238）在test2/3的链净和（单列，不与pairs混加）
    seg_lookup_b = {r["event_id"]: r["segment"] for r in unmatched_b}
    sig_seg_f = {(s["contract"], parse_dt(s["datetime"])): s["segment"]
                 for s in signals if s["group"] == "filtered"}
    ub_t23 = defaultdict(float)
    for r in ub_rows:
        seg = seg_lookup_b.get(r["event_id"], "")
        if r["fill_status"] == "filled" and seg in ("test2", "test3"):
            ub_t23[seg] += float(r["net"])
    with open(os.path.join(OUT, "s5_unmatched_baseline_chain_net_test23.csv"), "w",
              newline="") as f:
        w = csv.writer(f)
        w.writerow(["segment", "unmatched_baseline_chain_net_sum"])
        for s, v in sorted(ub_t23.items()):
            w.writerow([s, round(v, 2)])

    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    pal = {"bg": "#0e1827", "surface": "#1b293c", "text": "#ecf2fa", "muted": "#acbcd0",
           "border": "#38485e", "accent": "#9bbff1", "s2": "#c9b1ff", "ok": "#88d9b2",
           "warn": "#f3ce8e", "danger": "#ff9f9c"}
    top3 = [r for r in diag if r["dir_agree"] == "yes" and r["roll_chain"] == "no"][:3] \
        or diag[:3]
    fig, axes = plt.subplots(len(top3), 2, figsize=(13, 3.2 * len(top3)),
                             facecolor=pal["bg"], width_ratios=[3, 1])
    for row_i, r in enumerate(top3):
        ax, axp = axes[row_i]
        bkc = event_key(r["baseline_event_id"])
        fkc = event_key(r["filtered_event_id"])
        contract = bkc[1]
        bc = bar_by_c.get(contract, {})
        d0 = min(parse_dt(r["b_entry_bar"]), parse_dt(r["f_entry_bar"])) - \
            datetime.timedelta(hours=6)
        d1 = max(parse_dt(r["b_exit_bar"]), parse_dt(r["f_exit_bar"])) + \
            datetime.timedelta(hours=2)
        dts = sorted(k for k in bc if d0 <= k <= d1)
        closes = [float(bc[k]["close"]) for k in dts]
        ax.plot(range(len(dts)), closes, color=pal["accent"], lw=1.2,
                label=f"{contract} close")
        marks = ((parse_dt(r["b_entry_bar"]), "b_fill@next-open", pal["ok"]),
                 (parse_dt(r["b_exit_bar"]), "b_exit", pal["ok"]),
                 (parse_dt(r["f_entry_bar"]), "f_fill@next-open", pal["s2"]),
                 (parse_dt(r["f_exit_bar"]), "f_exit", pal["s2"]))
        for kdt, tag, col in marks:
            if kdt in bc and kdt in dts:
                i = dts.index(kdt)
                ax.axvline(i, color=col, ls="--", lw=0.8)
                ax.annotate(tag, (i, closes[i]), color=col, fontsize=7)
        ax.set_title(f"{r['segment']} net_diff={r['net_diff']}  {r['baseline_event_id']}",
                     color=pal["text"], fontsize=8)
        ax.set_facecolor(pal["surface"])
        ax.tick_params(colors=pal["muted"], labelsize=6)
        for sp in ax.spines.values():
            sp.set_color(pal["border"])
        # 两组实际仓位 step（bar粒度分段常数，由入/退bar重建）
        def pos_series(entry_bar, exit_bar, d):
            out = []
            for k in dts:
                if parse_dt(entry_bar) <= k < parse_dt(exit_bar):
                    out.append(d)
                else:
                    out.append(0)
            return out
        bpos_s = pos_series(r["b_entry_bar"], r["b_exit_bar"], int(r["b_dir"]))
        fpos_s = pos_series(r["f_entry_bar"], r["f_exit_bar"], int(r["f_dir"]))
        axp.step(range(len(dts)), bpos_s, where="post", color=pal["ok"], lw=1.0,
                 label="baseline pos")
        axp.step(range(len(dts)), fpos_s, where="post", color=pal["s2"], lw=1.0,
                 label="filtered pos")
        axp.set_facecolor(pal["surface"])
        axp.set_title("position (lots)", color=pal["text"], fontsize=8)
        axp.tick_params(colors=pal["muted"], labelsize=6)
        for sp in axp.spines.values():
            sp.set_color(pal["border"])
        axp.legend(fontsize=6, labelcolor=pal["muted"], facecolor=pal["surface"])
    fig.text(0.01, 0.005,
             "close path (raw). Vertical lines mark the FILL BAR LABEL (= bar close time; "
             "actual fill is that bar's NEXT tradable open, label is not order time; close "
             "points are not fill prices). MFE/MAE: close path incl start 0 & leg exits; "
             "OHLC bound cols in s4_pairs_detail.csv.",
             color=pal["muted"], fontsize=8)
    fig.tight_layout()
    fig.savefig(os.path.join(OUT, "s5_top_drag_pairs.png"), dpi=110, facecolor=pal["bg"])
    print("chart: s5_top_drag_pairs.png")

    json.dump({"pairs": len(rows4), "unmatched_baseline": len(ub_rows),
               "unmatched_filtered": len(uf_rows), "chains": ns,
               "roll_continuations": n_roll, "pending": len(pending),
               "cause_summary": {c: [cnt[c], round(agg[c], 2)] for c in cnt},
               "unmatched_baseline_net_test23": dict(ub_t23), "fails": FAILS},
              open(os.path.join(OUT, "events_summary.json"), "w"), ensure_ascii=False, indent=1)
    if FAILS:
        print(f"\n{len(FAILS)} FAILURES")
        return 1
    print("\nALL PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
