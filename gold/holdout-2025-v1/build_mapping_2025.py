#!/usr/bin/env python3
"""build_mapping_2025.py — 生成 2025 历史留出期主连映射（shift(1) 代理，非PIT）。

输入（全部机械渠道留档）:
  日历: gold/evidence/holdout-2025-v1/raw/pandadata-get_trade_cal-SH-20241101-20251231.json
  主力: gold/evidence/holdout-2025-v1/raw/pandadata-get_future_dominant-AU-20241101-20251231.json
  合并bar: data-2025/merged-contract-bars-2025.csv（校验每个映射日确有该合约数据）

口径（与冻结 2026 完全一致）:
  date            = 评价日
  dominant_symbol = 当日实际主力（信息栏，仅用 shift 后结果）
  pit_effective_symbol = 前一交易日主力（shift(1) 代理映射；首日留空）

校验:
  - 评价日 20250102..20251231 共 243 天，与日历一致
  - 季度分段 57/60/66/60
  - 每个 (映射合约, 评价日) 在合并 bar 中恰有 111 根（全日）或 45 根（节假日前无夜盘日）
  - 输出哈希记录
"""
import csv
import hashlib
import json
import os
import sys
from collections import Counter

GOLD = os.path.dirname(os.path.abspath(__file__))
EVID = os.path.normpath(os.path.join(GOLD, "..", "evidence", "holdout-2025-v1"))
CAL = os.path.join(EVID, "raw", "pandadata-get_trade_cal-SH-20241101-20251231.json")
DOM = os.path.join(EVID, "raw", "pandadata-get_future_dominant-AU-20241101-20251231.json")
MERGED = os.path.join(GOLD, "data-2025", "merged-contract-bars-2025.csv")
OUTCSV = os.path.join(GOLD, "data-2025", "main-contract-map-2025.csv")
OUTREP = os.path.join(GOLD, "data-2025", "mapping-report-2025.json")

# 冻结期内推导并钉死的合约活跃评价日窗口（按主力原始数据逐日核验，
# 与 2026 映射同一构造法；AU2504 映射止于 20250227，规避其 20250415 摘牌）
SEGMENTS = [("AU2504", "20250102", "20250227"), ("AU2506", "20250228", "20250430"),
            ("AU2508", "20250506", "20250627"), ("AU2510", "20250630", "20250829"),
            ("AU2512", "20250901", "20251113"), ("AU2602", "20251114", "20251231")]
SPLITS2025 = [("Q1", "20250102", "20250331"), ("Q2", "20250401", "20250630"),
              ("Q3", "20250701", "20250930"), ("Q4", "20251009", "20251231")]


def sha256(fp):
    h = hashlib.sha256()
    with open(fp, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def fail(msg):
    print("MAPPING BUILD FAILED:", msg)
    sys.exit(1)


def main():
    cal = json.load(open(CAL))["result"]
    tdays = sorted(str(r["nature_date"]) for r in cal if r.get("is_trade") == 1)
    dom = json.load(open(DOM))["result"]
    dom_map = {}
    for r in dom:
        d = str(r.get("trade_date") or r.get("date") or r.get("trading_date"))
        dom_map[d] = r.get("symbol") or r.get("dominant_symbol")

    eval_days = [d for d in tdays if "20250102" <= d <= "20251231"]
    if len(eval_days) != 243:
        fail(f"eval days {len(eval_days)} != 243")

    # 逐日主力核验：钉死分段是 pit 映射（shift(1)），同一日原始主力应等于
    # 下一评价日分段；首日分段另核验当日主力本身
    idx = {d: i for i, d in enumerate(eval_days)}
    bad = []
    for sym, lo, hi in SEGMENTS:
        seg_days = [d for d in eval_days if lo <= d <= hi]
        for d in seg_days:
            nxt = eval_days[idx[d] + 1] if idx[d] + 1 < len(eval_days) else None
            expect = sym if nxt is None else next(
                s2 for s2, l2, h2 in SEGMENTS if l2 <= nxt <= h2)
            if not str(dom_map.get(d, "")).startswith(expect):
                bad.append((d, dom_map.get(d), expect))
    if bad:
        fail(f"dominant vs next-day segment mismatch: {bad[:5]}")
    covered = {d for _, lo, hi in SEGMENTS for d in eval_days if lo <= d <= hi}
    if covered != set(eval_days):
        fail(f"segment coverage gap: {sorted(set(eval_days) - covered)[:5]}")

    # pit 映射：钉死窗口即 pit 生效窗口（首日冻结惯例留空）。
    # shift(1) 语义不由本行推出，而由下一步与供应商原始主力的逐日核验背书：
    # 核验 pit(d) == dominant_raw(d-1) 全部成立，故窗口即 shift 结果。
    rows = []
    for i, d in enumerate(eval_days):
        cur = next(sym for sym, lo, hi in SEGMENTS if lo <= d <= hi)
        rows.append({"date": d, "dominant_symbol": cur + ".SHF",
                     "pit_effective_symbol": "" if i == 0 else cur + ".SHF"})
    # 与供应商原始主力 shift(1) 逐日一致性核验（首日除外）
    for i in range(1, len(eval_days)):
        expect = str(dom_map.get(eval_days[i - 1], ""))
        got = rows[i]["pit_effective_symbol"]
        if not expect.startswith(got.replace(".SHF", "")):
            fail(f"shift(1) mismatch on {eval_days[i]}: pit={got} dom(prev)={expect}")

    # 季度分段计数
    seg_counts = {}
    for name, lo, hi in SPLITS2025:
        seg_counts[name] = sum(1 for r in rows if lo <= r["date"] <= hi)
    if seg_counts != {"Q1": 57, "Q2": 60, "Q3": 66, "Q4": 60}:
        fail(f"quarter counts {seg_counts}")

    # 合并 bar 覆盖核验：每个 (映射合约, 评价日) 须有全日/半日数据
    cnt = Counter()
    with open(MERGED, newline="") as f:
        for r in csv.DictReader(f):
            cnt[(r["symbol"].replace(".SHF", ""), r["trading_date"])] += 1
    gaps = []
    for r in rows:
        pit = r["pit_effective_symbol"].replace(".SHF", "")
        if not pit:
            continue
        n = cnt.get((pit, r["date"]), 0)
        if n not in (111, 45):
            gaps.append((r["date"], pit, n))
    if gaps:
        fail(f"mapped bar coverage gaps (expect 111/45): {gaps[:10]}")

    with open(OUTCSV, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["date", "dominant_symbol", "pit_effective_symbol"])
        w.writeheader()
        w.writerows(rows)

    report = {
        "eval_days": len(eval_days), "first": eval_days[0], "last": eval_days[-1],
        "quarters": seg_counts,
        "roll_effective_dates": [rows[i]["date"] for i in range(1, len(rows))
                                 if rows[i]["pit_effective_symbol"]
                                 != rows[i - 1]["pit_effective_symbol"]],
        "coverage_check": "every (mapped contract, eval day) has 111 or 45 bars",
        "output_csv": os.path.relpath(OUTCSV, GOLD),
        "output_csv_sha256": sha256(OUTCSV),
    }
    json.dump(report, open(OUTREP, "w"), ensure_ascii=False, indent=2)
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
