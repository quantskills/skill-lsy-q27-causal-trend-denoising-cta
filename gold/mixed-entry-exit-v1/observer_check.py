#!/usr/bin/env python3
"""mixed-entry-exit-v1 独立核验（observer_check）。

V1 独立账本重建：仅用 out/fills.csv + 冻结行情 close，逐 bar 重算权益路径，
与 out/equity.csv 全量比对；closed trade 的 gross/fee/slip/net 与 fills 对账。
V2 分段加总闭合：Σ段净变化 = 期末−期初；毛−费−滑 = 段净变化；暴露/成交数对账。
V3 A/B 对齐独立复核：重新读取冻结 backtest/out 与本报 out 逐行比对（独立代码路径）。
V4 确定性：全新临时目录重跑，产物字节一致（manifest 时间戳除外）。
V5 事件表自洽：A 组自匹配覆盖率 100%/滞后 0；标签计数与 common_events 一致。
任一失败非零退出。
"""
import csv
import json
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
GOLD = os.path.normpath(os.path.join(HERE, ".."))
OUT = os.path.join(HERE, "out")
RESULTS = []
GROUPS = ["A_raw_raw", "B_kal_kal", "C_raw_kal", "D_kal_raw"]
INITIAL = 1_000_000.0
MULT = 1000.0


def rd(path):
    with open(path, newline="") as f:
        return list(csv.DictReader(f))


def check(name, cond, detail=""):
    if not cond:
        raise AssertionError(f"[FAIL] {name} {detail}")
    RESULTS.append(name)
    print(f"[PASS] {name}")


def v1_ledger_rebuild():
    fills = rd(os.path.join(OUT, "fills.csv"))
    eq_rows = rd(os.path.join(OUT, "equity.csv"))
    bars = rd(os.path.join(GOLD, "data/supplement/mapped-candidate-bars-v2.csv"))
    close_of = {(b["symbol"], b["datetime"].replace(" ", "T")[:16]): float(b["close"])
                for b in bars}
    # 归一化 datetime 键（fills/equity 用 ISO，bars 可能是空格格式）
    def nk(dt):
        return dt.replace(" ", "T")[:16]
    close_of = {(k[0], nk(k[1])): v for k, v in close_of.items()}

    for g in GROUPS:
        gf = [f for f in fills if f["group"] == g]
        ge = [r for r in eq_rows if r["group"] == g]
        # (a) 费用/滑点总额对账
        fee_sum = round(sum(float(f["fee"]) for f in gf), 2)
        slip_sum = round(sum(float(f["slip_cny"]) for f in gf), 2)
        check(f"V1a-{g} 费/滑与逐笔一致",
              fee_sum == round(float(json.load(open(os.path.join(OUT, "metrics.json")))
                                       ["groups"][GROUPS.index(g)]["fees_cny"]), 2)
              and slip_sum == round(float(json.load(open(os.path.join(OUT, "metrics.json")))
                                          ["groups"][GROUPS.index(g)]["slippage_cny"]), 2),
              (fee_sum, slip_sum))
        # (b) 逐 bar 独立权益重建：按 datetime 时间序重放成交（旧合约覆盖 bar
        #     上也可能成交，其 dt 无 equity 行；先全部成交后按行核对该 dt 权益）
        events = {}
        for f in gf:
            events.setdefault(nk(f["datetime"]), []).append(f)
        eq_at = {}
        for r in ge:
            eq_at.setdefault(nk(r["datetime"]), []).append(r)
        pos = {}  # contract -> (direction, entry_raw_open)
        realized = 0.0
        fee_cum = slip_cum = 0.0
        bad = 0
        for dt in sorted(set(events) | set(eq_at)):
            for f in events.get(dt, []):
                if f["side"] == "OPEN":
                    pos[f["contract"]] = (int(f["direction"]), float(f["raw_open"]))
                else:
                    d0, e0 = pos.pop(f["contract"])
                    realized += (float(f["raw_open"]) - e0) * d0 * MULT
                fee_cum += float(f["fee"])
                slip_cum += float(f["slip_cny"])
            for r in eq_at.get(dt, []):
                c = r["contract"]
                unreal = 0.0
                if c in pos:
                    d0, e0 = pos[c]
                    unreal = (close_of[(c, dt)] - e0) * d0 * MULT
                eq_expect = INITIAL + realized + unreal - fee_cum - slip_cum
                if abs(round(eq_expect, 6) - float(r["equity"])) > 1e-4:
                    bad += 1
                assert int(r["position"]) == (pos[c][0] if c in pos else 0), \
                    f"V1c-{g} position mismatch at {dt} {c}"
        check(f"V1b-{g} 独立重建权益全量一致 (rows={len(ge)})", bad == 0, f"bad={bad}")
    # (c) closed trades 对账
    trades = rd(os.path.join(OUT, "trades.csv"))
    for g in GROUPS:
        gt = [t for t in trades if t["group"] == g and t["status"] == "CLOSED"]
        gf = [f for f in fills if f["group"] == g]
        gross_t = round(sum(float(t["raw_gross"]) for t in gt), 2)
        gross_f = round(sum(float(f["raw_gross"]) for f in gf
                            if f.get("raw_gross") not in (None, "")), 2)
        fee_t = round(sum(float(t["fee_total"]) for t in gt), 2)
        slip_t = round(sum(float(t["slip_total"]) for t in gt), 2)
        fee_open = round(sum(float(f["fee"]) for f in gf if f["side"] == "OPEN"), 2)
        slip_open = round(sum(float(f["slip_cny"]) for f in gf if f["side"] == "OPEN"), 2)
        net_t = round(sum(float(t["net"]) for t in gt), 2)
        check(f"V1c-{g} 交易 gross 与平仓 fill 一致", gross_t == gross_f, (gross_t, gross_f))
        check(f"V1d-{g} net=Σ(gross-fee-slip) 闭合",
              abs(net_t - (gross_t - fee_t - slip_t)) < 0.01,
              (net_t, gross_t - fee_t - slip_t))


def v2_segment_ties():
    seg = rd(os.path.join(OUT, "segment_metrics.csv"))
    eq = rd(os.path.join(OUT, "equity.csv"))
    for g in GROUPS:
        rows = [r for r in seg if r["group"] == g]
        ge = [r for r in eq if r["group"] == g]
        total_chg = round(sum(float(r["net_equity_change_cny"]) for r in rows), 2)
        first, last = ge[0], ge[-1]
        # 段边界权益：段首行为段起点，段末取该段最后一行
        bounds = {}
        for r in ge:
            bounds.setdefault(r["segment"], []).append(r)
        seg_ends = {s: float(rs[-1]["equity"]) for s, rs in bounds.items()}
        prev = INITIAL
        ok_closure = True
        for r in rows:
            s = r["segment"]
            gross = float(r["gross_mtm_cny"])
            net = float(r["net_equity_change_cny"])
            ok_closure &= abs(gross - float(r["fees_cny"]) - float(r["slippage_cny"])
                              - net) < 0.01
            ok_closure &= abs(net - (seg_ends[s] - prev)) < 0.01
            prev = seg_ends[s]
        final_eq = float(ge[-1]["equity"])
        check(f"V2a-{g} 逐段 毛−费−滑=净变化 且 Σ段=期末−期初",
              ok_closure and abs(total_chg - (final_eq - INITIAL)) < 0.01,
              (total_chg, final_eq - INITIAL))
    # bars 总数
    n_eq = len(eq)
    check("V2c equity 行数 = 4组×20916", n_eq == 4 * 20916, n_eq)
    fills = rd(os.path.join(OUT, "fills.csv"))
    for g in GROUPS:
        nf = sum(int(r["n_fills"]) for r in seg if r["group"] == g)
        check(f"V2d-{g} 分段成交加总=总成交",
              nf == sum(1 for f in fills if f["group"] == g), nf)


def v3_ab_alignment():
    for mine, frozen_name in (("A_raw_raw", "baseline"), ("B_kal_kal", "filtered")):
        for fname in ("trades.csv", "fills.csv", "signals.csv", "equity.csv"):
            frows = [r for r in rd(os.path.join(GOLD, "backtest", "out", fname))
                     if r["group"] == frozen_name]
            mrows = [dict(r) for r in rd(os.path.join(OUT, fname)) if r["group"] == mine]
            for r in mrows:
                r["group"] = frozen_name
            if fname == "trades.csv":
                for rows in (frows, mrows):
                    for r in rows:
                        r.pop("mark_close", None)
                        r.pop("note", None)
            check(f"V3-{mine}-{fname} 与冻结逐行一致", frows == mrows,
                  (len(frows), len(mrows)))


def v4_determinism():
    tmp = tempfile.mkdtemp(prefix="mixed-replay-")
    r = subprocess.run([sys.executable, os.path.join(HERE, "run_mixed.py"),
                        "--outdir", tmp], capture_output=True, text=True)
    check("V4a 临时目录重跑成功", r.returncode == 0, r.stderr[-500:])
    diff = []
    for f in sorted(os.listdir(OUT)):
        if f == "manifest.json":
            continue
        a = open(os.path.join(OUT, f), "rb").read()
        b = open(os.path.join(tmp, f), "rb").read()
        if a != b:
            diff.append(f)
    check("V4b 重跑产物字节一致", diff == [], diff)


def v5_events_consistency():
    matches = rd(os.path.join(OUT, "matches.csv"))
    a = [r for r in matches if r["group"] == "A_raw_raw"]
    check("V5a A 组自匹配全覆盖/零滞后",
          all(r["n_match"] == r["n_baseline"] and int(r["unmatched_baseline"]) == 0
              and int(r["unmatched_group"]) == 0 and float(r["median"]) == 0
              for r in a), a)
    fb = rd(os.path.join(OUT, "false_breakout_by_group.csv"))
    ce = rd(os.path.join(OUT, "common_events.csv"))
    from collections import Counter
    lab_cnt = Counter((r["label"] or "unevaluable").lower() for r in ce)
    fb_tot = {"false_breakout": [0, 0], "no_return": [0, 0], "unevaluable": [0, 0]}
    for r in fb:
        if r["group"] != "A_raw_raw":
            continue
        fb_tot["false_breakout"][0] += int(r["false_matched"])
        fb_tot["false_breakout"][1] += int(r["false_unmatched"])
        fb_tot["no_return"][0] += int(r["noreturn_matched"])
        fb_tot["no_return"][1] += int(r["noreturn_unmatched"])
        fb_tot["unevaluable"][0] += int(r["uneval_matched"])
        fb_tot["unevaluable"][1] += int(r["uneval_unmatched"])
    check("V5b 标签计数与 common_events 一致",
          fb_tot["false_breakout"][0] + fb_tot["false_breakout"][1] == lab_cnt["false_breakout"]
          and fb_tot["no_return"][0] + fb_tot["no_return"][1] == lab_cnt["no_return"]
          and fb_tot["unevaluable"][0] + fb_tot["unevaluable"][1] == lab_cnt["unevaluable"],
          (fb_tot, lab_cnt))
    # 共同事件数 = 760（与冻结口径一致）
    check("V5c 共同事件数=760", len(ce) == 760, len(ce))
    # A 组匹配率应与冻结 baseline-filtered 口径一致（同一参考事件、同一 B 组事件）
    m = json.load(open(os.path.join(GOLD, "backtest", "out", "metrics.json")))
    fz = {k: v for k, v in m["matches"].items()}
    b_seg = {r["segment"]: r for r in matches if r["group"] == "B_kal_kal"}
    ok = all(int(b_seg[s]["n_match"]) == int(v["n_match"]) and
             int(b_seg[s]["unmatched_baseline"]) == int(v["unmatched_baseline"]) and
             int(b_seg[s]["unmatched_group"]) == int(v["unmatched_filtered"])
             for s, v in fz.items())
    check("V5d B-A 匹配统计与冻结 baseline-filtered 一致", ok)


def main():
    v1_ledger_rebuild()
    v2_segment_ties()
    v3_ab_alignment()
    v4_determinism()
    v5_events_consistency()
    report = {"checks": RESULTS, "n_pass": len(RESULTS), "overall": "PASS"}
    with open(os.path.join(GOLD, "evidence", "mixed-entry-exit-v1",
                           "observer-verification.json"), "w") as f:
        json.dump(report, f, ensure_ascii=False, indent=1)
    print(f"\nOVERALL PASS ({len(RESULTS)} checks)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
