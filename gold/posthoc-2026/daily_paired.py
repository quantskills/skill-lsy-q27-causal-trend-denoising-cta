#!/usr/bin/env python3
"""daily_paired.py — 事后短窗(20261026..20261103) 逐日配对诊断（步骤3/4）。

输入与 run_posthoc_2026.py 完全同源（同一批机械留证），构建序列亦相同；
逐日输出 A/C 成本后配对损益、换手、持仓暴露、窗内回撤与共同入退场诊断。
不产生任何调参; 短窗样本仅作记录, 不冒充前瞻样本。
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
sys.path.insert(0, HERE)

import runner  # noqa: E402
from runner import FeeTable, build_mapping, load_bars, norm_dt, parse_dt  # noqa: E402
import runner_mixed  # noqa: E402
from runner_mixed import MixedLedger  # noqa: E402
import run_posthoc_2026 as P  # noqa: E402


def build_ledgers():
    merged = load_bars(os.path.join(GOLD, "data", "supplement", "merged-contract-bars-v1.csv"))
    map_rows = list(csv.DictReader(open(os.path.join(GOLD, "data", "main-contract-map.csv"))))
    fee_rows = list(csv.DictReader(open(os.path.join(GOLD, "data", "supplement", "au-exchange-fees-by-date.csv"))))
    new = P.load_new_bars()
    dom = json.load(open(os.path.join(P.EVID, "raw", "dominant-20261019-20261104.json")))
    dom_map = {r["date"]: r["symbol"] for r in (dom["raw"]["result"] if "raw" in dom else dom)}
    for d in P.NEW_DAYS:
        assert dom_map[d] == "AU2612.SHF"
        map_rows.append({"date": d, "dominant_symbol": "AU2612.SHF",
                         "pit_effective_symbol": "AU2612.SHF"})
        fee_rows.append({"date": d, "symbol": "AU2612", "open_fee": "20.0",
                         "close_yesterday_fee": "20.0", "close_today_fee": "0.0",
                         "basis": "posthoc-2026", "status": "REGIME_UNCHANGED"})
    merged = merged + new
    pit = {m["date"]: m["pit_effective_symbol"] for m in map_rows if m.get("pit_effective_symbol")}
    mapped_set = {(b["contract"], norm_dt(b["datetime"])) for b in merged
                  if pit.get(b["trading_date"]) == b["contract"]}
    seg_ext = P.seg_of_factory(P.SPLITS_EXT)
    orig = (runner.segment_of, runner_mixed.segment_of, runner.SPLITS)
    runner.segment_of, runner_mixed.segment_of, runner.SPLITS = seg_ext, seg_ext, P.SPLITS_EXT
    try:
        fee_table = FeeTable(fee_rows)
        active_window, roll_plan = build_mapping(map_rows)
        timeline = sorted(merged, key=lambda b: (parse_dt(b["datetime"]), b["contract"]))
        ledgers = {}
        for name, es, xs in P.GROUPS_AC:
            lg = MixedLedger(name, fee_table, es, xs, slip_ticks=1, fee_mult=1.0)
            lg.run(timeline, active_window, roll_plan, mapped_set=mapped_set)
            ledgers[name] = lg
    finally:
        runner.segment_of, runner_mixed.segment_of, runner.SPLITS = orig
    return ledgers


def main():
    ledgers = build_ledgers()
    days = P.NEW_DAYS
    out = {"window": "20261026..20261103 POST-HOC", "days": {}, "window_dd": {}}
    prev_close = {}
    for name, lg in ledgers.items():
        rows = [r for r in lg.equity_rows if r["trading_date"] > P.CUTOFF_TD]
        pre = next(r for r in reversed(lg.equity_rows) if r["trading_date"] <= P.CUTOFF_TD)
        prev_close[name] = pre["equity"]
    for d in days:
        rec = {"A_net": None, "C_net": None, "turnover": {}, "exposure": {}}
        for name, lg in ledgers.items():
            rows = [r for r in lg.equity_rows if r["trading_date"] == d]
            assert len(rows) == 111, (d, name, len(rows))
            day_last = rows[-1]["equity"]
            rec[f"{name[0]}_net"] = round(day_last - prev_close[name], 2)
            prev_close[name] = day_last
            fills = [f for f in lg.fills if f["trading_date"] == d]
            rec["turnover"][name] = {"fills": len(fills),
                                     "lots": len(fills)}
            expo = sum(1 for r in rows if r["position"] != 0)
            rec["exposure"][name] = {"bars_in_pos": expo, "bars_total": len(rows),
                                     "exposure_pct": round(expo / len(rows), 4)}
        rec["paired_diff_C_minus_A"] = round(rec["C_net"] - rec["A_net"], 2)
        out["days"][d] = rec
    for name, lg in ledgers.items():
        rows = [r for r in lg.equity_rows if r["trading_date"] > P.CUTOFF_TD]
        peak, dd_max, dd_day = None, 0.0, None
        for r in rows:
            eq = r["equity"]
            peak = eq if peak is None or eq > peak else peak
            dd = peak - eq
            if dd > dd_max:
                dd_max, dd_day = dd, r["trading_date"]
        out["window_dd"][name] = {"max_dd_cny": round(dd_max, 2), "on_day": dd_day}
    # 共同入退场诊断(窗内): 每日入场信号数 A vs C; C 对 A 的 ±5bar 内同向匹配数
    t_of = {}
    seq = []
    for d in days:
        seq += [b for b in P.load_new_bars() if b["trading_date"] == d]
    seq.sort(key=lambda b: parse_dt(b["datetime"]))
    t_of = {norm_dt(b["datetime"]): i for i, b in enumerate(seq)}
    diag = {}
    for name, lg in ledgers.items():
        entries = [s for s in lg.signals if s["action"] in ("ENTER_LONG", "ENTER_SHORT")
                   and s["trading_date"] in days]
        exits = [f for f in lg.fills if f["side"] == "CLOSE" and f["trading_date"] in days]
        by_day_e = defaultdict(int)
        for s in entries:
            by_day_e[s["trading_date"]] += 1
        by_day_x = defaultdict(int)
        for f in exits:
            by_day_x[f["trading_date"]] += 1
        diag[name] = {"entries_total": len(entries),
                      "entries_by_day": dict(by_day_e),
                      "exits_total": len(exits),
                      "exits_by_day": dict(by_day_x)}
    a_e = [s for s in ledgers["A_raw_raw"].signals
           if s["action"] in ("ENTER_LONG", "ENTER_SHORT") and s["trading_date"] in days]
    c_e = [s for s in ledgers["C_raw_kal"].signals
           if s["action"] in ("ENTER_LONG", "ENTER_SHORT") and s["trading_date"] in days]
    used, matched = set(), 0
    for a in sorted(a_e, key=lambda s: t_of[norm_dt(s["datetime"])]):
        ta = t_of[norm_dt(a["datetime"])]
        for j, c in enumerate(c_e):
            if j in used or c["action"] != a["action"]:
                continue
            tc = t_of[norm_dt(c["datetime"])]
            if 0 <= tc - ta <= 5:
                used.add(j)
                matched += 1
                break
    diag["A_to_C_entry_match_within_5bars"] = {
        "A_entries": len(a_e), "C_entries": len(c_e), "matched": matched}
    out["entry_exit_diag"] = diag
    with open(os.path.join(HERE, "out", "daily-paired.json"), "w") as f:
        json.dump(out, f, ensure_ascii=False, indent=2)
    print(json.dumps(out, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
