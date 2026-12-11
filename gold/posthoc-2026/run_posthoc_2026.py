#!/usr/bin/env python3
"""run_posthoc_2026.py — 2026-10-23 之后的短期增量回放（事后检查，非前瞻验证）。

定位（不可回退）: 窗口 20261026..20261103（7 个交易日）的选择发生在行情之后，
本回放为 **事后短期检查（post-hoc）**，不构成前向 OOS 验证，不用于任何调参；
standing conclusion「暂不替换基线」不变。

状态继承（精确性论证）:
  引擎单次跑完整时间线（冻结输入 0105..1023 + 新窗 1026..1103），
  期末未成交挂单（冻结 out/events.csv 中 A/C 各一笔 PENDING_SHORT,
  信号 2026-10-23 15:00）、Kalman 滤波状态、通道/SMA 序列、费用累计
  全部由引擎在同一进程内自然延续——非快照重建、无近似。
  等价性硬断言: 本驱动输出中 ≤20261023 的部分必须与
  mixed-entry-exit-v1/out/ 的 A/C 行逐字节一致。

输入机械留证:
  - 行情: evidence/posthoc-2026/raw/min5m-cache/*.json（平台缓存完整响应，
    truncated:false, 逐窗 params 回核 + SHA256, manifest-posthoc.csv）
  - 主力: evidence/posthoc-2026/raw/dominant-20261019-20261104.json
  - 费率: evidence/posthoc-2026/raw/shfe-fees/Settlement<date>.dat（官方日参数,
    au2612 全程 open=20; 窗口内无 AU 费率调整通知 → 沿用 20/20/0 制度并标注）
  - 日历: 沿用 evidence/holdout-2025-v1 的 SHFE 日历原始响应（含 2026）
  - 映射/费用口径: shift(1) 代理（非PIT）与冻结期一致; 分段加 POST 段仅作
    结果分桶, 不改任何冻结常量。
"""
import csv
import hashlib
import json
import os
import sys
from collections import defaultdict

HERE = os.path.dirname(os.path.abspath(__file__))
GOLD = os.path.normpath(os.path.join(HERE, ".."))
EVID = os.path.join(GOLD, "evidence", "posthoc-2026")
sys.path.insert(0, os.path.join(GOLD, "backtest"))
sys.path.insert(0, os.path.join(GOLD, "mixed-entry-exit-v1"))
sys.path.insert(0, os.path.join(GOLD, "dev"))

import runner  # noqa: E402
from runner import FeeTable, build_mapping, load_bars, norm_dt, parse_dt  # noqa: E402
import runner_mixed  # noqa: E402
from runner_mixed import MixedLedger  # noqa: E402

D = os.path.join(GOLD, "data")
NEW_DAYS = ["20261026", "20261027", "20261028", "20261029", "20261030",
            "20261102", "20261103"]
CUTOFF_TD = "20261023"
SPLITS_EXT = list(runner.SPLITS) + [("POST", "20261026", "20261103")]
GROUPS_AC = [("A_raw_raw", "raw", "raw"), ("C_raw_kal", "raw", "kalman")]


def sha(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def seg_of_factory(splits):
    def seg(td):
        for name, lo, hi in splits:
            if lo <= td <= hi:
                return name
        return None
    return seg


def load_new_bars():
    """机械读取留证原始响应; 精确行去重(非一致重复即失败), 逐窗硬校验。"""
    out = []
    cache = os.path.join(EVID, "raw", "min5m-cache")
    man = {r["start"] + r["end"]: r for r in
           csv.DictReader(open(os.path.join(EVID, "manifest-posthoc.csv")))}
    seen = {}
    for fn in sorted(os.listdir(cache)):
        e = json.load(open(os.path.join(cache, fn)))
        raw, res = e["raw"], e["raw"]["result"]
        par = raw["params"]
        key = par["start_date"] + par["end_date"]
        m = man[key]
        assert res["truncated"] is False, fn
        assert res["row_count"] == res["total_rows"] == len(res["rows"]), fn
        assert m["sha256"] == sha(os.path.join(cache, fn)), fn
        for r in res["rows"]:
            dt, td = r[0], r[1]
            k = (par["symbol"], dt)
            row = {"contract": par["symbol"], "datetime": dt, "trading_date": td,
                   "open": float(r[2]), "high": float(r[3]), "low": float(r[4]),
                   "close": float(r[5]), "origin": "clean"}
            if k in seen:
                assert seen[k] == row, f"non-identical duplicate {k}"
                continue
            seen[k] = row
            out.append(row)
    return out


def main():
    merged = load_bars(os.path.join(D, "supplement", "merged-contract-bars-v1.csv"))
    map_rows = list(csv.DictReader(open(os.path.join(D, "main-contract-map.csv"))))
    fee_rows = list(csv.DictReader(open(os.path.join(D, "supplement", "au-exchange-fees-by-date.csv"))))

    new = load_new_bars()
    tdn = sorted({b["trading_date"] for b in new})
    assert tdn == NEW_DAYS, tdn
    assert all(b["contract"] == "AU2612.SHF" for b in new)
    # 逐日 bar 数: 单日窗 111, 两日窗 222=2*111
    c = defaultdict(int)
    for b in new:
        c[b["trading_date"]] += 1
    assert all(v == 111 for v in c.values()), dict(c)

    # ---- 映射扩展: shift(1), 与 dominant 原始响应机械核验 ----
    dom = json.load(open(os.path.join(EVID, "raw", "dominant-20261019-20261104.json")))
    dom_rows = dom["raw"]["result"] if "raw" in dom else dom
    dom_map = {r["date"]: r["symbol"] for r in dom_rows}
    cal = json.load(open(os.path.join(EVID, "raw", "calendar-SH-20261019-20261113.json")))
    cal_rows = cal["raw"]["result"] if "raw" in cal else cal["result"]
    tdays = sorted(str(r["nature_date"]) for r in cal_rows if r.get("is_trade") == 1)
    i = tdays.index("20261023")
    ext_days = tdays[i + 1: tdays.index("20261103") + 1]
    assert ext_days == NEW_DAYS, ext_days
    for d in NEW_DAYS:
        assert dom_map[d] == "AU2612.SHF", (d, dom_map[d])
    prev = "20261023"
    for d in NEW_DAYS:
        assert dom_map[prev] == "AU2612.SHF"      # pit(d)=dom(d-1)
        map_rows.append({"date": d, "dominant_symbol": "AU2612.SHF",
                         "pit_effective_symbol": "AU2612.SHF"})
        prev = d

    # ---- 费用扩展: 官方 Settlement 日参数 open=20, 沿用冻结 20/20/0 制度 ----
    for d in NEW_DAYS:
        j = json.load(open(os.path.join(EVID, "raw", "shfe-fees",
                                        f"Settlement{d}.dat")))
        r = next(x for x in j["Settlement"] if x["INSTRUMENTID"] == "au2612")
        assert r["TRADEFEEUNIT"] == "20", (d, r)
        fee_rows.append({"date": d, "symbol": "AU2612",
                         "open_fee": "20.0", "close_yesterday_fee": "20.0",
                         "close_today_fee": "0.0", "basis": "posthoc-2026",
                         "status": "REGIME_UNCHANGED"})

    merged = merged + new
    pit = {m["date"]: m["pit_effective_symbol"] for m in map_rows
           if m.get("pit_effective_symbol")}
    mapped_set = {(b["contract"], norm_dt(b["datetime"])) for b in merged
                  if pit.get(b["trading_date"]) == b["contract"]}

    seg_ext = seg_of_factory(SPLITS_EXT)
    orig_r, orig_m, orig_s = runner.segment_of, runner_mixed.segment_of, runner.SPLITS
    runner.segment_of = seg_ext
    runner_mixed.segment_of = seg_ext
    runner.SPLITS = SPLITS_EXT
    try:
        fee_table = FeeTable(fee_rows)
        active_window, roll_plan = build_mapping(map_rows)
        assert active_window["AU2612.SHF"][1] == "20261103"
        assert not any(d > CUTOFF_TD for d in roll_plan), roll_plan
        timeline = sorted(merged, key=lambda b: (parse_dt(b["datetime"]), b["contract"]))
        ledgers = {}
        for name, es, xs in GROUPS_AC:
            lg = MixedLedger(name, fee_table, es, xs, slip_ticks=1, fee_mult=1.0)
            lg.run(timeline, active_window, roll_plan, mapped_set=mapped_set)
            ledgers[name] = lg
    finally:
        runner.segment_of, runner_mixed.segment_of, runner.SPLITS = orig_r, orig_m, orig_s

    # ---- 等价硬断言: ≤1023 前缀与冻结 out/ 逐笔按业务字段一致 ----
    # 严格口径: 冻结侧=按 trading_date<=CUTOFF 过滤的全部行(列表, 非按组压成字典);
    #           本侧=同一 ledger 输出按同一条件过滤; 逐字段比较(数值容差 1e-9)。
    # 任一不一致 → 前缀等价不成立, 不得输出窗口期结果。
    mixed_out = os.path.join(GOLD, "mixed-entry-exit-v1", "out")

    def rows_of(fname):
        with open(os.path.join(mixed_out, fname), newline="") as f:
            return list(csv.DictReader(f))

    def cmp_rows(label, mine, frozen, fields, num_fields=()):
        assert len(mine) == len(frozen),             f"{label}: count {len(mine)} != frozen {len(frozen)}"
        for i, (a, b) in enumerate(zip(mine, frozen)):
            for fd in fields:
                va, vb = a.get(fd, ""), b.get(fd, "")
                if fd in num_fields:
                    ok = (va == "" and vb == "") or \
                         (va != "" and vb != "" and abs(float(va) - float(vb)) < 1e-9)
                else:
                    ok = str(va) == str(vb)
                assert ok, f"{label} row#{i} field {fd}: mine={va!r} frozen={vb!r}"

    checks = {}
    for name, lg in ledgers.items():
        # trades: 冻结期全部平仓单退出日均 ≤1023 (冻结期末无持仓), 逐笔比
        ft = [r for r in rows_of("trades.csv")
              if r["group"] == name and r["status"] == "CLOSED"]
        mt = [{"contract": t.contract, "direction": t.direction,
               "size_lots": t.size_lots, "entry_bar": t.entry_bar,
               "entry_trading_date": t.entry_trading_date,
               "entry_raw_open": t.entry_raw_open,
               "entry_exec_price": t.entry_exec_price, "exit_bar": t.exit_bar,
               "exit_trading_date": t.exit_trading_date,
               "exit_raw_open": t.exit_raw_open, "exit_reason": t.exit_reason,
               "raw_gross": t.raw_gross, "slipped_exec_pnl": t.slipped_exec_pnl,
               "fee_total": t.fee_total, "slip_total": t.slip_total, "net": t.net}
              for t in lg.trades_closed
              if t.exit_trading_date and t.exit_trading_date <= CUTOFF_TD]
        # 注: 窗口内新开仓的平仓单 exit>CUTOFF 属正常(如 1023 尾盘 pending 成交后
        # 的持仓), 前缀比较只取 exit<=CUTOFF 的冻结期平仓单。
        cmp_rows(f"{name}.trades", mt, ft,
                 ["contract", "direction", "size_lots", "entry_bar",
                  "entry_trading_date", "entry_raw_open", "entry_exec_price",
                  "exit_bar", "exit_trading_date", "exit_raw_open", "exit_reason",
                  "raw_gross", "slipped_exec_pnl", "fee_total", "slip_total",
                  "net"],
                 num_fields=("direction", "size_lots", "entry_raw_open",
                             "entry_exec_price", "exit_raw_open", "raw_gross",
                             "slipped_exec_pnl", "fee_total", "slip_total", "net"))
        # fills: 双侧均按 trading_date<=CUTOFF 过滤后逐笔比
        ff = [r for r in rows_of("fills.csv")
              if r["group"] == name and r["trading_date"] <= CUTOFF_TD]
        mf = [f for f in lg.fills if f["trading_date"] <= CUTOFF_TD]
        cmp_rows(f"{name}.fills", mf, ff,
                 ["contract", "datetime", "trading_date", "side", "direction",
                  "price", "raw_open", "fee", "slip_cny", "reason", "close_type",
                  "raw_gross", "net"],
                 num_fields=("direction", "price", "raw_open", "fee", "slip_cny",
                             "raw_gross", "net"))
        # signals: 同上
        fs = [r for r in rows_of("signals.csv")
              if r["group"] == name and r["trading_date"] <= CUTOFF_TD]
        ms = [s for s in lg.signals if s["trading_date"] <= CUTOFF_TD]
        cmp_rows(f"{name}.signals", ms, fs,
                 ["contract", "datetime", "trading_date", "action", "x",
                  "segment"], num_fields=("x",))
        # equity: 同上, 全字段
        fe = [r for r in rows_of("equity.csv")
              if r["group"] == name and r["trading_date"] <= CUTOFF_TD]
        me = [r for r in lg.equity_rows if r["trading_date"] <= CUTOFF_TD]
        cmp_rows(f"{name}.equity", me, fe,
                 ["datetime", "trading_date", "contract", "position", "equity",
                  "segment"], num_fields=("position", "equity"))
        # ---- 1023 尾盘 pending 必须在首根新 bar 成交（不得被忽略/丢失）----
        pend_left = [p for p in lg.pending_final
                     if p.get("signal_bar") == "2026-10-23 15:00:00"]
        assert not pend_left, f"{name}: carried pending lost, still unfilled at end"
        first_post = next(f for f in lg.fills if f["trading_date"] > CUTOFF_TD)
        assert first_post["contract"] == "AU2612.SHF" \
            and first_post["reason"] == "SIGNAL" \
            and first_post["direction"] == -1 \
            and first_post["trading_date"] == "20261026", \
            f"{name}: pending did not fill as SHORT at first post bar: {first_post}"
        checks[name] = {"trades": len(ft), "fills": len(ff), "signals": len(fs),
                        "equity_rows": len(fe),
                        "pending_filled_at": first_post["datetime"]}
    print("PREFIX-EQUIVALENCE OK:", json.dumps(checks, ensure_ascii=False))

    # ---- 窗口期结果提取（POST 段）----
    out = {"label": "POST-HOC short-window check 20261026..20261103 "
                    "(not forward validation; no tuning)",
           "pending_carried_from_20261023": [
               {"group": g, "contract": "AU2612.SHF", "signal": "2026-10-23 15:00:00",
                "action": "ENTER_SHORT"} for g in ledgers],
           "groups": {}}
    for name, lg in ledgers.items():
        post_fills = [f for f in lg.fills if f["trading_date"] > CUTOFF_TD]
        post_eq = [r for r in lg.equity_rows if r["trading_date"] > CUTOFF_TD]
        first_eq = next(r for r in lg.equity_rows if r["trading_date"] > CUTOFF_TD)
        last_eq = lg.equity_rows[-1]
        pre_eq = next(r for r in reversed(lg.equity_rows)
                      if r["trading_date"] <= CUTOFF_TD)
        post_trades = [t for t in lg.trades_closed
                       if t.exit_trading_date and t.exit_trading_date > CUTOFF_TD]
        out["groups"][name] = {
            "first_post_bar": first_eq["datetime"],
            "pending_fill": post_fills[0] if post_fills else None,
            "post_window_fills": len(post_fills),
            "post_window_trades_closed": len(post_trades),
            "equity_at_1023_close": pre_eq["equity"],
            "equity_at_1103_close": last_eq["equity"],
            "post_window_net_pnl": round(last_eq["equity"] - pre_eq["equity"], 2),
            "position_at_1103_close": last_eq["position"],
            "pending_final_at_1103": [
                {"contract": p["contract"], "action": p["action"],
                 "signal_bar": p["signal_bar"]} for p in lg.pending_final],
            "post_fills_detail": post_fills,
        }
    os.makedirs(os.path.join(HERE, "out"), exist_ok=True)
    with open(os.path.join(HERE, "out", "posthoc-summary.json"), "w") as f:
        json.dump(out, f, ensure_ascii=False, indent=2, default=str)
    print(json.dumps(out, ensure_ascii=False, indent=2, default=str))


if __name__ == "__main__":
    main()
