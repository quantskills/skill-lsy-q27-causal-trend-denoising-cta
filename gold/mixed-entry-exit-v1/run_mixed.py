#!/usr/bin/env python3
"""mixed-entry-exit-v1 真实回放入口（四组 A/B/C/D，primary 口径）。

- fail-closed：冻结 SHA + 输入 SHA 基准核验（复用 run_real.fail_closed_checks）、
  网格日数/费率覆盖核验；任何漂移直接失败，不产出策略结果。
- 四组共享同一时间线/映射/换月计划/费率表；每组独立 MixedLedger。
- A/B 对齐硬断言：A vs 冻结 baseline、B vs 冻结 filtered，逐笔逐 bar 比对
  trades/fills/signals/equity（组名列除外）；不一致立即抛错停止。
- 事件匹配：共同参考事件 = A 组入场事件（对齐核验后等价于冻结 baseline 入场），
  每组分别做 [t,t+5] 前向一对一滞后匹配 + 冻结假突破标签。
- 仅 primary 费用口径（费×1、单边 1tick）；不引入新情景、不改任何冻结文件。
"""
import csv
import hashlib
import json
import os
import platform
import subprocess
import sys
from datetime import datetime

HERE = os.path.dirname(os.path.abspath(__file__))
GOLD = os.path.normpath(os.path.join(HERE, ".."))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(GOLD, "backtest"))
from runner import (FeeTable, build_mapping, load_bars, run_labels,  # noqa: E402
                    INITIAL_CNY, MULT, SPLITS, norm_dt, parse_dt)  # noqa: E402
import run_real  # noqa: E402  仅复用其 fail_closed_checks / 输入加载逻辑
from runner_mixed import MixedLedger, GROUPS  # noqa: E402

OUT = sys.argv[sys.argv.index("--outdir") + 1] if "--outdir" in sys.argv \
    else os.path.join(HERE, "out")
FROZEN_OUT = os.path.join(GOLD, "backtest", "out")
EV = os.path.join(GOLD, "evidence", "mixed-entry-exit-v1")


def sha(fp):
    h = hashlib.sha256()
    with open(fp, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def read_csv(path):
    with open(path, newline="") as f:
        return list(csv.DictReader(f))


def dump(name, rows, fields):
    with open(os.path.join(OUT, name), "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        for r in rows:
            w.writerow({k: r.get(k, "") for k in fields})


def assert_ab_alignment(ledgers):
    """A/B 逐笔逐 bar 对齐冻结输出（trades/fills/signals/equity）。"""
    pairs = [("A_raw_raw", "baseline"), ("B_kal_kal", "filtered")]
    for mine, frozen_name in pairs:
        for fname in ("trades.csv", "fills.csv", "signals.csv", "equity.csv"):
            frows = [r for r in read_csv(os.path.join(FROZEN_OUT, fname))
                     if r["group"] == frozen_name]
            mrows = [dict(r) for r in read_csv(os.path.join(OUT, fname))
                     if r["group"] == mine]
            for r in mrows:
                r["group"] = frozen_name
            if fname == "trades.csv":
                for rows in (frows, mrows):
                    for r in rows:
                        r.pop("mark_close", None)
                        r.pop("note", None)
            if frows != mrows:
                n = next((i for i, (a, b) in enumerate(zip(frows, mrows)) if a != b),
                         min(len(frows), len(mrows)))
                raise AssertionError(
                    f"AB alignment FAIL {mine} vs {frozen_name} {fname} "
                    f"row#{n} lens={len(frows)}/{len(mrows)}\n"
                    f"frozen={frows[n] if n < len(frows) else None}\n"
                    f"mine={mrows[n] if n < len(mrows) else None}")
        print(f"AB alignment OK: {mine} == frozen {frozen_name} "
              f"(trades/fills/signals/equity 逐行一致)")


def main():
    os.makedirs(OUT, exist_ok=True)
    run_real.fail_closed_checks()  # 冻结 SHA + 输入 SHA 基准（漂移即失败）

    merged = load_bars(os.path.join(GOLD, "data/supplement/merged-contract-bars-v1.csv"))
    candidate = load_bars(os.path.join(GOLD, "data/supplement/mapped-candidate-bars-v2.csv"))
    map_rows = read_csv(os.path.join(GOLD, "data/main-contract-map.csv"))
    fee_rows = read_csv(os.path.join(GOLD, "data/supplement/au-exchange-fees-by-date.csv"))
    tds = sorted({b["trading_date"] for b in candidate})
    assert len(tds) == 192 and len(candidate) == 20916 and len(merged) == 24069, \
        f"input shape drift: days={len(tds)} cand={len(candidate)} merged={len(merged)}"
    fee_table = FeeTable(fee_rows)
    eff = {(m["date"], m["pit_effective_symbol"].replace(".SHF", "")) for m in map_rows
           if m["pit_effective_symbol"]}
    lack = sorted(eff - set(fee_table.m))
    assert not lack, f"fee coverage gap: {lack[:5]}"
    active_window, roll_plan = build_mapping(map_rows)
    print(f"inputs OK: 192 days, merged={len(merged)}, candidate={len(candidate)}, "
          f"fee pairs={len(eff)}, rolls={sorted(roll_plan)}")

    mapped_set = {(b["contract"], norm_dt(b["datetime"])) for b in candidate}
    timeline = sorted(merged, key=lambda b: (parse_dt(b["datetime"]), b["contract"]))

    ledgers = {}
    for name, es, xs in GROUPS:
        lg = MixedLedger(name, fee_table, es, xs, slip_ticks=1, fee_mult=1.0)
        lg.run(timeline, active_window, roll_plan, mapped_set=mapped_set)
        ledgers[name] = lg
        print(f"replay {name} (entry={es}, exit={xs}): "
              f"signals={len(lg.signals)} fills={len(lg.fills)} "
              f"closed={len(lg.trades_closed)} rolls={len(lg.roll_events)}")

    # ---- 明细输出（schema 与冻结一致，便于对齐比对）----
    all_signals = [s for g in ledgers.values() for s in g.signals]
    all_fills = [f for g in ledgers.values() for f in g.fills]
    dump("signals.csv", all_signals,
         ["group", "contract", "datetime", "trading_date", "action", "x", "segment"])
    dump("fills.csv", all_fills,
         ["group", "contract", "datetime", "trading_date", "side", "direction", "price",
          "raw_open", "fee", "slip_cny", "reason", "close_type", "raw_gross", "net"])

    last_close = {}
    for b in candidate:
        last_close[b["contract"]] = b["close"]
    trade_rows = []
    for name, _, _ in GROUPS:
        lg = ledgers[name]
        for t in lg.trades_closed:
            trade_rows.append({"group": name, "contract": t.contract,
                               "direction": t.direction, "size_lots": t.size_lots,
                               "entry_bar": t.entry_bar, "entry_trading_date": t.entry_trading_date,
                               "entry_raw_open": t.entry_raw_open,
                               "entry_exec_price": t.entry_exec_price,
                               "exit_bar": t.exit_bar, "exit_trading_date": t.exit_trading_date,
                               "exit_raw_open": t.exit_raw_open,
                               "exit_reason": t.exit_reason,
                               "raw_gross": t.raw_gross, "slipped_exec_pnl": t.slipped_exec_pnl,
                               "fee_total": t.fee_total, "slip_total": t.slip_total,
                               "net": t.net, "status": "CLOSED"})
        for o in lg.open_positions(last_close):
            trade_rows.append({"group": name, "contract": o["contract"],
                               "direction": o["direction"], "size_lots": 1,
                               "entry_bar": o["entry_bar"], "entry_trading_date": "",
                               "entry_raw_open": o["entry_raw_open"],
                               "entry_exec_price": o["entry_exec_price"],
                               "exit_bar": "", "exit_trading_date": "",
                               "exit_raw_open": "", "exit_reason": "OPEN_FINAL",
                               "raw_gross": "", "slipped_exec_pnl": "",
                               "fee_total": "", "slip_total": "",
                               "net": o["unrealized_raw"], "status": "OPEN_FINAL_MARK",
                               "mark_close": o["mark_close"], "note": o["note"]})
    dump("trades.csv", trade_rows,
         ["group", "contract", "direction", "size_lots", "entry_bar", "entry_trading_date",
          "entry_raw_open", "entry_exec_price", "exit_bar", "exit_trading_date",
          "exit_raw_open", "exit_reason", "raw_gross", "slipped_exec_pnl", "fee_total",
          "slip_total", "net", "status", "mark_close", "note"])
    dump("equity.csv", [r for g in ledgers.values() for r in g.equity_rows],
         ["group", "datetime", "trading_date", "contract", "position", "equity", "segment"])
    with open(os.path.join(OUT, "events.csv"), "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["group", "kind", "contract", "datetime", "detail"])
        for name, _, _ in GROUPS:
            lg = ledgers[name]
            for e in lg.roll_events:
                w.writerow([name, f"ROLL_{e['leg']}", f"{e['old']}->{e['new']}",
                            e["datetime"], f"price={e['price']} raw_open={e['raw_open']}"])
            for e in lg.cancelled:
                w.writerow([name, "PENDING_CANCELLED", e["contract"], e["datetime"],
                            f"action={e['action']} signal_bar={e['signal_bar']}"])
            for e in lg.pending_final:
                w.writerow([name, "PENDING_FINAL", e["contract"], e["signal_bar"],
                            f"action={e['action']} (未成交,审计保留)"])

    # ---- A/B 冻结对齐（硬断言，失败即停止）----
    assert_ab_alignment(ledgers)

    # ---- 事件匹配与假突破标签（共同参考事件 = A 组入场事件）----
    common_events = ledgers["A_raw_raw"].entry_events
    matches_rows, fb_rows = [], []
    label_ref = None
    matched_event_ids = {}
    for name, _, _ in GROUPS:
        lab = run_labels(common_events, ledgers[name].entry_events, candidate)
        if label_ref is None:
            label_ref = lab
        matched_event_ids[name] = {
            b: (f, l) for seg, st in lab["matches"].items() for b, f, l in st["pairs"]}
        for seg, st in sorted(lab["matches"].items()):
            matches_rows.append({"group": name, "segment": seg, "n_match": st["n_match"],
                                 "n_baseline": st["n_baseline"], "n_group": st["n_filtered"],
                                 "coverage": st["coverage"], "median": st["median"],
                                 "p90": st["p90"], "unmatched_baseline": st["unmatched_baseline"],
                                 "unmatched_group": st["unmatched_filtered"]})
        # 假突破标签 × 匹配分解
        by_seg_events = {}
        for e in common_events:
            by_seg_events.setdefault(e.segment, []).append(e)
        for seg, evs in sorted(by_seg_events.items()):
            n_false_m = n_false_u = n_nr_m = n_nr_u = n_une_m = n_une_u = 0
            for e in evs:
                r = lab["labels"].get(e.event_id)
                lab_txt = (r.label if r else "UNEVALUABLE").upper()
                m = e.event_id in matched_event_ids[name]
                if lab_txt == "FALSE_BREAKOUT":
                    n_false_m, n_false_u = (n_false_m + 1, n_false_u) if m \
                        else (n_false_m, n_false_u + 1)
                elif lab_txt == "NO_RETURN":
                    n_nr_m, n_nr_u = (n_nr_m + 1, n_nr_u) if m else (n_nr_m, n_nr_u + 1)
                else:
                    n_une_m, n_une_u = (n_une_m + 1, n_une_u) if m else (n_une_m, n_une_u + 1)
            fb_rows.append({"group": name, "segment": seg,
                            "n_events": len(evs),
                            "false_matched": n_false_m, "false_unmatched": n_false_u,
                            "noreturn_matched": n_nr_m, "noreturn_unmatched": n_nr_u,
                            "uneval_matched": n_une_m, "uneval_unmatched": n_une_u})
    with open(os.path.join(OUT, "matches.csv"), "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(matches_rows[0]))
        w.writeheader()
        w.writerows(matches_rows)
    with open(os.path.join(OUT, "false_breakout_by_group.csv"), "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(fb_rows[0]))
        w.writeheader()
        w.writerows(fb_rows)
    # 公共事件明细（标签 + 每组合乎/滞后）
    with open(os.path.join(OUT, "common_events.csv"), "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["event_id", "contract", "segment", "t", "boundary", "direction",
                    "label", "reason"]
                   + [f"{n}_matched" for n, _, _ in GROUPS]
                   + [f"{n}_lag" for n, _, _ in GROUPS])
        for e in common_events:
            r = label_ref["labels"].get(e.event_id)
            row = [e.event_id, e.contract, e.segment, e.t, e.boundary, e.direction,
                   r.label if r else "", r.reason if r else ""]
            for name, _, _ in GROUPS:
                m = matched_event_ids[name].get(e.event_id)
                row.append("yes" if m else "no")
            for name, _, _ in GROUPS:
                m = matched_event_ids[name].get(e.event_id)
                row.append(m[1] if m else "")
            w.writerow(row)

    # A 组自匹配 sanity：覆盖率 100%、滞后全 0
    a_match = [r for r in matches_rows if r["group"] == "A_raw_raw"]
    assert all(r["n_match"] == r["n_baseline"] == r["n_group"] and r["median"] in (0, 0.0)
               for r in a_match), f"A self-match sanity fail: {a_match}"

    # ---- 分段指标（毛=盯市口径：净权益变化+费+滑；逐段闭合）----
    seg_rows = []
    for name, _, _ in GROUPS:
        lg = ledgers[name]
        eq = lg.equity_rows
        seg_pnls = lg.segment_pnls()
        prev_eq = INITIAL_CNY
        for seg, lo, hi in SPLITS:
            rows = [r for r in eq if r["segment"] == seg]
            fee_seg = sum(f["fee"] for f in lg.fills
                          if lo <= f["trading_date"] <= hi)
            slip_seg = sum(f["slip_cny"] for f in lg.fills
                           if lo <= f["trading_date"] <= hi)
            fill_seg = [f for f in lg.fills if lo <= f["trading_date"] <= hi]
            n_bars = len(rows)
            expo = (sum(1 for r in rows if r["position"] != 0) / n_bars) if n_bars else None
            peak, mdd = prev_eq, 0.0
            for r in rows:
                peak = max(peak, r["equity"])
                mdd = max(mdd, peak - r["equity"])
            net_chg = seg_pnls[seg]
            gross = round(net_chg + fee_seg + slip_seg, 6)
            seg_rows.append({"group": name, "segment": seg, "bars": n_bars,
                             "n_fills": len(fill_seg), "gross_mtm_cny": gross,
                             "fees_cny": round(fee_seg, 2), "slippage_cny": round(slip_seg, 2),
                             "net_equity_change_cny": round(net_chg, 2),
                             "exposure_bar_fraction": round(expo, 6) if expo is not None else "",
                             "max_dd_in_segment_cny": round(mdd, 2)})
            prev_eq = rows[-1]["equity"] if rows else prev_eq
    with open(os.path.join(OUT, "segment_metrics.csv"), "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(seg_rows[0]))
        w.writeheader()
        w.writerows(seg_rows)

    # ---- 汇总指标 ----
    metrics = {"groups": [], "labels_reference": label_ref["summary"],
               "notes": {
                   "mapping": "shift(1)代理映射, 非PIT",
                   "fee_basis": "交易所历史基础费×1; 单边1tick滑点; 平今按同trading_date",
                   "common_reference_events": "A组入场事件(与冻结baseline逐笔对齐)",
                   "dev_is_exploratory": "全部已看时段为探索性诊断, 不称新OOS",
                   "final_position": "按最后rawclose盯市, 不隐含平仓费"}}
    for name, es, xs in GROUPS:
        lg = ledgers[name]
        eq = lg.equity_rows
        n_bars = {seg: sum(1 for r in eq if r["segment"] == seg) for seg, _, _ in SPLITS}
        exposure = {seg: round(sum(1 for r in eq if r["segment"] == seg and
                                   r["position"] != 0) / n_bars[seg], 6)
                    for seg, _, _ in SPLITS}
        metrics["groups"].append({
            "group": name, "entry_src": es, "exit_src": xs,
            "n_signals": len(lg.signals), "n_fills": len(lg.fills),
            "n_trades_closed": len(lg.trades_closed),
            "n_roll_legs": len(lg.roll_events),
            "n_cancelled_pending": len(lg.cancelled),
            "n_pending_final": len(lg.pending_final),
            "realized_raw_gross_cny": round(lg.realized_raw, 2),
            "fees_cny": round(lg.fee_cum, 2),
            "slippage_cny": round(lg.slip_cum, 2),
            "net_realized_cny": round(lg.realized_raw - lg.fee_cum - lg.slip_cum, 2),
            "final_equity_cny": round(eq[-1]["equity"], 2) if eq else None,
            "max_drawdown_cny": round(lg.max_dd, 2),
            "exposure_bar_fraction": exposure,
            "segment_pnls_cny": lg.segment_pnls(),
            "open_final_positions": len(lg.open_positions(last_close))})
    with open(os.path.join(OUT, "metrics.json"), "w") as f:
        json.dump(metrics, f, ensure_ascii=False, indent=1, default=str)

    manifest = {
        "run_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "python": subprocess.run([sys.executable, "--version"],
                                 capture_output=True, text=True).stdout.strip(),
        "platform": platform.platform(),
        "command": "python3 mixed-entry-exit-v1/run_mixed.py --outdir out",
        "cwd": GOLD,
        "entry_src_exit_src": {n: {"entry": e, "exit": x} for n, e, x in GROUPS},
        "inputs": {fp: sha(os.path.join(GOLD, fp)) for fp in
                   ["configs/protocol.offline-frozen.md", "configs/offline-machine.json",
                    "data/supplement/merged-contract-bars-v1.csv",
                    "data/supplement/mapped-candidate-bars-v2.csv",
                    "data/main-contract-map.csv",
                    "data/supplement/au-exchange-fees-by-date.csv",
                    "reports/calendar-vs-map.csv",
                    "dev/cta_core/rules.py", "dev/cta_core/kalman.py", "dev/cta_core/labels.py",
                    "backtest/runner.py", "backtest/run_real.py",
                    "backtest/out/trades.csv", "backtest/out/fills.csv",
                    "backtest/out/signals.csv", "backtest/out/equity.csv"]},
        "code_sha256": {fp: sha(os.path.join(HERE, fp)) for fp in
                        ("runner_mixed.py", "run_mixed.py")},
        "single_run": True, "no_post_result_tuning": True,
        "primary_cost_only": True}
    manifest["outputs_sha256"] = {
        f: sha(os.path.join(OUT, f)) for f in sorted(os.listdir(OUT)) if f != "manifest.json"}
    with open(os.path.join(OUT, "manifest.json"), "w") as f:
        json.dump(manifest, f, ensure_ascii=False, indent=1)
    print("outputs:", sorted(os.listdir(OUT)))
    print("DONE")


if __name__ == "__main__":
    main()
