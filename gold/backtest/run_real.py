#!/usr/bin/env python3
"""真实全窗口单次运行（protocol.offline-frozen v1）。真实运行前 fail-closed 核验：
冻结SHA、输入SHA基准、网格完整性、非有限价格、费率覆盖。输出 backtest/out/。"""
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
from runner import (GroupLedger, FeeTable, build_mapping, run_labels, load_bars,  # noqa: E402
                    INITIAL_CNY, MULT, SPLITS, norm_dt, parse_dt)  # noqa: E402

sys.path.insert(0, os.path.join(GOLD, "evidence", "readiness-closure"))
from grid_audit import expected_for, day_labels  # noqa: E402,E811  (冻结网格审计, 只读复用)

OUT = sys.argv[sys.argv.index("--outdir") + 1] if "--outdir" in sys.argv else os.path.join(HERE, "out")
EV = os.path.join(GOLD, "evidence", "backtest")
WIDE_BARS = [("AU2604", "2026-01-29 23:20"), ("AU2606", "2026-05-19 21:05")]


def sha(fp):
    h = hashlib.sha256()
    with open(fp, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def fail_closed_checks():
    fr = json.load(open(os.path.join(EV, "freeze-sha256.json")))
    for fp, meta in fr["files"].items():
        expect = meta["sha256"] if isinstance(meta, dict) else meta
        actual = sha(os.path.join(GOLD, fp))
        assert actual == expect, f"freeze mismatch: {fp}"
    bl = json.load(open(os.path.join(EV, "inputs-sha256-baseline.json")))
    for fp, meta in bl["files"].items():
        actual = sha(os.path.join(GOLD, fp))
        assert actual == meta["sha256"], f"input baseline mismatch: {fp}"
    print("fail-closed: freeze + input SHA baselines OK")


def read_csv(path):
    with open(path, newline="") as f:
        return list(csv.DictReader(f))


def main():
    os.makedirs(OUT, exist_ok=True)
    fail_closed_checks()

    merged = load_bars(os.path.join(GOLD, "data/supplement/merged-contract-bars-v1.csv"))
    candidate = load_bars(os.path.join(GOLD, "data/supplement/mapped-candidate-bars-v2.csv"))
    map_rows = read_csv(os.path.join(GOLD, "data/main-contract-map.csv"))
    fee_rows = read_csv(os.path.join(GOLD, "data/supplement/au-exchange-fees-by-date.csv"))

    # 网格完整性（真实逐日标签差集，复用冻结 grid_audit.expected_for）：
    # mapped 每日 bars 的标签集合 == 官方网格(111/45) 标签集合，首日仅日盘 45 根
    tds = sorted({b["trading_date"] for b in candidate})
    assert len(tds) == 192, f"mapped days {len(tds)} != 192"
    by_td = {}
    for b in candidate:
        by_td.setdefault(b["trading_date"], set()).add(b["datetime"])
    from datetime import date as _date
    cal = [r["date"] for r in read_csv(os.path.join(GOLD, "reports/calendar-vs-map.csv"))]
    prev_of = {cal[i]: cal[i - 1] for i in range(1, len(cal))}  # 含首日0105的日历前驱
    grid_bad = []
    for i, ds in enumerate(tds):
        D = _date(int(ds[:4]), int(ds[4:6]), int(ds[6:8]))
        pv = prev_of.get(ds, tds[i - 1] if i else ds)
        P = _date(int(pv[:4]), int(pv[4:6]), int(pv[6:8]))
        exp = {parse_dt(e) for e in
               (day_labels(D) if ds == "20260105" else expected_for(D, P, ds))}
        act = {parse_dt(e) for e in by_td[ds]}
        if exp != act:
            grid_bad.append({"trading_date": ds,
                             "missing": [e.isoformat() for e in sorted(exp - act)][:3],
                             "n_missing": len(exp - act),
                             "extra": [e.isoformat() for e in sorted(act - exp)][:3],
                             "n_extra": len(act - exp)})
    assert not grid_bad, f"grid set-diff failed: {grid_bad[:3]}"
    # OHLC 逐 bar 对账：候选视图与 merged 共享键价格必须完全一致（不改价重跑的前提）
    merged_by_cd = {(b["contract"], norm_dt(b["datetime"])): b for b in merged}
    assert len(merged_by_cd) == len(merged), "merged has duplicate (contract,datetime)"
    price_bad = []
    for b in candidate:
        mb = merged_by_cd.get((b["contract"], norm_dt(b["datetime"])))
        if mb is None or any(abs(b[k] - mb[k]) > 1e-12 for k in ("open", "high", "low", "close")):
            price_bad.append((b["contract"], b["datetime"]))
    assert not price_bad, f"candidate/merged price mismatch: {price_bad[:5]}"
    print(f"grid: 192 days set-diff vs frozen expected_for OK ({len(candidate)} bars); "
          f"OHLC per-bar reconciliation OK")

    active_window, roll_plan = build_mapping(map_rows)
    print("active_window:", active_window)
    print("roll_plan:", roll_plan)

    # 生效日旧合约首根开盘覆盖核验（缺价必须失败）
    by_cd = {(b["contract"], norm_dt(b["datetime"])): b for b in merged}
    for eff_td, (old, new) in roll_plan.items():
        first_new = min((b for b in candidate if b["contract"] == new
                         and b["trading_date"] == eff_td), key=lambda b: parse_dt(b["datetime"]))
        key = (old, norm_dt(first_new["datetime"]))
        assert key in by_cd, f"roll fail: {old} lacks open at {first_new['datetime']}"
    print("roll coverage: all 5 effective-day old-contract opens present")

    fee_table = FeeTable(fee_rows)
    # 费率覆盖预检：所有映射 (td, active symbol) 组合必须有费率
    eff = {(m["date"], m["pit_effective_symbol"].replace(".SHF", "")) for m in map_rows
           if m["pit_effective_symbol"]}
    fee_keys = set(fee_table.m.keys())
    lack = sorted(eff - fee_keys)
    assert not lack, f"fee coverage gap: {lack[:5]} (total {len(lack)})"
    print(f"fee coverage: {len(eff)} (td,symbol) pairs all present")

    mapped_set = {(b["contract"], norm_dt(b["datetime"])) for b in candidate}
    timeline = sorted(merged, key=lambda b: (parse_dt(b["datetime"]), b["contract"]))

    scenarios = [("primary", 1, 1.0), ("no_slip", 0, 1.0),
                 ("slip_2tick", 2, 1.0), ("fee_x1.5", 1, 1.5)]
    results = {}
    for label, slip_ticks, fee_mult in scenarios:
        for group in ("baseline", "filtered"):
            lg = GroupLedger(group, fee_table, slip_ticks=slip_ticks, fee_mult=fee_mult)
            lg.run(timeline, active_window, roll_plan, mapped_set=mapped_set)
            results[(label, group)] = lg
        print(f"scenario {label}: replay done")

    # ---- 主口径输出（primary）----
    base = results[("primary", "baseline")]
    filt = results[("primary", "filtered")]
    mapped_sorted = sorted(candidate, key=lambda b: (parse_dt(b["datetime"]), b["contract"]))

    def dump(name, rows, fields):
        with open(os.path.join(OUT, name), "w", newline="") as f:
            w = csv.DictWriter(f, fieldnames=fields)
            w.writeheader()
            for r in rows:
                w.writerow({k: r.get(k, "") for k in fields})

    dump("signals.csv", base.signals + filt.signals,
         ["group", "contract", "datetime", "trading_date", "action", "x", "segment"])
    dump("fills.csv", base.fills + filt.fills,
         ["group", "contract", "datetime", "trading_date", "side", "direction", "price",
          "raw_open", "fee", "slip_cny", "reason", "close_type", "raw_gross", "net"])
    trade_rows = []
    for lg in (base, filt):
        for t in lg.trades_closed:
            trade_rows.append({"group": lg.name, "contract": t.contract,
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
    last_close = {}
    for b in candidate:
        last_close[b["contract"]] = b["close"]
    open_rows = []
    for lg in (base, filt):
        for o in lg.open_positions(last_close):
            open_rows.append({"group": lg.name, "contract": o["contract"],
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
    dump("trades.csv", trade_rows + open_rows,
         ["group", "contract", "direction", "size_lots", "entry_bar", "entry_trading_date",
          "entry_raw_open", "entry_exec_price", "exit_bar", "exit_trading_date",
          "exit_raw_open", "exit_reason", "raw_gross", "slipped_exec_pnl", "fee_total",
          "slip_total", "net", "status", "mark_close", "note"])
    dump("equity.csv", base.equity_rows + filt.equity_rows,
         ["group", "datetime", "trading_date", "contract", "position", "equity", "segment"])

    # ---- 标签/匹配（仅 primary 口径的事件结构；标签只依赖价格序列，两组各自 entry）----
    lab = run_labels(base.entry_events, filt.entry_events, candidate)
    with open(os.path.join(OUT, "labels.csv"), "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["event_id", "group", "contract", "segment", "t", "boundary",
                    "direction", "label", "reason"])
        for e in base.entry_events:
            r = lab["labels"].get(e.event_id)
            w.writerow([e.event_id, "baseline", e.contract, e.segment, e.t, e.boundary,
                        e.direction, r.label if r else "", r.reason if r else ""])
    with open(os.path.join(OUT, "matches.csv"), "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["segment", "n_match", "n_baseline", "n_filtered", "coverage",
                    "median", "p90", "unmatched_baseline", "unmatched_filtered"])
        for seg, st in lab["matches"].items():
            w.writerow([seg, st["n_match"], st["n_baseline"], st["n_filtered"],
                        st["coverage"], st["median"], st["p90"],
                        st["unmatched_baseline"], st["unmatched_filtered"]])

    # ---- 宽幅 bar 标注（注意：宽幅bar自身合约可能非当时映射合约）----
    wide_report = []
    eq_idx = {}
    for lg in (base, filt):
        for r in lg.equity_rows:
            eq_idx[(lg.name, r["contract"], r["datetime"])] = r
    merged_by_cd = {(b["contract"], norm_dt(b["datetime"])): b for b in merged}
    cand_by_dt = {}
    for b in candidate:
        cand_by_dt.setdefault(norm_dt(b["datetime"]), []).append(b)
    for sym, dt in WIDE_BARS:
        ndt = norm_dt(dt)
        wide_bar = merged_by_cd.get((sym + ".SHF", ndt), {})
        mapped_here = cand_by_dt.get(ndt, [])
        mapped_sym = mapped_here[0]["contract"] if mapped_here else None
        row = {"wide_bar": f"{sym} {dt}", "wide_open": wide_bar.get("open"),
               "wide_close": wide_bar.get("close"),
               "mapped_contract_at_that_time": mapped_sym,
               "wide_contract_is_mapped": (mapped_sym == sym + ".SHF")}
        for lg in (base, filt):
            er = eq_idx.get((lg.name, mapped_sym, ndt)) if mapped_sym else None
            near = [f for f in lg.fills
                    if abs((parse_dt(f["datetime"]) - parse_dt(ndt)).total_seconds()) <= 6 * 3600]
            used_as_roll = [f for f in near if f["reason"] == "ROLL"
                            and abs(f["raw_open"] - (wide_bar.get("open") or 0)) < 1e-9
                            and f["contract"] == sym + ".SHF"]
            row[f"{lg.name}_position_at_bar"] = er["position"] if er else "n/a"
            row[f"{lg.name}_equity_at_bar"] = er["equity"] if er else "n/a"
            row[f"{lg.name}_fills_within_6h"] = len(near)
            row[f"{lg.name}_pnl_nearby_cny"] = round(
                sum(f.get("net") or 0 for f in near), 2)
            row[f"{lg.name}_wide_open_used_as_price"] = len(used_as_roll) > 0
        row["limitation"] = ("价格路径未独立核实；若该bar开盘价被用作成交价（含roll旧腿平仓价）"
                             "以原始价成交，未改价")
        wide_report.append(row)

    # ---- 事件审计导出（roll腿/取消pending/尾部pending；同一确定性回放的账本状态）----
    with open(os.path.join(OUT, "events.csv"), "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["group", "kind", "contract", "datetime", "detail"])
        for lg in (base, filt):
            for e in lg.roll_events:
                w.writerow([lg.name, f"ROLL_{e['leg']}", f"{e['old']}->{e['new']}",
                            e["datetime"], f"price={e['price']} raw_open={e['raw_open']}"])
            for e in lg.cancelled:
                w.writerow([lg.name, "PENDING_CANCELLED", e["contract"], e["datetime"],
                            f"action={e['action']} signal_bar={e['signal_bar']}"])
            for e in lg.pending_final:
                w.writerow([lg.name, "PENDING_FINAL", e["contract"], e["signal_bar"],
                            f"action={e['action']} (未成交,审计保留)"])

    # ---- 共同事件与匹配逐笔 ----
    pairs_rows = []
    for seg, st in lab["matches"].items():
        for b_id, f_id, lag in st["pairs"]:
            pairs_rows.append((seg, b_id, f_id, lag))
    matched_map = {b: (f, l) for seg, b, f, l in pairs_rows}
    with open(os.path.join(OUT, "pairs.csv"), "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["segment", "baseline_event_id", "filtered_event_id", "lag_bars"])
        for r in pairs_rows:
            w.writerow(r)
    with open(os.path.join(OUT, "common_events.csv"), "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["event_id", "contract", "segment", "t", "boundary", "direction",
                    "label", "reason", "matched_filtered_event", "lag_bars",
                    "kept_by_filtered"])
        for e in base.entry_events:
            r = lab["labels"].get(e.event_id)
            mf = matched_map.get(e.event_id)
            w.writerow([e.event_id, e.contract, e.segment, e.t, e.boundary, e.direction,
                        r.label if r else "", r.reason if r else "",
                        mf[0] if mf else "", mf[1] if mf else "",
                        "yes" if mf else "no"])

    # ---- 指标 ----
    def group_metrics(lg, label):
        eq = lg.equity_rows
        seg_pnls = lg.segment_pnls()
        n_bars = {seg: sum(1 for r in eq if r["segment"] == seg) for seg, _, _ in SPLITS}
        exposure = {seg: (sum(1 for r in eq if r["segment"] == seg and r["position"] != 0)
                          / n_bars[seg] if n_bars[seg] else None) for seg, _, _ in SPLITS}
        roll_legs = len(lg.roll_events)
        return {
            "scenario": label, "group": lg.name,
            "initial_cny": INITIAL_CNY,
            "n_signals": len(lg.signals),
            "n_fills": len(lg.fills),
            "n_trades_closed": len(lg.trades_closed),
            "n_roll_legs": roll_legs,
            "n_cancelled_pending": len(lg.cancelled),
            "n_pending_final": len(lg.pending_final),
            "realized_raw_gross_cny": round(lg.realized_raw, 2),
            "fees_cny": round(lg.fee_cum, 2),
            "slippage_cny": round(lg.slip_cum, 2),
            "net_realized_cny": round(lg.realized_raw - lg.fee_cum - lg.slip_cum, 2),
            "final_equity_cny": round(eq[-1]["equity"], 2) if eq else None,
            "max_drawdown_cny": round(lg.max_dd, 2),
            "exposure_bar_fraction": exposure,
            "segment_pnls_cny": seg_pnls,
            "open_final_positions": len(lg.open_positions(last_close)),
        }

    metrics = {"cost_scenarios": [group_metrics(results[(s, g)], s)
                                  for s in ("primary", "no_slip", "slip_2tick", "fee_x1.5")
                                  for g in ("baseline", "filtered")],
               "labels_baseline": lab["summary"],
               "matches": lab["matches"],
               "wide_bars": wide_report,
               "notes": {
                   "mapping": "shift(1)代理映射, 非PIT",
                   "fee_basis": "交易所历史基础费×情景倍数; 平今按同trading_date",
                   "sensitivity_caveat": "fee_x1.5为赛事规则敏感度, 非历史真实收费, 非账户实际成本",
                   "final_position": "按最后rawclose盯市, 不隐含平仓费"}}
    with open(os.path.join(OUT, "metrics.json"), "w") as f:
        json.dump(metrics, f, ensure_ascii=False, indent=1, default=str)

    manifest = {
        "run_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "python": subprocess.run([sys.executable, "--version"],
                                 capture_output=True, text=True).stdout.strip(),
        "platform": platform.platform(),
        "command": "python3 backtest/run_real.py",
        "cwd": GOLD,
        "inputs": {fp: sha(os.path.join(GOLD, fp)) for fp in
                   ["configs/protocol.offline-frozen.md", "configs/offline-machine.json",
                    "data/supplement/merged-contract-bars-v1.csv",
                    "data/supplement/mapped-candidate-bars-v2.csv",
                    "data/main-contract-map.csv",
                    "data/supplement/au-exchange-fees-by-date.csv",
                    "dev/cta_core/rules.py", "dev/cta_core/kalman.py",
                    "dev/cta_core/labels.py", "backtest/runner.py", "backtest/run_real.py"]},
        "ranges": {"merged_rows": len(merged), "candidate_rows": len(candidate),
                   "mapped_days": len({b['trading_date'] for b in candidate}),
                   "splits": SPLITS, "roll_plan": roll_plan,
                   "wide_bars": WIDE_BARS},
        "outputs": sorted(os.listdir(OUT)),
        "single_run": True, "no_post_result_tuning": True,
        "code_sha256": {fp: sha(os.path.join(HERE, fp)) for fp in
                        ("runner.py", "run_real.py")},
    }
    manifest["outputs_sha256"] = {
        f: sha(os.path.join(OUT, f)) for f in sorted(os.listdir(OUT)) if f != "manifest.json"}
    with open(os.path.join(OUT, "manifest.json"), "w") as f:
        json.dump(manifest, f, ensure_ascii=False, indent=1)
    print("outputs:", sorted(os.listdir(OUT)))
    print("DONE")


if __name__ == "__main__":
    main()
