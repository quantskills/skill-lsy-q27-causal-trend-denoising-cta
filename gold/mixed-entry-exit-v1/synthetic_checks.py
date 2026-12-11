#!/usr/bin/env python3
"""mixed-entry-exit-v1 手工合成用例（先于任何真实回放运行）。

全部用例调用**真实** MixedLedger / evaluate_mixed（非 mock），期望值为本文件内
逐行手算常数；覆盖用户点名六项：两输入选择、不同持仓、无未来、换月、
缺行情守卫、下一 bar 成交；外加 evaluate_mixed 与冻结 rules.evaluate 的
退化等价模糊核验（A/B 对齐的数学基础）与同步/独立 Kalman 实例核验。

参数说明：合成用例用缩小参数 (channel=2, sma=3, exit_channel=2, warmup=4)
以便手算；冻结参数 20/60/10/120 只用于真实回放（引擎不内置参数值）。
"""
import os
import random
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "backtest"))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "dev"))

from runner import FeeTable, INITIAL_CNY, MULT  # noqa: E402
from cta_core.rules import (FLAT, LONG, SHORT, ENTER_LONG, EXIT_LONG,  # noqa: E402
                            NONE, evaluate, RuleParams)  # noqa: E402
from runner_mixed import MixedLedger, evaluate_mixed  # noqa: E402

TD = "20260106"  # 位于冻结 dev 段内
P = RuleParams(channel=2, sma=3, exit_channel=2, warmup=4)
FEE10 = {"date": TD, "symbol": "C1", "open_fee": "10",
         "close_yesterday_fee": "10", "close_today_fee": "10"}
TICK_CNY = 20.0  # slip_ticks=1 → 0.02*1000
PASS = []


def check(name, cond, detail=""):
    if not cond:
        raise AssertionError(f"[FAIL] {name} {detail}")
    PASS.append(name)
    print(f"[PASS] {name}")


def bar(contract, dt, td, o, c):
    return {"contract": contract, "datetime": dt, "trading_date": td,
            "open": float(o), "high": float(max(o, c)), "low": float(min(o, c)),
            "close": float(c), "origin": "clean"}


def bars1(closes, td=TD, start="2026-01-06 09:00", step_min=5, contract="C1"):
    from datetime import datetime, timedelta
    t0 = datetime.fromisoformat(start)
    out = []
    for i, c in enumerate(closes):
        dt = (t0 + timedelta(minutes=step_min * i)).isoformat(timespec="minutes")
        out.append(bar(contract, dt, td, c, c))  # 合成无跳空：open=close
    return out


def run_group(entry_src, exit_src, timeline, active_window, roll_plan=None,
              fees=None, params=P, name="T"):
    ft = FeeTable(fees if fees is not None else [dict(FEE10)])
    lg = MixedLedger(name, ft, entry_src, exit_src, params=params)
    lg.run(timeline, active_window, roll_plan or {})
    return lg


def fill_at(lg, side, dt):
    return [f for f in lg.fills if f["side"] == side and f["datetime"] == dt]


# ----------------------------------------------------------------------
# T1/T2  evaluate_mixed 单元级两输入选择（手工数列，无 Kalman 递推歧义）
# ----------------------------------------------------------------------
def t1_entry_uses_entry_series():
    # 空仓：xs_e 上破通道+SMA → 入场；xs_x 如何无关
    xs_e = [10.0, 10.0, 12.0, 12.0, 13.0]
    xs_x = [99.0, 1.0, 99.0, 1.0, 99.0]  # 任意捣乱值
    a = evaluate_mixed(xs_e, xs_x, FLAT, 5, P)
    check("T1a 入场只看入场序列", a == ENTER_LONG, a)
    # 空仓：xs_e 不上破（等于边界，严格不等式）→ 无动作，即使 xs_x 上破
    xs_e2 = [10.0, 10.0, 12.0, 12.0, 12.0]
    xs_x2 = [1.0, 1.0, 1.0, 1.0, 99.0]
    a2 = evaluate_mixed(xs_e2, xs_x2, FLAT, 5, P)
    check("T1b 入场序列未破则不动", a2 == NONE, a2)


def t2_exit_uses_exit_series():
    # 持多：xs_x 下破退出通道 → 退出；xs_e 上破入场条件也不得反手
    xs_e = [1.0, 1.0, 1.0, 1.0, 99.0]
    xs_x = [10.0, 12.0, 11.0, 10.5, 9.0]  # 9.0 < min(11.0,10.5)=10.5
    a = evaluate_mixed(xs_e, xs_x, LONG, 5, P)
    check("T2a 退出只看退出序列", a == EXIT_LONG, a)
    # 持多：xs_x 未破 → 不退出，即使 xs_e 满足入场
    xs_x2 = [10.0, 12.0, 11.0, 10.5, 10.5]  # 10.5 == min → 严格不等式不触发
    a2 = evaluate_mixed(xs_e, xs_x2, LONG, 5, P)
    check("T2b 退出序列未破则持有", a2 == NONE, a2)
    # 持空镜像
    xs_x3 = [1.0, 2.0, 1.5, 2.5, 3.0]  # 3.0 > max(1.5,2.5)=2.5
    a3 = evaluate_mixed([0.0] * 5, xs_x3, SHORT, 5, P)
    check("T2c 空头退出只看退出序列", a3 == "EXIT_SHORT", a3)


def t2b_degenerate_fuzz():
    """退化 xs_e is xs_x 时 evaluate_mixed 必须与冻结 evaluate 逐动作一致。"""
    rng = random.Random(20261103)
    mism = 0
    for it in range(20000):
        n = rng.randint(5, 40)
        xs = [round(rng.uniform(90, 110), 2)]
        for _ in range(n - 1):
            xs.append(round(xs[-1] + rng.uniform(-3, 3), 2))
        for pos in (FLAT, LONG, SHORT):
            for count in (P.warmup - 1, P.warmup, n):
                a1 = evaluate_mixed(xs, xs, pos, count, P)
                a2 = evaluate(xs, pos, count, P)
                if a1 != a2:
                    mism += 1
    check("T2d 退化等价模糊 20000×9 全部一致", mism == 0, f"mism={mism}")


# ----------------------------------------------------------------------
# T3/T3b 集成（统一时间线，同时判别入场输入与退出输入）——精确手算链
# closes: 100×6, 120×4, 112, 113, 114, 114, 114   (b1..b15, open=close)
# kalman 手算（Q=0.1, R=1；100 为常数不动点）：
#   精确 kalman 链（冻结实现逐根递推常数）：
#   m7=105.560870; m8=109.522007; m9=112.375946; m10=114.444626
#   m11=113.782660(c=112); m12=113.570958(c=113); m13=113.686943(c=114);
#   m14=113.771547(c=114); m15=113.833276(c=114)
# 各组手算路径（P=2/3/2/4）：
#   A(raw/raw)：b7进→b8开; b11退(112<min(120,120))→b12平; b13再进(114>max(112,113),
#               SMA=113)→b14开
#   D(kal/raw)：进/退同 A; b13 kal 再进被挡(m13=113.686943<max(m11,m12)=113.782660),
#               b14 才进(m14=113.771547>113.686943)→b15 开 [入场输入判别]
#   C(raw/kal)：进同 A; kal 退迟一bar：b12(m12=113.570958<min(m10,m11)=113.782660)
#               →b13 平; b13 再进→b14 开 [退出输入判别]
#   B(kal/kal)：b7进(m7=105.560870>100, SMA3=101.853623); 退同 C→b13 平;
#               b14进(m14=113.771547>max(m12,m13)=113.686943, SMA=113.676483)→b15 开
# ----------------------------------------------------------------------
T3_CLOSES = [100] * 6 + [120] * 4 + [112, 113, 114, 114, 114]


def _exp_fills(tl):
    b8, b12, b13, b14, b15 = (tl[i]["datetime"] for i in (7, 11, 12, 13, 14))
    return {
        "A": [("OPEN", b8, 120.0, 1), ("CLOSE", b12, 113.0, 1), ("OPEN", b14, 114.0, 1)],
        "B": [("OPEN", b8, 120.0, 1), ("CLOSE", b13, 114.0, 1), ("OPEN", b15, 114.0, 1)],
        "C": [("OPEN", b8, 120.0, 1), ("CLOSE", b13, 114.0, 1), ("OPEN", b14, 114.0, 1)],
        "D": [("OPEN", b8, 120.0, 1), ("CLOSE", b12, 113.0, 1), ("OPEN", b13, 114.0, -1),
              ("CLOSE", b14, 114.0, -1), ("OPEN", b15, 114.0, 1)],
    }


def t3_entry_input_selection():
    tl = bars1(T3_CLOSES)
    aw = {"C1": (TD, TD)}
    ledgers = {}
    for name, es, xs in (("A", "raw", "raw"), ("B", "kalman", "kalman"),
                         ("C", "raw", "kalman"), ("D", "kalman", "raw")):
        ledgers[name] = run_group(es, xs, tl, aw, name=f"T3{name}")
    exp = _exp_fills(tl)
    for name in "ABCD":
        got = [(f["side"], f["datetime"], f["raw_open"], f["direction"])
               for f in ledgers[name].fills]
        check(f"T3-{name} 成交序列与手算完全一致", got == exp[name], got)
    # 入场输入判别：A/C(raw 进) b14 再进；B/D(kal 进) 推迟到 b15
    check("T3-入场 raw 组 b14 再进 / kal 组 b14 不进",
          ("OPEN", exp["A"][2][1], 114.0, 1) in
          [(f["side"], f["datetime"], f["raw_open"], f["direction"]) for f in ledgers["A"].fills]
          and not any(f["side"] == "OPEN" and f["datetime"] == exp["D"][0][1] and False
                      for f in ledgers["D"].fills)
          and all(not (f["side"] == "OPEN" and f["datetime"] == exp["A"][2][1])
                  for f in ledgers["B"].fills + ledgers["D"].fills))
    # 退出输入判别：A/D(raw 退) b12 平；B/C(kal 退) b13 平
    check("T3-退出 raw 组 b12 平 / kal 组 b13 平",
          all(any(f["side"] == "CLOSE" and f["datetime"] == exp["A"][1][1]
                  for f in ledgers[n].fills) for n in "AD")
          and all(any(f["side"] == "CLOSE" and f["datetime"] == exp["B"][1][1]
                  for f in ledgers[n].fills) for n in "BC"))
    # kalman 独有入场：D 在 b13 有一次 SHORT 开仓（kal 入场下跌突破），A 没有
    d_short = [f for f in ledgers["D"].fills
               if f["side"] == "OPEN" and f["direction"] == -1]
    check("T3-kalman 入场独有 SHORT（D b13）", len(d_short) == 1
          and d_short[0]["datetime"] == exp["D"][2][1], d_short)
    # 精确账本净额
    tA = ledgers["A"].trades_closed[0]
    tC = ledgers["C"].trades_closed[0]
    tD1, tD2 = ledgers["D"].trades_closed
    check("T3-账本 A 首腿 net=-7060", abs(tA.net - (-7060.0)) < 1e-9, tA.net)
    check("T3-账本 C 首腿 net=-6060", abs(tC.net - (-6060.0)) < 1e-9, tC.net)
    check("T3-账本 D 首腿 net=-7060 次腿 net=-60",
          abs(tD1.net - (-7060.0)) < 1e-9 and abs(tD2.net - (-60.0)) < 1e-9,
          (tD1.net, tD2.net))
    # B 组双 kalman 实例独立且同步
    st = ledgers["B"].states["C1"]
    check("T3-B 组双 Kalman 独立实例且序列同步同值",
          st["k_e"] is not st["k_x"] and st["xs_e"] == st["xs_x"] and len(st["xs_e"]) == 15)
    check("T3-kalman 精确链 m15=113.83327638470936",
          abs(ledgers["D"].states["C1"]["k_e"].m - 113.83327638470936) < 1e-9)


def t3b_exit_input_selection():
    # 退出输入选择的独立复核已并入 T3（A/D vs B/C 平仓 bar）；此处复核
    # evaluate_mixed 持多/持空时绝不反手（先退出不同根）：
    xs_e = [1.0, 1.0, 1.0, 1.0, 99.0]
    a = evaluate_mixed(xs_e, [10.0, 12.0, 11.0, 10.5, 9.0], LONG, 5, P)
    check("T3b 持多退出时入场序列上破不得反手", a == EXIT_LONG, a)


# ----------------------------------------------------------------------
# T4 不同持仓：两合约独立方向 + 每合约自身数据预热（不继承）
# ----------------------------------------------------------------------
def t4_independent_positions():
    tl = bars1([100] * 6 + [120, 120, 120])
    for i, b in enumerate(tl):
        b["contract"] = "K1"
    tl2 = bars1([100] * 6 + [80, 80, 80], contract="K2",
                start="2026-01-06 09:10")  # K2 少前 2 根
    P6 = RuleParams(channel=2, sma=3, exit_channel=2, warmup=6)
    aw = {"K1": (TD, TD), "K2": (TD, TD)}
    fees = [dict(FEE10, symbol=s) for s in ("K1", "K2")]
    lg = run_group("raw", "raw", tl + tl2, aw, fees=fees, params=P6, name="T4")
    # K1 第7根(120)进; K2 第7根(80,窗口内仍含 100)才破通道 → 09:40 信号 09:45 成交
    f_k1 = [f for f in lg.fills if f["contract"] == "K1"]
    f_k2 = [f for f in lg.fills if f["contract"] == "K2"]
    check("T4a K1 单独开仓 LONG", len(f_k1) == 1 and f_k1[0]["direction"] == 1)
    check("T4b K2 单独开仓 SHORT（09:45 @80）",
          len(f_k2) == 1 and f_k2[0]["direction"] == -1
          and f_k2[0]["datetime"] == "2026-01-06T09:45" and f_k2[0]["raw_open"] == 80.0,
          f_k2)
    opens = [o for o in lg.open_positions({c: 100.0 for c in ("K1", "K2")})]
    dirs = sorted(o["direction"] for o in opens)
    check("T4c 两合约方向独立共存", dirs == [-1, 1], dirs)


# ----------------------------------------------------------------------
# T5 无未来：截断时间线前缀必须与全运行逐笔一致
# ----------------------------------------------------------------------
def t5_no_future():
    closes = T3_CLOSES
    tl = bars1(closes)
    aw = {"C1": (TD, TD)}
    full = run_group("raw", "kalman", tl, aw, name="T5F")
    cut = run_group("raw", "kalman", tl[:12], aw, name="T5C")
    n = 12
    cut_end = tl[11]["datetime"]
    key_s = lambda s: (s["contract"], s["datetime"], s["action"], s["x"])
    full_sig_pre = [key_s(s) for s in full.signals
                    if parse_iso(s["datetime"]) <= parse_iso(cut_end)]
    check("T5a signals 前缀逐笔一致", full_sig_pre == [key_s(s) for s in cut.signals],
          (len(full_sig_pre), len(cut.signals)))
    key_f = lambda f: (f["contract"], f["side"], f["datetime"], f["raw_open"],
                       f["price"], f["fee"], f["slip_cny"], f["reason"],
                       f.get("close_type", ""), f.get("raw_gross", ""), f.get("net", ""))
    full_fil_pre = [key_f(f) for f in full.fills
                    if parse_iso(f["datetime"]) <= parse_iso(cut_end)]
    check("T5b fills 前缀逐笔一致", full_fil_pre == [key_f(f) for f in cut.fills],
          (len(full_fil_pre), len(cut.fills)))
    key_e = lambda r: (r["datetime"], r["contract"], r["position"], r["equity"])
    full_eq_pre = [key_e(r) for r in full.equity_rows
                   if parse_iso(r["datetime"]) <= parse_iso(cut_end)]
    check("T5c equity 前缀逐 bar 一致", full_eq_pre == [key_e(r) for r in cut.equity_rows],
          (len(full_eq_pre), len(cut.equity_rows)))
    check("T5d 截断后持仓状态同前缀", cut.states["C1"]["pos"] == full.states["C1"]["pos"])


def parse_iso(ts):
    from datetime import datetime
    return datetime.fromisoformat(ts)


# ----------------------------------------------------------------------
# T6 换月：持仓迁移 + 旧 pending 取消 + 双腿计费 + 无跨合约价差 PnL
# closes C1: 100×6,120,80（b8 信号 EXIT_LONG → pending，换月日应被取消）
# 20260107 09:00：C1 open=110 / C2 open=130（C2 首根；roll 在阶段A先于成交）
# ----------------------------------------------------------------------
def t6_roll():
    TD2 = "20260107"
    c1 = bars1([100] * 6 + [120, 80], contract="C1")
    c1 += [bar("C1", "2026-01-07 09:00", TD2, 110, 110)]
    c2 = [bar("C2", "2026-01-07 09:00", TD2, 130, 130),
          bar("C2", "2026-01-07 09:05", TD2, 130, 130)]
    tl = sorted(c1 + c2, key=lambda b: b["datetime"])
    aw = {"C1": ("20260106", TD2), "C2": (TD2, TD2)}
    fees = [dict(FEE10), dict(FEE10, date=TD2), {"date": TD2, "symbol": "C2", "open_fee": "10",
                          "close_yesterday_fee": "10", "close_today_fee": "10"}]
    lg = run_group("raw", "raw", tl, aw, roll_plan={TD2: ("C1", "C2")},
                   fees=fees, name="T6")
    t = lg.trades_closed[0]
    # C1 腿：b7(120) 信号，b8 开盘 80 成交（合成跳空），roll 平 110
    #   → gross = (110-80)*1000 = +30000；平昨费 10；滑 40 → net +29940
    check("T6a 旧腿按旧合约 open=110 平仓", t.exit_raw_open == 110.0 and t.exit_reason == "ROLL")
    check("T6a2 旧腿 b8 开盘 80 成交", t.entry_raw_open == 80.0, t.entry_raw_open)
    check("T6b 旧腿 gross 精确 +30000", t.raw_gross == 30000.0, t.raw_gross)
    check("T6c 旧腿 net 精确 +29940", abs(t.net - 29940.0) < 1e-9, t.net)
    op = lg.open_positions({"C2": 130.0})
    check("T6d 新合约同方向开多 1 手", len(op) == 1 and op[0]["contract"] == "C2"
          and op[0]["direction"] == 1 and op[0]["entry_raw_open"] == 130.0, op)
    check("T6e roll 双腿事件齐备", len(lg.roll_events) == 2 and
          {e["leg"] for e in lg.roll_events} == {"CLOSE_OLD", "OPEN_NEW"})
    check("T6f 旧 pending 换月时取消并审计",
          len(lg.cancelled) == 1 and lg.cancelled[0]["action"] == EXIT_LONG,
          lg.cancelled)
    sig_close = [f for f in lg.fills if f["side"] == "CLOSE" and f["reason"] == "SIGNAL"]
    check("T6g 被取消的 pending 未成交", sig_close == [])
    check("T6h 无跨合约价差 PnL（逐合约记账）",
          all(abs(f["raw_gross"] - 30000.0) < 1e-9 for f in lg.fills
              if f.get("raw_gross") not in (None, "")))


# ----------------------------------------------------------------------
# T7 缺行情守卫 + 下一可交易 bar 开盘成交 + 尾部不虚构 open
# bars: 09:00(100) 09:05(120 信号) [09:10 缺失] 09:15(121 开盘成交) 09:20(80 退出信号→尾部 pending)
# ----------------------------------------------------------------------
def t7_gap_and_next_bar():
    P2 = RuleParams(channel=2, sma=2, exit_channel=2, warmup=2)
    tl = [bar("G1", "2026-01-06 08:55", TD, 100, 100),
          bar("G1", "2026-01-06 09:00", TD, 100, 100),
          bar("G1", "2026-01-06 09:05", TD, 120, 120),
          bar("G1", "2026-01-06 09:15", TD, 121, 120),
          bar("G1", "2026-01-06 09:20", TD, 80, 80)]
    aw = {"G1": (TD, TD)}
    lg = run_group("raw", "raw", tl, aw, fees=[dict(FEE10, symbol="G1")],
                   params=P2, name="T7")
    f = lg.fills
    check("T7a 信号在 09:05，绝不同 bar 成交",
          any(s["datetime"] == "2026-01-06 09:05" and s["action"] == "ENTER_LONG"
              for s in lg.signals) and
          all(not (fl["side"] == "OPEN" and fl["datetime"] == "2026-01-06 09:05")
              for fl in f))
    hit = fill_at(lg, "OPEN", "2026-01-06 09:15")
    check("T7b 缺行情顺延到下一可交易 bar 09:15 开盘成交",
          len(hit) == 1 and hit[0]["raw_open"] == 121.0, hit)
    check("T7c 无 09:10 虚构成交", all("09:10" not in fl["datetime"] for fl in f))
    check("T7d 尾部 pending 单列不虚构平仓",
          len(lg.pending_final) == 1 and len([x for x in f if x["side"] == "CLOSE"]) == 0,
          lg.pending_final)


def main():
    t1_entry_uses_entry_series()
    t2_exit_uses_exit_series()
    t2b_degenerate_fuzz()
    t3_entry_input_selection()
    t3b_exit_input_selection()
    t4_independent_positions()
    t5_no_future()
    t6_roll()
    t7_gap_and_next_bar()
    print(f"\nALL {len(PASS)} SYNTHETIC CHECKS PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
