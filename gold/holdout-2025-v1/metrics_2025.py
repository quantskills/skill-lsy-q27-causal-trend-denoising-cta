#!/usr/bin/env python3
"""metrics_2025.py — 2025 留出期补充指标计算（不改动冻结引擎与既有输出）。

指标（全部从 out-2025 输出或同路径确定性重建的账本状态推导）:
  1. 全年最大回撤: 金额(CNY) + 口径%(回撤相对其前权益峰值)；逐季亦列。
  2. 持仓 bar 暴露: 权益序列中 |position|>0 的 bar 占比（mapped bar 口径），
     分多/空、分季度。
  3. 毛损益 / 成本后净损益 / 手续费 / 滑点（平仓口径；2025 无 OPEN_FINAL 持仓）。
  4. 事件匹配与假突破: 与冻结轮同定义——基线=A 组入场事件；C 组事件按
     (contract,segment) 内 t 索引匹配，滞后=匹配事件 t 差；假突破标签=
     t+1..t+5 连续 5 根未返越入场通道边界（build_label_sequences 越界即不可评价）。
     样本数 = A 组入场事件总数、可评价数、假突破数、匹配数/覆盖率/中位与p90滞后。
  5. 预热核实: 2024 预热 bar 数、首个 evaluate bar 时 count、首个信号/成交时间、
     首日(20250102) fallback dominant 使用情况——对照 PROTOCOL-FREEZE-2025 §4/§5。

输出: out-2025/metrics-2025.json（全部数字可复算，过程值一并落盘）
"""
import csv
import json
import os
import sys
from collections import defaultdict

HERE = os.path.dirname(os.path.abspath(__file__))
GOLD = os.path.normpath(os.path.join(HERE, ".."))
sys.path.insert(0, os.path.join(GOLD, "backtest"))
sys.path.insert(0, os.path.join(GOLD, "mixed-entry-exit-v1"))
sys.path.insert(0, os.path.join(GOLD, "dev"))

import runner  # noqa: E402,E401
from runner import INITIAL_CNY, FeeTable, build_mapping, load_bars, parse_dt  # noqa: E402

sys.path.insert(0, HERE)
import run_holdout_2025 as R  # noqa: E402

OUT = os.path.join(HERE, "out-2025")


def max_dd(series):
    """series: [(key, equity)] 按序; 返回 (dd金额, dd%, 峰key, 谷key, 峰值)."""
    peak, peak_key = None, None
    best = (0.0, 0.0, None, None, None)
    for k, eq in series:
        if peak is None or eq > peak:
            peak, peak_key = eq, k
        dd = peak - eq
        if dd > best[0]:
            best = (dd, dd / peak if peak else 0.0, peak_key, k, peak)
    return best


def main():
    merged = load_bars(os.path.join(R.D2025, "merged-contract-bars-2025.csv"))
    map_rows = list(csv.DictReader(open(os.path.join(R.D2025, "main-contract-map-2025.csv"))))
    fee_rows = list(csv.DictReader(open(os.path.join(R.D2025, "au-exchange-fees-by-date-2025.csv"))))
    merged = R.mark_mapped(merged, map_rows)
    candidate = [b for b in merged if b["mapped"]]

    ledgers, _, _, _ = R.run_groups(merged, map_rows, fee_rows,
                                    R.SPLITS_2025, R.GROUPS_AC)

    # ---- 预热核实（协议 §4: 2024 仅作预热；不足则推迟并记录）----
    pre = [b for b in merged if b["trading_date"] < "20250101"]
    pre_by_sym = defaultdict(int)
    for b in pre:
        pre_by_sym[b["contract"]] += 1
    first_eval = {}   # group -> (datetime, count_at_bar) 首个 active-window 内 evaluate
    for name, lg in ledgers.items():
        sig = lg.signals
        first_eval[name] = {
            "first_signal": sig[0]["datetime"] if sig else None,
            "first_signal_td": sig[0]["trading_date"] if sig else None,
            "first_fill": lg.fills[0]["datetime"] if lg.fills else None,
            "n_signals": len(sig), "n_fills": len(lg.fills),
        }
    warmup_report = {
        "pre_2024_bars_total": len(pre),
        "pre_2024_bars_by_contract": dict(pre_by_sym),
        "first_eval_day_bars_available": sum(
            1 for b in merged if b["contract"] == "AU2504.SHF"
            and b["trading_date"] <= "20250103"),
        "warmup_required": 120,
        "preheat_sufficient": len(pre) >= 120,
        "day1_20250102_unmapped": {
            "bars_in_timeline_state_only": sum(
                1 for b in merged if b["trading_date"] == "20250102"),
            "reason": "首日 pit 留空 → 不映射（冻结 2026 输入逐字节证实的约定:"
                      "candidate 不含首日 bar；首日 bar 仅更新引擎状态/预热，"
                      "不产生权益行与 t 索引）；信号自 active_window 首日"
                      "(首个非空 pit=20250103) 起"},
        "group_firsts": first_eval,
    }

    # ---- 1. 最大回撤（金额 + %）----
    dd_report = {}
    for name, lg in ledgers.items():
        series = [(r["datetime"], r["equity"]) for r in lg.equity_rows]
        dd, pct, pk, tr, peak = max_dd(series)
        by_seg = defaultdict(list)
        for r in lg.equity_rows:
            by_seg[r["segment"]].append((r["datetime"], r["equity"]))
        seg_dd = {}
        for seg, s in sorted(by_seg.items()):
            d2, p2, _, _, _ = max_dd(s)
            seg_dd[seg] = {"max_dd_cny": round(d2, 2),
                           "max_dd_pct_of_peak": round(p2, 6)}
        dd_report[name] = {
            "max_dd_cny": round(dd, 2),
            "max_dd_pct_of_preceding_peak": round(pct, 6),
            "peak_before_trough": pk, "trough": tr, "peak_equity": round(peak, 2),
            "note": "回撤口径 = 盯市权益(含费用滑点)相对其前运行峰值",
            "by_quarter": seg_dd}

    # ---- 2. 持仓 bar 暴露（mapped bar 口径）----
    expo = {}
    for name, lg in ledgers.items():
        rows = lg.equity_rows
        n = len(rows)
        by_seg = defaultdict(lambda: [0, 0, 0, 0])  # tot, long, short, flat
        for r in rows:
            s = by_seg[r["segment"]]
            s[0] += 1
            if r["position"] > 0:
                s[1] += 1
            elif r["position"] < 0:
                s[2] += 1
            else:
                s[3] += 1
        tot_l = sum(v[1] for v in by_seg.values())
        tot_s = sum(v[2] for v in by_seg.values())
        expo[name] = {
            "bars_total": n,
            "bars_long": tot_l, "bars_short": tot_s,
            "exposure_pct": round((tot_l + tot_s) / n, 6),
            "by_quarter": {seg: {"bars": v[0], "long": v[1], "short": v[2],
                                 "exposure_pct": round((v[1] + v[2]) / v[0], 6)}
                           for seg, v in sorted(by_seg.items())}}

    # ---- 3. 毛/净损益 ----
    pnl = {}
    for name, lg in ledgers.items():
        closed = lg.trades_closed
        gross = sum(t.raw_gross for t in closed)
        net = sum(t.net for t in closed)
        fees = sum(t.fee_total for t in closed)
        slip = sum(t.slip_total for t in closed)
        open_pos = lg.open_positions({b["contract"]: b["close"] for b in candidate})
        pnl[name] = {
            "gross_raw_pnl": round(gross, 2),
            "net_after_costs": round(net, 2),
            "fees": round(fees, 2), "slippage": round(slip, 2),
            "open_final_positions": len(open_pos),
            "check": abs(net - (gross - fees - slip)) < 1e-6}

    # ---- 4. 事件匹配 + 假突破（冻结定义）----
    base = ledgers["A_raw_raw"].entry_events
    filt = ledgers["C_raw_kal"].entry_events
    seg25 = R.seg_of_factory(R.SPLITS_2025)
    orig_seg = runner.segment_of
    runner.segment_of = seg25          # build_label_sequences 用 runner 全局 segment_of
    try:
        lab = runner.run_labels(base, filt, candidate)
    finally:
        runner.segment_of = orig_seg
    matches = {seg: {"n_match": st["n_match"], "n_baseline": st["n_baseline"],
                     "n_group": st["n_filtered"], "coverage": st["coverage"],
                     "median_lag": st["median"], "p90_lag": st["p90"]}
               for seg, st in sorted(lab["matches"].items())}
    lab_summary = lab["summary"]
    # 匹配 × 假突破 交叉（A 事件按 C 匹配与否分解）
    matched_ids = set()
    for seg, st in lab["matches"].items():
        for b_id, f_id, lag in st["pairs"]:
            matched_ids.add(b_id)
    fb_cross = {"false_matched": 0, "false_unmatched": 0,
                "noreturn_matched": 0, "noreturn_unmatched": 0,
                "uneval_matched": 0, "uneval_unmatched": 0}
    n_by_seg_events = defaultdict(int)
    for e in base:
        n_by_seg_events[e.segment] += 1
        r = lab["labels"].get(e.event_id)
        txt = (r.label if r else "UNEVALUABLE").upper()
        m = e.event_id in matched_ids
        key = {"FALSE_BREAKOUT": "false", "NO_RETURN": "noreturn"}.get(txt, "uneval")
        fb_cross[f"{key}_{'matched' if m else 'unmatched'}"] += 1
    events_report = {
        "definition": {
            "baseline_events": "A_raw_raw 入场事件(信号bar收盘,每根bar至多一个pending)",
            "match": "同一 (contract,segment) 内按 t 索引: C 事件匹配其后首个未匹配A事件",
            "lag": "匹配对 t 之差(C_t - A_t), bar 数",
            "false_breakout": "入场后 t+1..t+5 任一 close 回穿/触及入场通道边界"
                              "(long: C<=B; short: C>=B, 等号计入) → 假突破成立;"
                              " 5根均未回穿记 NO_RETURN; 未来不足5根或跨换月→UNEVALUABLE",
            "interpretation_limits": "匹配只是事件对账(C 事件在窗内匹配 A 事件),"
                              "不是滤波过滤的证据; NO_RETURN(未回穿)不是真突破证明,"
                              "仅表示5根窗口内未被证伪",
            "segmentation": "(contract,segment) 独立分组, 禁止跨段混用 t"},
        "baseline_entry_events_A": len(base),
        "C_entry_events": len(filt),
        "labels_summary": lab_summary,
        "matches_by_quarter": matches,
        "false_breakout_x_match": {**fb_cross,
                                   "n_events_by_quarter": dict(n_by_seg_events)},
    }

    out = {
        "initial_cny": INITIAL_CNY,
        "warmup_verification": warmup_report,
        "max_drawdown": dd_report,
        "bar_exposure": expo,
        "pnl": pnl,
        "events": events_report,
        "C_minus_A": {
            "net_after_costs": round(pnl["C_raw_kal"]["net_after_costs"]
                                     - pnl["A_raw_raw"]["net_after_costs"], 2),
            "gross_raw": round(pnl["C_raw_kal"]["gross_raw_pnl"]
                               - pnl["A_raw_raw"]["gross_raw_pnl"], 2),
            "max_dd_cny": round(dd_report["C_raw_kal"]["max_dd_cny"]
                                - dd_report["A_raw_raw"]["max_dd_cny"], 2),
        },
    }
    with open(os.path.join(OUT, "metrics-2025.json"), "w") as f:
        json.dump(out, f, ensure_ascii=False, indent=2)
    print(json.dumps(out, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
