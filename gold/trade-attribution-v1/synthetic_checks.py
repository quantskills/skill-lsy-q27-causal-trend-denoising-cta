#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""trade-attribution-v1 独立手算合成检查 v2：直接调用真实归因函数
（attribution.daily_attribution / position_categories），预期值为手工推导常数。
覆盖：仅入场延迟/仅退出延迟/反向仓位/换月无价差/跨段持仓归属/末尾未成交。
断言失败退出非0。"""
import os
import sys
from collections import defaultdict

HERE = os.path.dirname(os.path.abspath(__file__))
GOLD = os.path.normpath(os.path.join(HERE, ".."))
sys.path.insert(0, os.path.join(GOLD, "backtest"))
sys.path.insert(0, HERE)
from runner import parse_dt, MULT, segment_of  # noqa: E402
from attribution import daily_attribution, position_categories  # noqa: E402

FAILS = []


def expect(name, ok, detail=""):
    print(f"[{'PASS' if ok else 'FAIL'}] {name}" + ("" if ok else f" -> {detail}"))
    if not ok:
        FAILS.append(name)


DEV_LAST, T1_FIRST = "20260430", "20260506"   # 真实分段边界
assert segment_of(DEV_LAST) == "dev" and segment_of(T1_FIRST) == "test1"


def bar(c, t, td, o, cl):
    return {"symbol": c, "contract": c, "datetime": t, "trading_date": td,
            "open": o, "close": cl, "high": max(o, cl), "low": min(o, cl)}


def fill(g, c, t, td, side, direction, raw, reason="SIGNAL", fee=0.0, slip=0.0):
    return {"group": g, "contract": c, "datetime": t, "trading_date": td,
            "side": side, "direction": str(direction), "raw_open": str(raw),
            "reason": reason, "fee": str(fee), "slip_cny": str(slip)}


def t(day, hm):
    return {"20260430": "2026-04-30", "20260506": "2026-05-06"}[day] + " " + hm


def run_case(name, fills_, bars_, want_cat, fee=0.0, slip=0.0, want_net=None,
             want_seg=None):
    cat, cat_seg, _, roll_rows = position_categories(fills_, bars_)
    nonzero = {f"{p}|{c}": round(v, 2) for (p, c), v in cat.items() if abs(v) > 1e-9}
    ok = all(abs(cat.get(k, 0.0) - v) < 1e-6 for k, v in want_cat.items())
    expect(f"{name} 分类毛差", ok, str(nonzero))
    if want_net is not None:
        fee_d = sum(float(f["fee"]) for f in fills_ if f["group"] == "filtered") - \
            sum(float(f["fee"]) for f in fills_ if f["group"] == "baseline")
        slip_d = sum(float(f["slip_cny"]) for f in fills_ if f["group"] == "filtered") - \
            sum(float(f["slip_cny"]) for f in fills_ if f["group"] == "baseline")
        net = sum(cat.values()) - fee_d - slip_d   # S1恒等式：净差=毛差-费差-滑点差
        expect(f"{name} 净差", abs(net - want_net) < 1e-6, f"got {net}")
    if want_seg:
        for seg, kv in want_seg.items():
            for k, v in kv.items():
                got = cat_seg[seg].get(k, 0.0)
                expect(f"{name} [{seg} {k[0]}|{k[1]}={v}]", abs(got - v) < 1e-6,
                       f"got {got}")
    return cat, cat_seg, roll_rows


# 1) 仅入场延迟：b t1进，f t2进(o=101)，同 t3(o=102)退。
#    手算：b毛+2000（t2/t3隔夜各+1），f毛+1000，差=-1000=close_to_open|baseline_only。
b1 = [bar("A.SHF", t(DEV_LAST, "09:05"), DEV_LAST, 100, 100),
      bar("A.SHF", t(DEV_LAST, "09:10"), DEV_LAST, 101, 101),
      bar("A.SHF", t(DEV_LAST, "09:15"), DEV_LAST, 102, 102)]
f1 = [fill("baseline", "A.SHF", t(DEV_LAST, "09:05"), DEV_LAST, "OPEN", 1, 100),
      fill("filtered", "A.SHF", t(DEV_LAST, "09:10"), DEV_LAST, "OPEN", 1, 101),
      fill("baseline", "A.SHF", t(DEV_LAST, "09:15"), DEV_LAST, "CLOSE", 1, 102),
      fill("filtered", "A.SHF", t(DEV_LAST, "09:15"), DEV_LAST, "CLOSE", 1, 102)]
run_case("合成1 仅入场延迟", f1, b1,
         {("close_to_open", "baseline_only"): -1000.0}, want_net=-1000.0)

# 2) 仅退出延迟：同进，b t2退，f t3退。t2 c=101。
#    手算：b毛0；f毛+1000（t2日内）；差=+1000=open_to_close|filtered_only。
b2 = [bar("A.SHF", t(DEV_LAST, "09:05"), DEV_LAST, 100, 100),
      bar("A.SHF", t(DEV_LAST, "09:10"), DEV_LAST, 100, 101),
      bar("A.SHF", t(DEV_LAST, "09:15"), DEV_LAST, 101, 101)]
f2 = [fill("baseline", "A.SHF", t(DEV_LAST, "09:05"), DEV_LAST, "OPEN", 1, 100),
      fill("filtered", "A.SHF", t(DEV_LAST, "09:05"), DEV_LAST, "OPEN", 1, 100),
      fill("baseline", "A.SHF", t(DEV_LAST, "09:10"), DEV_LAST, "CLOSE", 1, 100),
      fill("filtered", "A.SHF", t(DEV_LAST, "09:15"), DEV_LAST, "CLOSE", 1, 101)]
run_case("合成2 仅退出延迟", f2, b2,
         {("open_to_close", "filtered_only"): 1000.0}, want_net=1000.0)

# 3) 反向仓位：b多f空，t2 c=101。手算差=-2000=open_to_close|opposite。
b3 = [bar("A.SHF", t(DEV_LAST, "09:05"), DEV_LAST, 100, 100),
      bar("A.SHF", t(DEV_LAST, "09:10"), DEV_LAST, 100, 101),
      bar("A.SHF", t(DEV_LAST, "09:15"), DEV_LAST, 101, 101)]
f3 = [fill("baseline", "A.SHF", t(DEV_LAST, "09:05"), DEV_LAST, "OPEN", 1, 100),
      fill("filtered", "A.SHF", t(DEV_LAST, "09:05"), DEV_LAST, "OPEN", -1, 100),
      fill("baseline", "A.SHF", t(DEV_LAST, "09:15"), DEV_LAST, "CLOSE", 1, 101),
      fill("filtered", "A.SHF", t(DEV_LAST, "09:15"), DEV_LAST, "CLOSE", -1, 101)]
run_case("合成3 反向仓位", f3, b3,
         {("open_to_close", "opposite"): -2000.0}, want_net=-2000.0)

# 4) 换月无价差：dev末日A多收100；test1首日roll raw_open=100（无gap），B收101。
#    手算：gap=0；B日内两组各+1000相同；总差0；roll_rows持仓1/1、gap贡献0。
b4 = [bar("A.SHF", t(DEV_LAST, "09:05"), DEV_LAST, 100, 100),
      bar("B.SHF", t(T1_FIRST, "09:05"), T1_FIRST, 100, 101),
      bar("B.SHF", t(T1_FIRST, "09:10"), T1_FIRST, 101, 101)]
f4 = [fill("baseline", "A.SHF", t(DEV_LAST, "09:05"), DEV_LAST, "OPEN", 1, 100),
      fill("filtered", "A.SHF", t(DEV_LAST, "09:05"), DEV_LAST, "OPEN", 1, 100),
      fill("baseline", "A.SHF", t(T1_FIRST, "09:05"), T1_FIRST, "CLOSE", 1, 100, "ROLL"),
      fill("filtered", "A.SHF", t(T1_FIRST, "09:05"), T1_FIRST, "CLOSE", 1, 100, "ROLL"),
      fill("baseline", "B.SHF", t(T1_FIRST, "09:05"), T1_FIRST, "OPEN", 1, 100, "ROLL"),
      fill("filtered", "B.SHF", t(T1_FIRST, "09:05"), T1_FIRST, "OPEN", 1, 100, "ROLL"),
      fill("baseline", "B.SHF", t(T1_FIRST, "09:10"), T1_FIRST, "CLOSE", 1, 101),
      fill("filtered", "B.SHF", t(T1_FIRST, "09:10"), T1_FIRST, "CLOSE", 1, 101)]
cat4, _, roll4 = run_case("合成4 换月无价差", f4, b4, {}, want_net=0.0)
expect("合成4 总差0", abs(sum(cat4.values())) < 1e-6,
       str({f"{p}|{c}": round(v, 2) for (p, c), v in cat4.items() if abs(v) > 1e-9}))
expect("合成4 roll_rows持仓1/1且无gap贡献",
       len(roll4) == 1 and roll4[0][3] == 1 and roll4[0][4] == 1 and abs(roll4[0][7]) < 1e-6,
       str(roll4))
expect("合成4 换月leg间无价差项", all(
    not (r[4].startswith("close_to_open(roll") and abs(float(r[10])) > 1e-9)
    for r in position_categories(f4, b4, None)[2]), "")

# 5) 跨段持仓归属：b在dev末日建仓过夜进test1；f全程空仓；t2收100，t3 o=102 c=103。
#    手算：差=-2000，归test1段 close_to_open|baseline_only（不按退出段/不按入场段）。
b5 = [bar("A.SHF", t(DEV_LAST, "09:05"), DEV_LAST, 100, 100),
      bar("A.SHF", t(DEV_LAST, "09:10"), DEV_LAST, 100, 100),
      bar("A.SHF", t(T1_FIRST, "09:05"), T1_FIRST, 102, 103)]
f5 = [fill("baseline", "A.SHF", t(DEV_LAST, "09:05"), DEV_LAST, "OPEN", 1, 100)]
run_case("合成5 跨段持仓归属", f5, b5, {},
         want_seg={"test1": {("close_to_open", "baseline_only"): -2000.0},
                   "dev": {("close_to_open", "both_flat"): 0.0,
                           ("open_to_close", "baseline_only"): 0.0}})

# 6) 末尾未成交：最后一bar信号但无成交 -> 仅1条fill，无虚构成交；持仓收益已计。
b6 = [bar("A.SHF", t(DEV_LAST, "09:05"), DEV_LAST, 100, 100),
      bar("A.SHF", t(DEV_LAST, "09:10"), DEV_LAST, 100, 101)]
f6 = [fill("baseline", "A.SHF", t(DEV_LAST, "09:05"), DEV_LAST, "OPEN", 1, 100)]
cat6, _, _ = run_case("合成6 末尾未成交", f6, b6, {})
expect("合成6 仅1条fill无虚构成交", len(f6) == 1, "")
expect("合成6 损益全部来自已成交持仓(-1000),信号无fill不新增项",
       abs(cat6.get(("open_to_close", "baseline_only"), 0.0) + 1000) < 1e-6 and
       len([1 for (p, c), v in cat6.items() if abs(v) > 1e-9]) == 1,
       str({f"{p}|{c}": round(v, 2) for (p, c), v in cat6.items() if abs(v) > 1e-9}))

# 7) 短仓换月gap方向：b/f 均短A（-1），roll raw_open=98（价跌有利），gap=+2000两组相同。
#    手算：gap贡献 (pf-pb)=0 -> 差0；roll_rows持仓-1/-1。
b7 = [bar("A.SHF", t(DEV_LAST, "09:05"), DEV_LAST, 100, 100),
      bar("B.SHF", t(T1_FIRST, "09:05"), T1_FIRST, 98, 98),
      bar("B.SHF", t(T1_FIRST, "09:10"), T1_FIRST, 98, 98)]
f7 = [fill("baseline", "A.SHF", t(DEV_LAST, "09:05"), DEV_LAST, "OPEN", -1, 100),
      fill("filtered", "A.SHF", t(DEV_LAST, "09:05"), DEV_LAST, "OPEN", -1, 100),
      fill("baseline", "A.SHF", t(T1_FIRST, "09:05"), T1_FIRST, "CLOSE", -1, 98, "ROLL"),
      fill("filtered", "A.SHF", t(T1_FIRST, "09:05"), T1_FIRST, "CLOSE", -1, 98, "ROLL"),
      fill("baseline", "B.SHF", t(T1_FIRST, "09:05"), T1_FIRST, "OPEN", -1, 98, "ROLL"),
      fill("filtered", "B.SHF", t(T1_FIRST, "09:05"), T1_FIRST, "OPEN", -1, 98, "ROLL"),
      fill("baseline", "B.SHF", t(T1_FIRST, "09:10"), T1_FIRST, "CLOSE", -1, 98),
      fill("filtered", "B.SHF", t(T1_FIRST, "09:10"), T1_FIRST, "CLOSE", -1, 98)]
cat7, _, roll7 = run_case("合成7 短仓换月gap方向", f7, b7, {}, want_net=0.0)
expect("合成7 roll_rows持仓-1/-1", len(roll7) == 1 and roll7[0][3] == -1 and roll7[0][4] == -1,
       str(roll7))

print()
if FAILS:
    print(f"{len(FAILS)} FAILURES")
    sys.exit(1)
print("ALL SYNTH CHECKS PASS")
