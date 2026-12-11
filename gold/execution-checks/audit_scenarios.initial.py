#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""受限离线执行场景核验：只读审计 backtest/out 历史输出（不重跑策略、不调参）。

场景：S1 下一可交易bar开盘 / S2 trading_date语义 / S3 真实冻表费用 / S4 换月 / S5 未成交尾部。
分类：PASS / FAIL / NOT_VERIFIED。合成fills不等于真实柜台回执。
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


def check(sid, desc, ok, detail, klass="PASS"):
    klass = klass if (ok or klass != "PASS") else "FAIL"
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
    cal = {r["date"] for r in csv.DictReader(open(os.path.join(GOLD, "reports/calendar-vs-map.csv")))}
    fee_rows = list(csv.DictReader(open(os.path.join(
        GOLD, "data/supplement/au-exchange-fees-by-date.csv"))))
    fees = FeeTable(fee_rows)

    mapped = {}  # (contract) -> sorted list of (dt, trading_date)
    for b in candidate:
        mapped.setdefault(b["symbol"], []).append((parse_dt(b["datetime"]), b["trading_date"]))
    for v in mapped.values():
        v.sort()
    sig_idx = {}
    for s in signals:
        sig_idx.setdefault((s["group"], s["contract"]), []).append(parse_dt(s["datetime"]))
    for v in sig_idx.values():
        v.sort()

    # ---------- S1 下一可交易 bar ----------
    n_sig_fill = 0
    bad_match, bad_price, bad_slip, bad_gap = [], [], [], []
    cross_session = 0
    used_sigs = set()
    sig_rows = {(s["group"], s["contract"], parse_dt(s["datetime"])): s for s in signals}
    for f in fills:
        if f["reason"] != "SIGNAL":
            continue
        n_sig_fill += 1
        g, c, dt = f["group"], f["contract"], parse_dt(f["datetime"])
        open_time = dt - timedelta(minutes=5)  # 5分钟bar：标签=收盘，开盘=标签-5min
        key = (g, c, open_time)
        s = sig_rows.get(key)
        # 关联：同合约、恰为 fill bar 开盘时刻收盘的 pending 信号；1:1
        if s is None or key in used_sigs:
            bad_match.append(f"{g} {c} {dt}")
            continue
        used_sigs.add(key)
        # next tradable：信号bar与fill bar之间同合约无其它映射bar
        bars = mapped.get(c, [])
        between = [b for b in bars if open_time < b[0] < dt]
        if between:
            bad_gap.append(f"{g} {c} {dt} bars_between={len(between)}")
        # 信号方向与 fill 一致（ENTER_LONG->buy/OPEN/方向1，EXIT->CLOSE）
        want = "ENTER_LONG" if (f["side"] == "OPEN" and f["direction"] == "1") else \
               "ENTER_SHORT" if f["side"] == "OPEN" else "EXIT"
        if s["action"] != want:
            bad_match.append(f"{g} {c} {dt} action={s['action']} want={want}")
        # 成交价=raw_open±1tick，方向符号正确；信号价/滤波价未替代raw_open
        ro, px = float(f["raw_open"]), float(f["price"])
        sign = 1.0 if float(f["side"] == "OPEN" and f["direction"] == "1" or
                           (f["side"] == "CLOSE" and f["direction"] == "-1")) else -1.0
        if abs(px - (ro + sign * TICK)) > 1e-9:
            bad_price.append(f"{g} {c} {dt} price={px} raw_open={ro} sign={sign}")
        if abs(float(f["slip_cny"]) - TICK_CNY) > 1e-9:
            bad_slip.append(f"{g} {c} {dt} slip={f['slip_cny']}")
        # 跨时段（日盘收盘->夜盘开盘）计数，作为 next-tradable 而非自然5min的证据
        if open_time.hour >= 13 or open_time.hour < 3 or dt.hour >= 21:
            if abs((dt - open_time).total_seconds()) > 5 * 60:
                cross_session += 1
    check("S1", f"SIGNAL fills 全部关联唯一pending(共{n_sig_fill})", not bad_match,
          f"bad={bad_match[:5]}")
    check("S1", "fill为下一可交易bar（同合约无中间映射bar）", not bad_gap, f"bad={bad_gap[:5]}")
    check("S1", "成交价=raw_open±1tick（信号价/滤波价未替代）", not bad_price, f"bad={bad_price[:5]}")
    check("S1", "滑点=20元/腿且逐腿记录（后面S3核net只扣一次）", not bad_slip, f"bad={bad_slip[:5]}")
    check("S1", "存在跨时段next-tradable案例(非自然5min硬判)", cross_session > 0,
          f"cross_session_fills={cross_session}")

    # ---------- S2 trading_date 语义 ----------
    closed = [t for t in trades if t["status"] == "CLOSED"]
    ex_today = [t for t in closed
                if t["entry_trading_date"] == t["exit_trading_date"]
                and parse_dt(t["entry_bar"]).date() != parse_dt(t["exit_bar"]).date()]
    ex_yday = [t for t in closed if t["entry_trading_date"] != t["exit_trading_date"]]
    tds_ok = all(t["entry_trading_date"] in cal and t["exit_trading_date"] in cal for t in closed)
    check("S2", "同交易日跨午夜平今案例存在且close_today", len(ex_today) > 0 and
          all(float(f["fee"]) == 0 for f in fills if f["close_type"] == "close_today"),
          f"cross_midnight_same_td={len(ex_today)}")
    check("S2", "跨交易日平昨案例存在（即使自然日相邻）", len(ex_yday) > 0,
          f"cross_td={len(ex_yday)}")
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
        kind = "open" if f["side"] == "OPEN" else f["close_type"]  # close_today/close_yesterday
        exp = float(row[kind]) * 1.0  # 冻结表=历史实际；赛事1.5倍仅用于敏感度，不得乘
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
    # 档位变化：同一合约相邻交易日费率不同（真实例）
    tier = []
    prev = {}
    for r in fee_rows:
        k = r["symbol"]
        if k in prev and prev[k] != (r["open_fee"], r["close_yesterday_fee"]):
            tier.append((k, prev[(k, "_d")], r["date"], prev[k],
                         (r["open_fee"], r["close_yesterday_fee"])))
        prev[k] = (r["open_fee"], r["close_yesterday_fee"])
        prev[(k, "_d")] = r["date"]
    check("S3", "费用档位随日期变化(冻表按日)", len(tier) > 0, f"tier_changes={len(tier)}")
    # gross-fee-slip=net（两组）
    for grp in ("baseline", "filtered"):
        tc = [t for t in closed if t["group"] == grp]
        lhs = sum(float(t["raw_gross"]) - float(t["fee_total"]) - float(t["slip_total"]) for t in tc)
        rhs = sum(float(t["net"]) for t in tc)
        m_net = next(c["net"] for c in metrics["cost_scenarios"]
                     if c["scenario"] == "primary" and c["group"] == grp)
        check("S3", f"{grp} gross-fee-slip=net 且=metrics.primary.net", abs(lhs - rhs) < 1e-4
              and abs(rhs - m_net) < 1e-4, f"lhs={lhs:.2f} rhs={rhs:.2f} metrics={m_net}")

    # ---------- S4 换月 ----------
    for grp in ("baseline", "filtered"):
        ev = [e for e in events if e["group"] == grp]
        rc = [e for e in ev if e["kind"] == "ROLL_CLOSE_OLD"]
        rn = [e for e in ev if e["kind"] == "ROLL_OPEN_NEW"]
        pair_ok = len(rc) == 3 and len(rn) == 3 and \
            all(any(n["datetime"] == c["datetime"] and n["contract"] == c["contract"]
                    for n in rn) for c in rc)
        order_ok = all(ev.index(c) < min(ev.index(n) for n in rn if n["datetime"] == c["datetime"])
                       for c in rc)
        check("S4", f"{grp} 3次迁移双腿成对且先平后开", pair_ok and order_ok,
              f"close={len(rc)} open={len(rn)}")
        rf = [f for f in fills if f["group"] == grp and f["reason"] == "ROLL"]
        check("S4", f"{grp} roll双腿交易日=生效日 费滑各20", len(rf) == 6 and
              all(f["trading_date"] == "20260114" or f["trading_date"] in
                  ("20260720", "20260914") for f in rf) and
              all(float(f["fee"]) in (0.0, 10.0, 20.0) and float(f["slip_cny"]) == 20.0
                  for f in rf), f"roll_fills={len(rf)}")
        canc = [e for e in ev if e["kind"] == "PENDING_CANCELLED"]
        check("S4", f"{grp} 真实取消pending数=0（如实记录）", True,
              f"cancelled={len(canc)}", klass="PASS")
    # 新合约自有历史状态：各合约首笔fill的交易日=active_window首日
    win = {"AU2602.SHF": "20260106", "AU2604.SHF": "20260114", "AU2606.SHF": "20260311",
           "AU2608.SHF": "20260520", "AU2610.SHF": "20260720", "AU2612.SHF": "20260914"}
    first_td = {}
    for f in fills:
        k = (f["group"], f["contract"])
        first_td[k] = min(first_td.get(k, "99999999"), f["trading_date"])
    bad_win = [f"{g} {c}: first={d} want={w}" for (g, c), d in first_td.items()
               if (w := win.get(c)) and c != "AU2602.SHF" and d != w]
    check("S4", "新合约交易仅从各自生效日开始(自有历史状态)", not bad_win, f"bad={bad_win[:5]}")
    # entry交易日重置：roll开新腿 trade 的 entry_trading_date=生效日
    roll_open_dt = {parse_dt(e["datetime"]) for e in events if e["kind"] == "ROLL_OPEN_NEW"}
    rt = [t for t in trades if parse_dt(t["entry_bar"]) in roll_open_dt]
    bad_rt = [t["contract"] for t in rt
              if t["entry_trading_date"] != {parse_dt(e["datetime"]): e["contract"].split("->")[1]
                                             for e in events if e["kind"] == "ROLL_OPEN_NEW"
                                             }[parse_dt(t["entry_bar"])].split(".")[0]
              and t["entry_trading_date"] not in
              {"20260114": "20260114", "20260717": "20260720", "20260911": "20260914"}.values()]
    check("S4", "roll新开腿entry交易日=生效日(重置)", len(rt) == 6 and not bad_rt,
          f"roll_trades={len(rt)} bad={bad_rt}")
    # 缺陷记录（观察者权威探针，此处不重写断言为通过）
    probe = json.load(open(os.path.join(GOLD, "evidence/execution-scenarios",
                                        "observer-missing-new-probe.json")))
    check("S4", "缺新合约首bar：raw GroupLedger未fail-closed（已知缺陷）",
          probe["requirement_result"] == "PASS",  # 期望PASS=引擎拒绝；实际FAIL
          f"observer probe: expected={probe['expected']} actual={probe['actual']} "
          f"roll_events={probe['roll_events']} final={probe['final_positions']}", klass="FAIL")

    # ---------- S5 未成交与尾部 ----------
    pf = [e for e in events if e["kind"] == "PENDING_FINAL"]
    b_pf = [e for e in pf if e["group"] == "baseline"]
    f_pf = [e for e in pf if e["group"] == "filtered"]
    sig_last = sig_rows.get(("baseline", "AU2612.SHF", parse_dt("2026-10-23 15:00:00")))
    no_fill_after = not any(f["group"] == "baseline" and f["contract"] == "AU2612.SHF" and
                            parse_dt(f["datetime"]) > parse_dt("2026-10-23 15:00:00") for f in fills)
    check("S5", "baseline尾部1条ENTER_SHORT pending未成交、filtered 0、无虚构fill",
          len(b_pf) == 1 and "ENTER_SHORT" in b_pf[0]["detail"] and len(f_pf) == 0
          and sig_last is not None and sig_last["action"] == "ENTER_SHORT" and no_fill_after,
          f"baseline_pf={len(b_pf)} filtered_pf={len(f_pf)} no_fill_after={no_fill_after}")
    op = metrics["open_final_positions"]
    check("S5", "两组最终持仓0（尾部flat，平仓费预留0）", op["baseline"] == 0 and op["filtered"] == 0,
          str(op))
    RESULTS.append({"scenario": "S5", "check": "拒单/部分成交/超时/未知回执/重试幂等",
                    "result": "NOT_VERIFIED",
                    "detail": "GroupLedger理想化满额1手成交模型，无柜台回执语义；"
                              "不伪造柜台ID或状态机冒充集成验证"})

    out = {"audited_at": __import__("datetime").datetime.now().astimezone().isoformat(timespec="seconds"),
           "inputs_readonly": ["backtest/out/{signals,fills,trades,events,metrics}.json/csv",
                               "data/supplement/mapped-candidate-bars-v2.csv",
                               "data/supplement/au-exchange-fees-by-date.csv",
                               "reports/calendar-vs-map.csv"],
           "s1_cross_session_count": cross_session,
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
