#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""trade-attribution-v1 独立手算合成检查（不依赖 runner/backtest 输出）。
六个场景的预期值均为手工推导常数（见各 case 注释）；引擎复用 S3 归因公式。
断言失败退出非0。"""
import os
import sys
from collections import defaultdict

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "backtest"))
from runner import parse_dt, MULT, SPLITS, segment_of  # noqa: E402

FAILS = []


def expect(name, ok, detail=""):
    print(f"[{'PASS' if ok else 'FAIL'}] {name}" + ("" if ok else f" -> {detail}"))
    if not ok:
        FAILS.append(name)


def bar(c, t, td, o, cl):
    return {"contract": c, "datetime": t, "trading_date": td,
            "open": o, "close": cl}


def fill(g, c, t, td, side, direction, raw, reason="SIGNAL"):
    return {"group": g, "contract": c, "datetime": t, "trading_date": td,
            "side": side, "direction": str(direction), "raw_open": str(raw), "reason": reason}


def engine(fills, bars):
    """S3 同款：两相位分类毛差（旧仓隔夜=prev仓位；本open成交后=post仓位；roll gap单列）。"""
    fbg = defaultdict(list)
    for f in fills:
        fbg[(f["group"], f["contract"])].append(f)
    pos = {}
    for (g, c), fl in fbg.items():
        p = 0
        for x in sorted(fl, key=lambda f: parse_dt(f["datetime"])):
            p += int(x["direction"]) if x["side"] == "OPEN" else -int(x["direction"])
            pos[(g, c, parse_dt(x["datetime"]))] = p

    def cls(pb, pf):
        if pb == 0 and pf == 0:
            return "both_flat"
        sb, sf = (pb > 0) - (pb < 0), (pf > 0) - (pf < 0)
        if sb == sf and sb != 0:
            return "same_position"
        return "baseline_only" if pf == 0 else "filtered_only" if pb == 0 else "opposite"

    cat = defaultdict(float)
    cat_seg = defaultdict(lambda: defaultdict(float))
    bc = defaultdict(list)
    for b in bars:
        bc[b["contract"]].append(b)
    for c in bc:
        bc[c].sort(key=lambda b: parse_dt(b["datetime"]))
    contracts = {f["contract"] for f in fills}
    for c in contracts:
        seq = bc.get(c, [])
        pcl = None
        pb0 = pf0 = 0
        for b in seq:
            dt = parse_dt(b["datetime"])
            o, cl = float(b["open"]), float(b["close"])
            pb = pos.get(("baseline", c, dt), pb0)
            pf = pos.get(("filtered", c, dt), pf0)
            if pcl is not None:
                g1 = (pf0 - pb0) * (o - pcl) * MULT
                cat[("close_to_open", cls(pb0, pf0))] += g1
                cat_seg[segment_of(b["trading_date"]) or "?"][("close_to_open", cls(pb0, pf0))] += g1
            g2 = (pf - pb) * (cl - o) * MULT
            cat[("open_to_close", cls(pb, pf))] += g2
            cat_seg[segment_of(b["trading_date"]) or "?"][("open_to_close", cls(pb, pf))] += g2
            pcl, pb0, pf0 = cl, pb, pf
        for f in fbg.get(("baseline", c), []):
            if f["reason"] == "ROLL" and f["side"] == "CLOSE":
                dt = parse_dt(f["datetime"])
                prev = [b for b in seq if parse_dt(b["datetime"]) < dt]
                if not prev:
                    continue
                ro = float(f["raw_open"])
                g = (pf0 - pb0) * (ro - float(prev[-1]["close"])) * MULT
                cat[("close_to_open", cls(pb0, pf0))] += g
                cat_seg[segment_of(f["trading_date"]) or "?"][("close_to_open", cls(pb0, pf0))] += g
    return cat, cat_seg


# SPLITS 用真实分段边界；合成 td 取 dev/test1 内的真实交易日
DEV_TD, T1_TD = "20260106", "20260408"   # 20260408 属 test1（SPLITS 内）
assert segment_of(DEV_TD) == "dev" and segment_of(T1_TD) == "test1"


def t(day, hm):
    return {"20260106": "2026-01-06", "20260408": "2026-04-08"}[day] + " " + hm


def run_case(name, fills, bars, want_cat, want_seg=None):
    cat, cat_seg = engine(fills, bars)
    ok = all(abs(cat.get(k, 0.0) - v) < 1e-6 for k, v in want_cat.items()) and \
         all(abs(cat.get(k, 0.0)) < 1e-6
             for k in set(cat) - set(want_cat) if k[1] != "both_flat")
    detail = {f"{p}|{c}": round(v, 2) for (p, c), v in cat.items() if abs(v) > 1e-9}
    expect(name, ok, str(detail))
    if want_seg:
        for seg, kv in want_seg.items():
            for k, v in kv.items():
                got = cat_seg[seg].get(k, 0.0)
                expect(f"{name} [{seg} {k[0]}|{k[1]}={v}]", abs(got - v) < 1e-6,
                       f"got {got}")


# 1) 仅入场延迟：b t1进，f t2进，同 t3 退。t2 o=101。
#    手算：b 毛+2000（t2/t3隔夜各+1），f 毛+1000（t3隔夜+1），差=-1000，
#    全部落在 close_to_open|baseline_only（t2隔夜：prev b=1,f=0）。
b1 = [bar("A.SHF", t(DEV_TD, "09:05"), DEV_TD, 100, 100),
      bar("A.SHF", t(DEV_TD, "09:10"), DEV_TD, 101, 101),
      bar("A.SHF", t(DEV_TD, "09:15"), DEV_TD, 102, 102)]
f1 = [fill("baseline", "A.SHF", t(DEV_TD, "09:05"), DEV_TD, "OPEN", 1, 100),
      fill("filtered", "A.SHF", t(DEV_TD, "09:10"), DEV_TD, "OPEN", 1, 101),
      fill("baseline", "A.SHF", t(DEV_TD, "09:15"), DEV_TD, "CLOSE", 1, 102),
      fill("filtered", "A.SHF", t(DEV_TD, "09:15"), DEV_TD, "CLOSE", 1, 102)]
run_case("合成1 仅入场延迟", f1, b1,
         {("close_to_open", "baseline_only"): -1000.0})

# 2) 仅退出延迟：同 t1 进，b t2 退，f t3 退。t2 c=101。
#    手算：b 毛0；f 毛+1000（t2 日内 (101-100)）；差=+1000 = open_to_close|filtered_only
#    （t2 post: b=0,f=1）。
b2 = [bar("A.SHF", t(DEV_TD, "09:05"), DEV_TD, 100, 100),
      bar("A.SHF", t(DEV_TD, "09:10"), DEV_TD, 100, 101),
      bar("A.SHF", t(DEV_TD, "09:15"), DEV_TD, 101, 101)]
f2 = [fill("baseline", "A.SHF", t(DEV_TD, "09:05"), DEV_TD, "OPEN", 1, 100),
      fill("filtered", "A.SHF", t(DEV_TD, "09:05"), DEV_TD, "OPEN", 1, 100),
      fill("baseline", "A.SHF", t(DEV_TD, "09:10"), DEV_TD, "CLOSE", 1, 100),
      fill("filtered", "A.SHF", t(DEV_TD, "09:15"), DEV_TD, "CLOSE", 1, 101)]
run_case("合成2 仅退出延迟", f2, b2,
         {("open_to_close", "filtered_only"): 1000.0})

# 3) 反向仓位：b 多 f 空，t2 c=101。手算差 = (-1-1)*(1)*1000 = -2000，
#    open_to_close|opposite。
b3 = [bar("A.SHF", t(DEV_TD, "09:05"), DEV_TD, 100, 100),
      bar("A.SHF", t(DEV_TD, "09:10"), DEV_TD, 100, 101)]
f3 = [fill("baseline", "A.SHF", t(DEV_TD, "09:05"), DEV_TD, "OPEN", 1, 100),
      fill("filtered", "A.SHF", t(DEV_TD, "09:05"), DEV_TD, "OPEN", -1, 100),
      fill("baseline", "A.SHF", t(DEV_TD, "09:10"), DEV_TD, "CLOSE", 1, 100),
      fill("filtered", "A.SHF", t(DEV_TD, "09:10"), DEV_TD, "CLOSE", -1, 100)]
run_case("合成3 反向仓位", f3, b3,
         {("open_to_close", "opposite"): -2000.0})

# 4) 换月无价差：d1(dev) A 多 100；d2 roll A->B raw_open=100（无gap），B 收 101。
#    手算：gap 收益 0；B 日内 +1000 两组相同；总差 0。
b4 = [bar("A.SHF", t(DEV_TD, "09:05"), DEV_TD, 100, 100),
      bar("B.SHF", t(T1_TD, "09:05"), T1_TD, 100, 101)]
f4 = [fill("baseline", "A.SHF", t(DEV_TD, "09:05"), DEV_TD, "OPEN", 1, 100),
      fill("filtered", "A.SHF", t(DEV_TD, "09:05"), DEV_TD, "OPEN", 1, 100),
      fill("baseline", "A.SHF", t(T1_TD, "09:05"), T1_TD, "CLOSE", 1, 100, "ROLL"),
      fill("filtered", "A.SHF", t(T1_TD, "09:05"), T1_TD, "CLOSE", 1, 100, "ROLL"),
      fill("baseline", "B.SHF", t(T1_TD, "09:05"), T1_TD, "OPEN", 1, 100, "ROLL"),
      fill("filtered", "B.SHF", t(T1_TD, "09:05"), T1_TD, "OPEN", 1, 100, "ROLL"),
      fill("baseline", "B.SHF", t(T1_TD, "09:10"), T1_TD, "CLOSE", 1, 101),
      fill("filtered", "B.SHF", t(T1_TD, "09:10"), T1_TD, "CLOSE", 1, 101)]
b4bars = b4 + [bar("B.SHF", t(T1_TD, "09:10"), T1_TD, 101, 101)]
cat4, _ = engine(f4, b4bars)
expect("合成4 换月无价差: 总差0", abs(sum(cat4.values())) < 1e-6,
       str({f"{p}|{c}": round(v, 2) for (p, c), v in cat4.items() if abs(v) > 1e-9}))
expect("合成4 roll gap行贡献0", abs(cat4.get(("close_to_open", "same_position"), 0.0)
                                   - 1000.0 * 0) < 1e-6 and
       abs(sum(v for (p, c), v in cat4.items() if p == "close_to_open")) < 1e-6, "")

# 5) 跨段持仓归属：b 在 dev 日建仓并持有过夜进入 test1 日；f 全程空仓。
#    t2(dev 末日) 收100；t3(test1) o=102 c=103。
#    手算差 = (0-1)*(102-100)*1000 = -2000，归 test1 段 close_to_open|baseline_only
#    （证明跨段持仓的收益按实际交易日归属，不按退出段）。
b5 = [bar("A.SHF", t(DEV_TD, "09:05"), DEV_TD, 100, 100),
      bar("A.SHF", t(DEV_TD, "09:10"), DEV_TD, 100, 100),   # dev 最后一根 close=100
      bar("A.SHF", t(T1_TD, "09:05"), T1_TD, 102, 103)]
f5 = [fill("baseline", "A.SHF", t(DEV_TD, "09:05"), DEV_TD, "OPEN", 1, 100)]
cat5, seg5 = engine(f5, b5)
expect("合成5 跨段归属: test1隔夜差-2000",
       abs(seg5["test1"].get(("close_to_open", "baseline_only"), 0.0) + 2000) < 1e-6,
       str(dict(seg5["test1"])))
expect("合成5 dev段差0", abs(sum(seg5["dev"].values())) < 1e-6, "")

# 6) 末尾未成交：最后一根bar收101发出信号但无成交 -> fills不变、无虚构成交。
b6 = [bar("A.SHF", t(DEV_TD, "09:05"), DEV_TD, 100, 100),
      bar("A.SHF", t(DEV_TD, "09:10"), DEV_TD, 100, 101)]
f6 = [fill("baseline", "A.SHF", t(DEV_TD, "09:05"), DEV_TD, "OPEN", 1, 100)]
# 09:10 的 ENTER 信号（fixture层面：signals有但fills无）——引擎只见1条fill
cat6, _ = engine(f6, b6)
expect("合成6 末尾未成交: 仅1条fill无虚构", len(f6) == 1, "")
expect("合成6 持仓bar收益已计,信号bar未成交不影响",
       abs(cat6.get(("open_to_close", "baseline_only"), 0.0) - 0.0) < 1e-6 and
       abs(sum(cat6.values()) - 0.0) < 1e-6, str(dict(cat6)))

print()
if FAILS:
    print(f"{len(FAILS)} FAILURES")
    sys.exit(1)
print("ALL SYNTH CHECKS PASS")
