#!/usr/bin/env python3
"""run_holdout_2025.py — 2025 历史留出期 A/C 组冻结回放（primary 费用口径）。

定位（不可回退）: 2025 = 历史留出期 / 反向时段验证；参数、规则、引擎、费用口径
全部冻结（20/60/10/120、q=0.1 Kalman、费×1 + 单边1tick滑点），禁止从 2025
调参或做任何选择性改动。standing conclusion「暂不替换基线」不因本回放自动改变。

机制（与冻结 2026 回放同构）:
  - 引擎: gold/mixed-entry-exit-v1/runner_mixed.py 的 MixedLedger（未修改），
    仅运行 A(raw/raw) 与 C(raw/kalman) 两组。
  - 输入: data-2025/merged-contract-bars-2025.csv（机械合并+精确行去重）、
    main-contract-map-2025.csv（shift(1) 代理映射, 非PIT）、
    au-exchange-fees-by-date-2025.csv（取证留档）。
  - 分段: monkeypatch runner.SPLITS/segment_of 与 runner_mixed.segment_of 为
    2025 季度 Q1..Q4（57/60/66/60 天）；不改任何冻结文件。
  - 自证: --selftest-2026 用同一驱动代码路径跑 2026 冻结输入+原始分段，
    A/C 输出须与 mixed-entry-exit-v1/out/ 逐行一致（适配器等价，硬断言）。

输出: out-2025/{trades,fills,signals,equity,events}.csv + summary.json + checks.json
"""
import csv
import hashlib
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
GOLD = os.path.normpath(os.path.join(HERE, ".."))
sys.path.insert(0, os.path.join(GOLD, "backtest"))
sys.path.insert(0, os.path.join(GOLD, "mixed-entry-exit-v1"))
sys.path.insert(0, os.path.join(GOLD, "dev"))

import runner  # noqa: E402
from runner import FeeTable, build_mapping, load_bars, parse_dt, norm_dt  # noqa: E402
import runner_mixed  # noqa: E402
from runner_mixed import MixedLedger  # noqa: E402

D2025 = os.path.join(HERE, "data-2025")
OUT25 = os.path.join(HERE, "out-2025")

SPLITS_2025 = [("Q1", "20250102", "20250331"), ("Q2", "20250401", "20250630"),
               ("Q3", "20250701", "20250930"), ("Q4", "20251009", "20251231")]
GROUPS_AC = [("A_raw_raw", "raw", "raw"), ("C_raw_kal", "raw", "kalman")]


def seg_of_factory(splits):
    def seg(trading_date):
        for name, lo, hi in splits:
            if lo <= trading_date <= hi:
                return name
        return None
    return seg


def sha(fp):
    h = hashlib.sha256()
    with open(fp, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def dump(outdir, name, rows, fields):
    with open(os.path.join(outdir, name), "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        for r in rows:
            w.writerow({k: r.get(k, "") for k in fields})


def run_groups(merged, map_rows, fee_rows, splits, groups):
    """共享时间线回放（与 run_mixed.main 同构，组表/分段参数化）。"""
    seg_fn = seg_of_factory(splits)
    orig_runner_seg, orig_mixed_seg = runner.segment_of, runner_mixed.segment_of
    orig_splits = runner.SPLITS
    runner.segment_of = seg_fn
    runner_mixed.segment_of = seg_fn
    runner.SPLITS = splits
    try:
        fee_table = FeeTable(fee_rows)
        active_window, roll_plan = build_mapping(map_rows)
        mapped_set = {(b["contract"], norm_dt(b["datetime"])) for b in merged
                      if b.get("mapped")}
        timeline = sorted(merged, key=lambda b: (parse_dt(b["datetime"]), b["contract"]))
        ledgers = {}
        for name, es, xs in groups:
            lg = MixedLedger(name, fee_table, es, xs, slip_ticks=1, fee_mult=1.0)
            lg.run(timeline, active_window, roll_plan, mapped_set=mapped_set)
            ledgers[name] = lg
        return ledgers, fee_table, active_window, roll_plan
    finally:
        runner.segment_of = orig_runner_seg
        runner_mixed.segment_of = orig_mixed_seg
        runner.SPLITS = orig_splits


def mark_mapped(merged, map_rows):
    """candidate 等价：按 pit 映射挑选 (contract, trading_date)。"""
    # 首日 pit 留空 = 不映射（冻结 2026 输入的逐字节证实约定: candidate 不含首日
    # 任何 bar；首日 bar 仍在时间线中更新引擎状态/预热，但不产生权益行与 t 索引）
    pit = {m["date"]: m["pit_effective_symbol"] for m in map_rows
           if m.get("pit_effective_symbol")}
    out = []
    for b in merged:
        b = dict(b)
        b["mapped"] = pit.get(b["trading_date"]) == b["contract"]
        out.append(b)
    return out


def outputs_for(ledgers, candidate, outdir, groups):
    os.makedirs(outdir, exist_ok=True)
    all_signals = [s for g in ledgers.values() for s in g.signals]
    all_fills = [f for g in ledgers.values() for f in g.fills]
    dump(outdir, "signals.csv", all_signals,
         ["group", "contract", "datetime", "trading_date", "action", "x", "segment"])
    dump(outdir, "fills.csv", all_fills,
         ["group", "contract", "datetime", "trading_date", "side", "direction", "price",
          "raw_open", "fee", "slip_cny", "reason", "close_type", "raw_gross", "net"])
    last_close = {}
    for b in candidate:
        if b["mapped"]:
            last_close[b["contract"]] = b["close"]
    trade_rows = []
    for name, _, _ in groups:
        lg = ledgers[name]
        for t in lg.trades_closed:
            trade_rows.append({"group": name, "contract": t.contract,
                               "direction": t.direction, "size_lots": t.size_lots,
                               "entry_bar": t.entry_bar,
                               "entry_trading_date": t.entry_trading_date,
                               "entry_raw_open": t.entry_raw_open,
                               "entry_exec_price": t.entry_exec_price,
                               "exit_bar": t.exit_bar,
                               "exit_trading_date": t.exit_trading_date,
                               "exit_raw_open": t.exit_raw_open,
                               "exit_reason": t.exit_reason, "raw_gross": t.raw_gross,
                               "slipped_exec_pnl": t.slipped_exec_pnl,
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
    dump(outdir, "trades.csv", trade_rows,
         ["group", "contract", "direction", "size_lots", "entry_bar",
          "entry_trading_date", "entry_raw_open", "entry_exec_price", "exit_bar",
          "exit_trading_date", "exit_raw_open", "exit_reason", "raw_gross",
          "slipped_exec_pnl", "fee_total", "slip_total", "net", "status",
          "mark_close", "note"])
    dump(outdir, "equity.csv", [r for g in ledgers.values() for r in g.equity_rows],
         ["group", "datetime", "trading_date", "contract", "position", "equity",
          "segment"])
    with open(os.path.join(outdir, "events.csv"), "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["group", "kind", "contract", "datetime", "detail"])
        for name, _, _ in groups:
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


def run_checks(ledgers, merged, map_rows, splits, outdir, label):
    """账本/覆盖/因果/费用检查，结果写 checks.json（全部硬断言）。"""
    checks = {}
    tds = sorted({b["trading_date"] for b in merged if b.get("mapped")})
    checks["mapped_days"] = len(tds)
    # 242 = 243 评价日 − 首日(0102 pit 留空不映射, 冻结约定)
    assert len(tds) == 242, f"{label}: mapped days {len(tds)} != 242"
    q = {}
    for name, lo, hi in splits:
        q[name] = sum(1 for d in tds if lo <= d <= hi)
    checks["quarters"] = q
    segset = {s[0] for s in splits}
    # 权益只允许落在分段内；账本市恒等式在末行复核：
    #   equity = INITIAL_CNY + realized_raw + unreal − fee_cum − slip_cum
    from runner import INITIAL_CNY
    last_close = {}
    for b in merged:
        if b.get("mapped"):
            last_close[b["contract"]] = b["close"]
    for gname, lg in ledgers.items():
        bad_eq = [r for r in lg.equity_rows if r["segment"] not in segset]
        assert not bad_eq, f"{label} {gname}: equity outside segments {bad_eq[:3]}"
        unreal = sum(o["unrealized_raw"] for o in lg.open_positions(last_close))
        last = lg.equity_rows[-1]
        expect = INITIAL_CNY + lg.realized_raw + unreal - lg.fee_cum - lg.slip_cum
        assert abs(last["equity"] - expect) < 1e-6, \
            f"{label} {gname}: ledger identity FAIL eq={last['equity']} expect={expect}"
    # 费用覆盖：所有成交 (date, contract) 在费率表（FeeTable.get 已 fail-closed）
    checks["groups"] = {g: {"signals": len(lg.signals), "fills": len(lg.fills),
                            "closed": len(lg.trades_closed),
                            "rolls": len(lg.roll_events),
                            "final_equity": round(lg.equity_rows[-1]["equity"], 2)}
                        for g, lg in ledgers.items()}
    return checks


def selftest_2026():
    """适配器等价：同一驱动路径 + 2026 冻结输入 + 原始分段 → 输出须与
    mixed-entry-exit-v1/out/ 的 A/C 行逐行一致（硬断言）。"""
    mixed_out = os.path.join(GOLD, "mixed-entry-exit-v1", "out")
    merged = load_bars(os.path.join(GOLD, "data/supplement/merged-contract-bars-v1.csv"))
    candidate = load_bars(os.path.join(GOLD, "data/supplement/mapped-candidate-bars-v2.csv"))
    map_rows = list(csv.DictReader(open(os.path.join(GOLD, "data/main-contract-map.csv"))))
    fee_rows = list(csv.DictReader(open(os.path.join(GOLD, "data/supplement/au-exchange-fees-by-date.csv"))))
    merged = mark_mapped(merged, map_rows)
    candidate = mark_mapped(candidate, map_rows)
    ledgers, _, _, _ = run_groups(merged, map_rows, fee_rows,
                                  runner.SPLITS, GROUPS_AC)
    outdir = os.path.join(HERE, "out-selftest-2026")
    outputs_for(ledgers, candidate, outdir, GROUPS_AC)
    for fname in ("trades.csv", "fills.csv", "signals.csv", "equity.csv"):
        frozen = [r for r in csv.DictReader(open(os.path.join(mixed_out, fname)))
                  if r["group"] in ("A_raw_raw", "C_raw_kal")]
        mine = [r for r in csv.DictReader(open(os.path.join(outdir, fname)))]
        if frozen != mine:
            n = next((i for i, (a, b) in enumerate(zip(frozen, mine)) if a != b),
                     min(len(frozen), len(mine)))
            raise AssertionError(
                f"SELFTEST FAIL {fname} row#{n} lens={len(frozen)}/{len(mine)}\n"
                f"frozen={frozen[n] if n < len(frozen) else None}\n"
                f"mine={mine[n] if n < len(mine) else None}")
    print("SELFTEST 2026 OK: driver A/C outputs byte-row-identical to "
          "mixed-entry-exit-v1/out/ (trades/fills/signals/equity)")


def main():
    if "--selftest-2026" in sys.argv:
        selftest_2026()
        return
    merged = load_bars(os.path.join(D2025, "merged-contract-bars-2025.csv"))
    map_rows = list(csv.DictReader(open(os.path.join(D2025, "main-contract-map-2025.csv"))))
    fee_rows = list(csv.DictReader(open(os.path.join(D2025, "au-exchange-fees-by-date-2025.csv"))))
    merged = mark_mapped(merged, map_rows)
    candidate = [b for b in merged if b["mapped"]]
    # 输入形状硬校验: 映射日 = 242 (首日 pit 留空不映射, 冻结 2026 同构约定)
    assert len({b["trading_date"] for b in candidate}) == 242
    eff = {(m["date"], m["pit_effective_symbol"].replace(".SHF", "")) for m in map_rows
           if m["pit_effective_symbol"]}
    fee_table_pre = FeeTable(fee_rows)
    lack = sorted(eff - set(fee_table_pre.m))
    assert not lack, f"fee coverage gap: {lack[:5]}"

    ledgers, fee_table, active_window, roll_plan = run_groups(
        merged, map_rows, fee_rows, SPLITS_2025, GROUPS_AC)
    outputs_for(ledgers, candidate, OUT25, GROUPS_AC)
    checks = run_checks(ledgers, merged, map_rows, SPLITS_2025, OUT25, "2025")

    summary = {
        "inputs": {
            "merged": sha(os.path.join(D2025, "merged-contract-bars-2025.csv")),
            "map": sha(os.path.join(D2025, "main-contract-map-2025.csv")),
            "fees": sha(os.path.join(D2025, "au-exchange-fees-by-date-2025.csv")),
        },
        "splits": SPLITS_2025,
        "groups": ["A_raw_raw", "C_raw_kal"],
        "rolls": sorted(roll_plan),
        "checks": checks,
        "outputs": {f: sha(os.path.join(OUT25, f)) for f in
                    ("trades.csv", "fills.csv", "signals.csv", "equity.csv",
                     "events.csv")},
    }
    with open(os.path.join(OUT25, "summary.json"), "w") as f:
        json.dump(summary, f, ensure_ascii=False, indent=2)
    with open(os.path.join(OUT25, "checks.json"), "w") as f:
        json.dump(checks, f, ensure_ascii=False, indent=2)
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
