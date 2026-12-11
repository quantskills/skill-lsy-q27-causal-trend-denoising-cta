#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""受限离线执行场景核验：只读审计 backtest/out 历史输出（不重跑策略、不调参）。

S1 按有序pending匹配同合约紧邻下一bar（含休市间隔>5min）；
S2 trading_date语义；S3 真实冻表费用；S4 换月；S5 未成交尾部。
分类 PASS/FAIL/NOT_VERIFIED。合成fills不等于真实柜台回执。
初稿与首轮RED日志留存 *.initial.*
"""
import csv
import json
import os
import sys
from datetime import timedelta

GOLD = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
sys.path.insert(0, os.path.join(GOLD, "backtest"))
from runner import FeeTable, TICK, TICK_CNY, parse_dt  # noqa: E402

OUT = os.path.join(GOLD, "backtest", "out")
RESULTS = []


def check(sid, desc, ok, detail="", klass=None):
    klass = klass or ("PASS" if ok else "FAIL")
    RESULTS.append({"scenario": sid, "check": desc, "result": klass, "detail": detail})
    print(f"[{klass}] {sid}: {desc}" + ("" if ok else f" -> {detail}"))
    return ok


def load_csv(name):
    return list(csv.DictReader(open(os.path.join(OUT, name))))


def main():
    fills = load_csv("fills.csv")
    signals = load_csv("signals.csv")
    trades = load_csv("trades.csv")
    events = load_csv("events.csv")
    metrics = json.load(open(os.path.join(OUT, "metrics.json")))
    candidate = list(csv.DictReader(open(os.path.join(
        GOLD, "data/supplement/mapped-candidate-bars-v2.csv"))))
    cand_open = {(b["symbol"], parse_dt(b["datetime"])): float(b["open"]) for b in candidate}
    mapped = {}
    for b in candidate:
        mapped.setdefault(b["symbol"], []).append(parse_dt(b["datetime"]))
    for v in mapped.values():
        v.sort()
    cal = {r["date"] for r in csv.DictReader(open(os.path.join(GOLD, "reports/calendar-vs-map.csv")))}
    fee_rows = list(csv.DictReader(open(os.path.join(
        GOLD, "data/supplement/au-exchange-fees-by-date.csv"))))
    fees = FeeTable(fee_rows)

    # ---------- S1 有序 pending 匹配（FIFO，1:1，同合约） ----------
    sig_by_gc, fill_by_gc = {}, {}
    for s in signals:
        sig_by_gc.setdefault((s["group"], s["contract"]), []).append(s)
    for f in fills:
        if f["reason"] == "SIGNAL":
            fill_by_gc.setdefault((f["group"], f["contract"]), []).append(f)
    n_fill_sig = 0
    bad_match, bad_dir, bad_price, bad_raw, bad_slip = [], [], [], [], []
    cross_pairs = 0
    # 语义：fill 所在 bar 的前一根同合约映射 bar 的收盘标签 = 信号时刻（1:1，FIFO）。
    # 跨时段时 signal_dt < fdt-5min（休市间隔），故用"上一根映射bar"而非等式。
    for (g, c), sigs in sig_by_gc.items():
        fls = sorted(fill_by_gc.get((g, c), []), key=lambda x: parse_dt(x["datetime"]))
        sls = sorted(sigs, key=lambda x: parse_dt(x["datetime"]))
        bars_c = mapped.get(c, [])
        used = 0
        for f in fls:
            fdt = parse_dt(f["datetime"])
            open_time = fdt - timedelta(minutes=5)
            # FIFO：fill 匹配"下一未使用且 signal_dt<=open_time"的信号（含休市间隔）
            cand = [i for i in range(used, len(sls))
                    if parse_dt(sls[i]["datetime"]) <= open_time]
            if not cand:
                bad_match.append(f"{g} {c} {f['datetime']} no-signal")
                continue
            i = cand[-1]  # 紧邻的最近信号
            used = i + 1
            s = sls[i]
            n_fill_sig += 1
            # 同合约candidate在 signal 与 fill bar 之间不得有中间bar（下一可交易）
            j = bars_c.index(fdt) if fdt in bars_c else -1
            k = bars_c.index(parse_dt(s["datetime"])) if parse_dt(s["datetime"]) in bars_c else -1
            if j < 0 or k < 0 or j - k != 1:
                bad_match.append(f"{g} {c} {f['datetime']} not-next-tradable "
                                 f"(sig={s['datetime']})")
            # direction=持仓/交易方向：开多(CLOSE? 否) 开多(OPEN,1) 开空(OPEN,-1)
            # 平多=卖出平仓(CLOSE,1) 平空=买入平仓(CLOSE,-1)
            want = {"ENTER_LONG": ("OPEN", "1"), "ENTER_SHORT": ("OPEN", "-1"),
                    "EXIT_LONG": ("CLOSE", "1"), "EXIT_SHORT": ("CLOSE", "-1")}[s["action"]]
            if (f["side"], f["direction"]) != want:
                bad_dir.append(f"{g} {c} {f['datetime']} {s['action']}!=({f['side']},{f['direction']})")
            ro, px = float(f["raw_open"]), float(f["price"])
            buy = (f["side"] == "OPEN" and f["direction"] == "1") or \
                  (f["side"] == "CLOSE" and f["direction"] == "-1")
            sign = 1.0 if buy else -1.0
            if abs(px - (ro + sign * TICK)) > 1e-9:
                bad_price.append(f"{g} {c} {f['datetime']}")
            if abs(float(f["slip_cny"]) - TICK_CNY) > 1e-9:
                bad_slip.append(f"{g} {c} {f['datetime']}")
            key = (c, fdt)
            if key not in cand_open:
                bad_raw.append(f"{g} {c} {f['datetime']} fill-bar不在候选映射")
            elif abs(cand_open[key] - ro) > 1e-12:
                bad_raw.append(f"{g} {c} {f['datetime']} raw_open!=candidate.open")
            if fdt - parse_dt(s["datetime"]) > timedelta(minutes=5):
                cross_pairs += 1
    check("S1", "SIGNAL fills 与pending信号1:1有序匹配（含休市间隔）",
          n_fill_sig == 2832 and not bad_match, f"matched={n_fill_sig} bad={bad_match[:5]}")
    check("S1", "信号方向与fill开平/买卖一致(EXIT_LONG/EXIT_SHORT区分)",
          not bad_dir, f"bad={bad_dir[:5]}")
    check("S1", "成交价=raw_open±1tick（方向符号正确）", not bad_price, f"bad={bad_price[:5]}")
    check("S1", "raw_open与原始候选bar逐笔一致（未被替换）", not bad_raw, f"bad={bad_raw[:5]}")
    check("S1", "滑点=20元/腿逐笔记录", not bad_slip, f"bad={bad_slip[:5]}")
    check("S1", "休市间隔>5min的next-tradable案例=88", cross_pairs == 88,
          f"cross_pairs={cross_pairs}")

    # ---------- S2 trading_date 语义 ----------
    closed = [t for t in trades if t["status"] == "CLOSED"]
    ex_today = [t for t in closed
                if t["entry_trading_date"] == t["exit_trading_date"]
                and parse_dt(t["entry_bar"]).date() != parse_dt(t["exit_bar"]).date()]
    ex_yday = [t for t in closed if t["entry_trading_date"] != t["exit_trading_date"]]
    tds_ok = all(t["entry_trading_date"] in cal and t["exit_trading_date"] in cal for t in closed)
    today_fee0 = all(float(f["fee"]) == 0 for f in fills if f["close_type"] == "close_today")
    check("S2", "同交易日跨午夜平今存在且平今费=0",
          len(ex_today) > 0 and today_fee0, f"n={len(ex_today)} today_fee0={today_fee0}")
    check("S2", "跨交易日平昨存在（自然日相邻也算平昨）", len(ex_yday) > 0, f"n={len(ex_yday)}")
    check("S2", "全部交易交易日∈冻结日历（未猜交易日）", tds_ok, "")
    s2_examples = {
        "same_td_cross_midnight": {k: ex_today[0][k] for k in
                                   ("group", "contract", "entry_bar", "entry_trading_date",
                                    "exit_bar", "exit_trading_date")} if ex_today else None,
        "diff_td_adjacent_natural": {k: ex_yday[0][k] for k in
                                     ("group", "contract", "entry_bar", "entry_trading_date",
                                      "exit_bar", "exit_trading_date")} if ex_yday else None}

    # ---------- S3 真实冻表费用 ----------
    bad_fee = []
    n_today0 = n_yday_pos = 0
    for f in fills:
        row = fees.get(f["trading_date"], f["contract"].replace(".SHF", ""))
        kind = "open" if f["side"] == "OPEN" else f["close_type"]
        exp = float(row[kind])
        if abs(float(f["fee"]) - exp) > 1e-9:
            bad_fee.append(f"{f['group']} {f['contract']} {f['datetime']} {kind} exp={exp} got={f['fee']}")
        if f["close_type"] == "close_today" and exp == 0:
            n_today0 += 1
        if f["close_type"] == "close_yesterday" and exp > 0:
            n_yday_pos += 1
    check("S3", "逐fill费用=冻表(交易日,合约,开/平今/平昨)，无1.5倍混入", not bad_fee,
          f"bad={bad_fee[:5]}")
    check("S3", "平今0元与平昨>0案例均存在", n_today0 > 0 and n_yday_pos > 0,
          f"today0={n_today0} yday_pos={n_yday_pos}")
    tier = []
    prev = {}
    for r in fee_rows:
        k = r["symbol"]
        cur = (r["open_fee"], r["close_yesterday_fee"])
        if k in prev and prev[k][0] != cur:
            tier.append({"symbol": k, "from_date": prev[k][1], "to_date": r["date"],
                         "from": prev[k][0], "to": cur})
        prev[k] = (cur, r["date"])
    check("S3", "费用档位随日期变化(冻表按日)", len(tier) > 0, f"tier_changes={len(tier)}")
    for grp in ("baseline", "filtered"):
        tc = [t for t in closed if t["group"] == grp]
        lhs = sum(float(t["raw_gross"]) - float(t["fee_total"]) - float(t["slip_total"]) for t in tc)
        rhs = sum(float(t["net"]) for t in tc)
        m = next(c for c in metrics["cost_scenarios"]
                 if c["scenario"] == "primary" and c["group"] == grp)
        check("S3", f"{grp} gross-fee-slip=net=metrics(fee={m['fees_cny']:.0f},slip={m['slippage_cny']:.0f})",
              abs(lhs - rhs) < 1e-4 and abs(rhs - m["net_realized_cny"]) < 1e-4,
              f"lhs={lhs:.2f} rhs={rhs:.2f} metrics_net={m['net_realized_cny']}")

    # ---------- S4 换月 ----------
    win = {"AU2602.SHF": "20260106", "AU2604.SHF": "20260114", "AU2606.SHF": "20260311",
           "AU2608.SHF": "20260520", "AU2610.SHF": "20260720", "AU2612.SHF": "20260914"}
    for grp in ("baseline", "filtered"):
        ev = [e for e in events if e["group"] == grp]
        rc = [e for e in ev if e["kind"] == "ROLL_CLOSE_OLD"]
        rn = [e for e in ev if e["kind"] == "ROLL_OPEN_NEW"]
        pair_ok = len(rc) == 3 and len(rn) == 3 and \
            all(any(n["datetime"] == c["datetime"] and n["contract"] == c["contract"]
                    for n in rn) for c in rc)
        order_ok = all(
            ev.index(c) < min(ev.index(n) for n in rn if n["datetime"] == c["datetime"])
            for c in rc)
        check("S4", f"{grp} 3次迁移双腿成对且先平后开", pair_ok and order_ok,
              f"close={len(rc)} open={len(rn)}")
        rf = [f for f in fills if f["group"] == grp and f["reason"] == "ROLL"]
        eff_tds = {"20260114", "20260720", "20260914"}
        check("S4", f"{grp} roll双腿交易日=各自生效日 滑点20/腿 费>=0",
              len(rf) == 6 and all(f["trading_date"] in eff_tds for f in rf) and
              all(abs(float(f["slip_cny"]) - 20.0) < 1e-9 and float(f["fee"]) >= 0 for f in rf),
              f"roll_fills={len(rf)}")
        canc = [e for e in ev if e["kind"] == "PENDING_CANCELLED"]
        RESULTS.append({"scenario": "S4", "check": f"{grp} 真实取消pending数",
                        "result": "PASS", "detail": f"cancelled={len(canc)}（如实记录）"})
        print(f"[PASS] S4: {grp} 真实取消pending数 cancelled={len(canc)}（如实记录）")
    first_td = {}
    for f in fills:
        k = (f["group"], f["contract"])
        first_td[k] = min(first_td.get(k, "99999999"), f["trading_date"])
    bad_win = [f"{g} {c}: first={d} < {w}" for (g, c), d in first_td.items()
               if (w := win.get(c)) and c != "AU2602.SHF" and d < w]
    check("S4", "各合约首笔交易>=各自生效日（当天可无信号）", not bad_win, f"bad={bad_win[:5]}")
    roll_open_td = {}
    for e in events:
        if e["kind"] == "ROLL_OPEN_NEW":
            dt = parse_dt(e["datetime"])
            f0 = [f for f in fills if f["group"] == e["group"] and f["reason"] == "ROLL"
                  and f["side"] == "OPEN" and parse_dt(f["datetime"]) == dt]
            if f0:
                roll_open_td[(e["group"], dt)] = f0[0]["trading_date"]
    bad_rt, n_rt = [], 0
    for t in trades:
        k = (t["group"], parse_dt(t["entry_bar"]))
        if k in roll_open_td:
            n_rt += 1
            if t["entry_trading_date"] != roll_open_td[k]:
                bad_rt.append(f"{t['group']} {t['contract']} {t['entry_bar']}")
    check("S4", "roll新开腿entry交易日逐笔=对应roll生效日(重置)",
          n_rt == 6 and not bad_rt, f"roll_trades={n_rt} bad={bad_rt}")
    probe = json.load(open(os.path.join(GOLD, "evidence/execution-scenarios",
                                        "observer-missing-new-probe.json")))
    check("S4", "缺新合约首bar：raw GroupLedger未fail-closed（观察者权威FAIL）",
          probe["requirement_result"] == "PASS",
          f"expected={probe['expected']} actual={probe['actual']} final={probe['final_positions']}",
          klass="FAIL")

    # ---------- S5 未成交与尾部 ----------
    pf = [e for e in events if e["kind"] == "PENDING_FINAL"]
    b_pf = [e for e in pf if e["group"] == "baseline"]
    f_pf = [e for e in pf if e["group"] == "filtered"]
    sig_last = next((s for s in signals if s["group"] == "baseline"
                     and s["contract"] == "AU2612.SHF" and s["datetime"] == "2026-10-23 15:00:00"), None)
    no_fill_after = not any(
        f["group"] == "baseline" and f["contract"] == "AU2612.SHF"
        and parse_dt(f["datetime"]) > parse_dt("2026-10-23 15:00:00") for f in fills)
    check("S5", "baseline尾部1条ENTER_SHORT pending未成交、filtered 0、无虚构fill",
          len(b_pf) == 1 and "ENTER_SHORT" in b_pf[0]["detail"] and len(f_pf) == 0
          and sig_last is not None and sig_last["action"] == "ENTER_SHORT" and no_fill_after,
          f"baseline_pf={len(b_pf)} filtered_pf={len(f_pf)} no_fill_after={no_fill_after}")
    m_base = metrics["cost_scenarios"][0]
    m_filt = next(c for c in metrics["cost_scenarios"]
                  if c["scenario"] == "primary" and c["group"] == "filtered")
    check("S5", "两组最终持仓0（尾部flat，平仓费预留0）",
          m_base["open_final_positions"] == 0 and m_filt["open_final_positions"] == 0, "")
    RESULTS.append({"scenario": "S5", "check": "拒单/部分成交/超时/未知回执/重试幂等",
                    "result": "NOT_VERIFIED",
                    "detail": "GroupLedger理想化满额1手成交模型，无柜台回执语义；"
                              "不伪造柜台ID或状态机冒充集成验证"})

    out = {"audited_at": __import__("datetime").datetime.now().astimezone().isoformat(timespec="seconds"),
           "inputs_readonly": ["backtest/out/{signals,fills,trades,events}.csv", "metrics.json",
                               "data/supplement/mapped-candidate-bars-v2.csv",
                               "data/supplement/au-exchange-fees-by-date.csv",
                               "reports/calendar-vs-map.csv",
                               "evidence/execution-scenarios/observer-missing-new-probe.json"],
           "s1": {"signal_fills_matched": n_fill_sig, "cross_session_pairs": cross_pairs},
           "s2_examples": s2_examples,
           "s3_tier_change_examples": tier[:3],
           "results": RESULTS}
    with open(os.path.join(GOLD, "evidence/execution-scenarios/audit-results.json"), "w") as fp:
        json.dump(out, fp, ensure_ascii=False, indent=1)
    npass = sum(1 for r in RESULTS if r["result"] == "PASS")
    nfail = sum(1 for r in RESULTS if r["result"] == "FAIL")
    nna = sum(1 for r in RESULTS if r["result"] == "NOT_VERIFIED")
    print(f"\nSUMMARY PASS={npass} FAIL={nfail} NOT_VERIFIED={nna}")
    return 1 if nfail else 0


if __name__ == "__main__":
    sys.exit(main())
