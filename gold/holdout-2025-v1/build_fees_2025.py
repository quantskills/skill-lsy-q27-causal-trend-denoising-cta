#!/usr/bin/env python3
"""构建 2025 AU 历史留出期费率表（holdout-2025-v1）。

依据（全部为官方通知原文留证，见 ../evidence/holdout-2025-v1/raw/）：
1. 2019-10-08 通知（自2019-10-14 起）：黄金非6/12月合约 2元/手、平今免；
   2/4/8/10月合约进入交割月前第二月第一个交易日起恢复 10元/手、平今免；
   6/12月合约 20元/手、平今免（未被调整的基线）。
2. 2024-04-18 通知：仅 AU2406 平今30、AU2408 平今6（2024年合约特例，不影响 2025）。
3. 2025-04-23 通知（自2025-04-25 交易起）：AU2506 开/平 20、平今 20。
4. 2025-05-14（上期发〔2025〕136号，自2025-05-16 即5/15晚起）及附件一览表：
   AU2506 20/平今20；AU2507 20/免；AU2508 20/平今20；AU2510 10/免；
   AU2512 20/免；AU2602 10/免；其他月合约 10/免，
   进入交割月前第二月第一个交易日起 20/免。
   （2025-02-18 通知附件核实为橡胶/BR，与黄金无关。）

映射窗口内全部费率均由上述直接证据确定；映射首个活跃日前
（2025-05-16 前）的其他月合约费率（2 或 10 元）不构成映射窗口输入，
不影响本回测。费率按历史证据日期适用；observed_at 为取证时刻。
日历日核验：20250205/20250801/20251201 均为当月首个交易日
（PandaData get_trade_cal，机械复制件 raw/pandadata-get_trade_cal-*.json）。
"""
import csv
import json
import os

HERE = os.path.dirname(os.path.abspath(__file__))
GOLD = os.path.normpath(os.path.join(HERE, ".."))
EV = os.path.join(GOLD, "evidence", "holdout-2025-v1")
OUT = os.path.join(HERE, "data-2025")
os.makedirs(OUT, exist_ok=True)

# shift(1) 映射（与 PROTOCOL-FREEZE-2025 一致，由 raw 主力序列机械派生）
raw = json.load(open(os.path.join(EV, "raw/pandadata-get_future_dominant-AU-20241101-20251231.json")))
dom = {}
for r in raw["result"]:
    d = r["date"]
    if d in dom and dom[d] != r["symbol"]:
        raise SystemExit(f"dominant conflict {d}")
    dom[d] = r["symbol"]
cal = [str(r["nature_date"]) for r in json.load(
    open(os.path.join(EV, "raw/pandadata-get_trade_cal-SH-20241101-20251231.json")))["result"]]
prev = {cal[i]: cal[i - 1] for i in range(1, len(cal))}
eval_days = [d for d in cal if "20250101" <= d <= "20251231"]
mapping = {d: dom[prev[d]] for d in eval_days}

JUMP = {"AU2504": "20250205", "AU2506": "20250425", "AU2510": "20250801", "AU2602": "20251201"}


def fee(sym, d):
    """返回 (open, close_yesterday, close_today, basis)。"""
    if sym == "AU2504.SHF":
        if d < JUMP["AU2504"]:
            return 2, 2, 0, "2019通知:其他月2元/平今免(20191014-)"
        return 10, 10, 0, "2019通知:2/4/8/10月进交割月前第二月首交易日起10元/免"
    if sym == "AU2506.SHF":
        if d < JUMP["AU2506"]:
            return 20, 20, 0, "6月合约20/平今免(2019基线,20250423通知前)"
        return 20, 20, 20, "20250423通知(自20250425):AU2506 20/平今20"
    if sym == "AU2508.SHF":
        return 20, 20, 20, "20250514通知附件:AU2508 20/平今20(自20250516)"
    if sym == "AU2510.SHF":
        if d < JUMP["AU2510"]:
            return 10, 10, 0, "20250514通知:其他月10/平今免"
        return 20, 20, 0, "20250514通知:进交割月前第二月首交易日起20/免(20250801=8月首日)"
    if sym == "AU2512.SHF":
        return 20, 20, 0, "20250514通知:12月合约20/平今免"
    if sym == "AU2602.SHF":
        if d < JUMP["AU2602"]:
            return 10, 10, 0, "20250514通知:其他月10/平今免"
        return 20, 20, 0, "20250514通知:进交割月前第二月首交易日起20/免(20251201=12月首日)"
    raise SystemExit(f"unknown {sym}")


rows = []
for d in eval_days:
    sym = mapping[d]
    o, cy, ct, basis = fee(sym, d)
    rows.append({"date": d, "symbol": sym.replace(".SHF", ""),
                 "open_fee": o, "close_yesterday_fee": cy, "close_today_fee": ct,
                 "basis": basis, "status": "EVIDENCE_CHAINED",
                 "observed_at": "2026-11-03 (取证时刻非历史发布时刻)"})

# 换月生效日旧合约平仓腿费率（旧合约在生效日首根 bar 被平）
ROLLS = [("20250228", "AU2504"), ("20250506", "AU2506"), ("20250630", "AU2508"),
         ("20250901", "AU2510"), ("20251114", "AU2512")]
have = {(r["date"], r["symbol"]) for r in rows}
for d, sym in ROLLS:
    if (d, sym) not in have:
        o, cy, ct, basis = fee(sym + ".SHF", d)
        rows.append({"date": d, "symbol": sym, "open_fee": o, "close_yesterday_fee": cy,
                     "close_today_fee": ct, "basis": basis + "（换月旧腿平仓日）",
                     "status": "EVIDENCE_CHAINED",
                     "observed_at": "2026-11-03 (取证时刻非历史发布时刻)"})

rows.sort(key=lambda r: (r["date"], r["symbol"]))
path = os.path.join(OUT, "au-exchange-fees-by-date-2025.csv")
with open(path, "w", newline="") as f:
    w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
    w.writeheader()
    w.writerows(rows)
print(f"wrote {path} rows={len(rows)}")
# 费率跳变日清单（审计）
jumps = {}
for r in rows:
    key = (r["symbol"], r["open_fee"], r["close_today_fee"])
    jumps.setdefault(r["symbol"], []).append((r["date"], r["open_fee"], r["close_today_fee"]))
for sym, seq in jumps.items():
    seen = []
    for d, o, ct in seq:
        if not seen or seen[-1][1:] != (o, ct):
            seen.append((d, o, ct))
    print(sym, seen)
