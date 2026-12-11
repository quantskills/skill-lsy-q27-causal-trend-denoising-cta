#!/usr/bin/env python3
"""postprocess：仅用 out/ 已有 CSV 派生汇总表（不重演、不访问原始数据）。
输出 segment_metrics.csv（四段×两组：毛/费/滑/净/交易数/暴露）与 matches_overall.csv。
段归属：已平仓交易按 exit_trading_date 分段；暴露按 equity.csv bar 分数；
分段权益差（含跨段持仓）以 metrics.json 的 segment_pnls_cny 为准。"""
import csv
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = sys.argv[sys.argv.index("--outdir") + 1] if "--outdir" in sys.argv else os.path.join(HERE, "out")
GOLD = os.path.normpath(os.path.join(HERE, ".."))
sys.path.insert(0, HERE)
from runner import SPLITS, segment_of  # noqa: E402


def seg_of_td(td):
    return segment_of(td) or "out_of_range"


def main():
    trades = list(csv.DictReader(open(os.path.join(OUT, "trades.csv"))))
    equity = list(csv.DictReader(open(os.path.join(OUT, "equity.csv"))))
    metrics = json.load(open(os.path.join(OUT, "metrics.json")))

    # 每段指标（两组）：平仓交易按 exit 段归类
    seg_rows = []
    for group in ("baseline", "filtered"):
        closed = [t for t in trades if t["group"] == group and t["status"] == "CLOSED"]
        eq_rows = [r for r in equity if r["group"] == group]
        for seg, lo, hi in SPLITS:
            tc = [t for t in closed if seg_of_td(t["exit_trading_date"]) == seg]
            gross = sum(float(t["raw_gross"]) for t in tc)
            fee = sum(float(t["fee_total"]) for t in tc)
            slip = sum(float(t["slip_total"]) for t in tc)
            net = sum(float(t["net"]) for t in tc)
            er = [r for r in eq_rows if r["segment"] == seg]
            expo = (sum(1 for r in er if r["position"] != "0") / len(er)) if er else None
            seg_rows.append({"group": group, "segment": seg,
                             "closed_trades_exit_in_seg": len(tc),
                             "raw_gross_cny": round(gross, 2), "fees_cny": round(fee, 2),
                             "slippage_cny": round(slip, 2), "net_cny": round(net, 2),
                             "exposure_bar_fraction": round(expo, 4) if expo is not None else "",
                             "equity_diff_seg_cny": metrics["cost_scenarios"] and next(
                                 c["segment_pnls_cny"][seg] for c in metrics["cost_scenarios"]
                                 if c["scenario"] == "primary" and c["group"] == group)})
    with open(os.path.join(OUT, "segment_metrics.csv"), "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(seg_rows[0].keys()))
        w.writeheader()
        w.writerows(seg_rows)

    # 总体匹配
    lab = metrics
    tot_match = sum(st["n_match"] for st in lab["matches"].values())
    tot_b = sum(st["n_baseline"] for st in lab["matches"].values())
    tot_f = sum(st["n_filtered"] for st in lab["matches"].values())
    with open(os.path.join(OUT, "matches_overall.csv"), "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["scope", "n_match", "n_baseline", "n_filtered", "coverage",
                    "median_lag", "p90_lag", "unmatched_baseline", "unmatched_filtered"])
        for seg, st in lab["matches"].items():
            w.writerow([seg, st["n_match"], st["n_baseline"], st["n_filtered"],
                        round(st["coverage"], 6), st["median"], st["p90"],
                        st["unmatched_baseline"], st["unmatched_filtered"]])
        w.writerow(["overall", tot_match, tot_b, tot_f,
                    round(tot_match / tot_b, 6), "", "",
                    tot_b - tot_match, tot_f - tot_match])
    print("postprocess done: segment_metrics.csv, matches_overall.csv")


if __name__ == "__main__":
    main()
