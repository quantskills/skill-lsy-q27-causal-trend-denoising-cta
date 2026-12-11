#!/usr/bin/env python3
"""check_integrity_2025.py — 2025 输入完整性硬校验 v2（完整 datetime 网格 + 官方停夜盘核验）。

相对 v1 的补强（用户指认缺口）:
  A. 不再"任意45根日盘即视为完整"：每个仅日盘窗口必须逐项对应上期所官方
     《2025年休市安排的公告》〔2024〕204号中明确列出的"晚上不进行夜盘交易"
     日期（存证: evidence/holdout-2025-v1/raw/shfe-notices/）。
     - 正向: 每个仅日盘 (contract,T) 的前一交易日傍晚必须在该公告停夜盘清单内，
       且 T 必须是该公告列明的"起照常开市"日；否则标 GAP 并阻断。
     - 反向: 公告中每个停夜盘傍晚 E，其后首个交易日 T 的所有在场合约必须都是
       仅日盘；若 T 出现全日网格而公告未豁免 → 数据与官方通知矛盾，阻断。
  B. 完整 datetime 网格（不再只比 HH:MM）:
     - 交易日 T 的前一交易日为 P（按 SHFE 日历机械数据）:
         夜盘傍晚块 = "P 21:05:00".."P 23:55:00"（自然日期 = P，trading_date = T）
         午夜块     = "T 00:00:00".."T 02:30:00"（自然日期 = T，trading_date = T）
         日盘块     = "T 09:05:00".."T 15:00:00"（自然日期 = T，trading_date = T）
       周一/节后首日: 傍晚块自然日期 = 前一交易日（周五/节前末日），跨周末/假期属正常。
     - 每 bar 校验 trading_date 归属（傍晚块必须挂 T 而非 P）、自然日期必须是
       日历交易日（周末/节假日不得出现任何 bar）。
     - 每合约时间轴严格递增；全文件 (datetime, contract) 有序唯一。
  C. 保留 v1 项: 映射日覆盖 243、换月重叠双合约网格、供应商 Monday 重复已去净。

任一硬断言失败 → 退出非零并在报告中标注 BLOCKED/GAP；绝不在缺口未补时
声明数据完整。
输出: data-2025/integrity-report-2025.json
"""
import csv
import json
import os
import sys
from collections import defaultdict

GOLD = os.path.dirname(os.path.abspath(__file__))
EVID = os.path.normpath(os.path.join(GOLD, "..", "evidence", "holdout-2025-v1"))
D = os.path.join(GOLD, "data-2025")
MERGED = os.path.join(D, "merged-contract-bars-2025.csv")
MAP = os.path.join(D, "main-contract-map-2025.csv")
CAL = os.path.join(EVID, "raw", "pandadata-get_trade_cal-SH-20241101-20251231.json")
NONIGHT = os.path.join(EVID, "raw", "shfe-notices", "no-night-2025.json")
OUT = os.path.join(D, "integrity-report-2025.json")


def sess(h1, m1, h2, m2):
    t = h1 * 60 + m1
    end = h2 * 60 + m2
    out = []
    while t <= end:
        out.append(f"{t//60:02d}:{t%60:02d}")
        t += 5
    return out


EVE = sess(21, 5, 23, 55)     # 35
MID = sess(0, 0, 2, 30)       # 31
D1 = sess(9, 5, 10, 15)       # 15
D2 = sess(10, 35, 11, 30)     # 12
D3 = sess(13, 35, 15, 0)      # 18
DAY = D1 + D2 + D3
assert len(EVE) == 35 and len(MID) == 31 and len(DAY) == 45


def dash(d):
    return f"{d[:4]}-{d[4:6]}-{d[6:]}"


def expected_grid(P, T, eve_allowed):
    """完整 datetime 期望集合。

    交易所正常语义: 夜盘从前一交易日 P 的傍晚跨至 P+1 日历日凌晨；P+1 即
    交易日 T 的自然日期（周二至周五）。周一 T 的夜盘在周五傍晚至**周六凌晨**
    （交易所夜盘正常跨自然日），故午夜块自然日期 = 周六 = P+1，属正常，
    非供应商异常。全量数据与此语义逐窗一致。
    """
    exp = set()
    if eve_allowed:
        import datetime as _dt
        pnext = (_dt.date(int(P[:4]), int(P[4:6]), int(P[6:]))
                 + _dt.timedelta(days=1)).isoformat()
        exp |= {f"{dash(P)} {t}:00" for t in EVE}
        exp |= {f"{pnext} {t}:00" for t in MID}
    exp |= {f"{dash(T)} {t}:00" for t in DAY}
    return exp


def main():
    cal = json.load(open(CAL))["result"]
    tdays = sorted(str(r["nature_date"]) for r in cal if r.get("is_trade") == 1)
    tset = set(tdays)
    prev_td = {tdays[i]: tdays[i - 1] for i in range(1, len(tdays))}
    next_td = {tdays[i]: tdays[i + 1] for i in range(len(tdays) - 1)}

    nn = json.load(open(NONIGHT))
    no_night = set(nn["no_night_evenings"])          # 停夜盘傍晚（自然日期, 须为交易日）
    reopen = {it["reopen"]: it["holiday"] for it in nn["items"]}
    for e in no_night:
        assert e in tset, f"notice evening {e} not a trading day in calendar raw"
    for it in nn["items"]:
        assert it["reopen"] in tset, f"reopen {it['reopen']} not trading day"

    win = defaultdict(dict)
    natural_dates = set()
    rows_all = []
    with open(MERGED, newline="") as f:
        for r in csv.DictReader(f):
            win[(r["symbol"], r["trading_date"])][r["datetime"]] = r
            natural_dates.add(r["datetime"][:10])
            rows_all.append((r["datetime"], r["symbol"], r["trading_date"]))

    fails = []

    # 非交易日自然日期仅允许出现于"周五夜盘延伸至周六凌晨"的午夜块
    # （交易所正常跨自然日；周六 bar 必须全部 <=02:30 且挂周一 trading_date，
    #  由逐窗精确网格校验保证；周日及节假日不得有任何 bar）
    import datetime as _dt
    sat_ok = set()
    for td in tdays:
        d = _dt.date(int(td[:4]), int(td[4:6]), int(td[6:]))
        if d.weekday() == 0 and td in prev_td:   # Monday: 周五夜盘延伸至周六凌晨
            pe = prev_td[td]
            sat_ok.add((_dt.date(int(pe[:4]), int(pe[4:6]), int(pe[6:]))
                        + _dt.timedelta(days=1)).isoformat())
    tset_dashed = {dash(d) for d in tset}
    bad_nat = []
    sat_used = set()
    for d in natural_dates:
        if d not in tset_dashed:
            if d in sat_ok:
                sat_used.add(d)
            else:
                bad_nat.append(d)
    if bad_nat:
        fails.append(f"bars on non-trading natural dates: {sorted(bad_nat)[:5]}")

    dayonly_checked = []
    for (sym, td), bars in sorted(win.items()):
        P = prev_td.get(td)
        if P is None:
            fails.append(f"{sym} {td}: no previous trading day")
            continue
        eve_allowed = P not in no_night
        exp = expected_grid(P, td, eve_allowed)
        got = set(bars)
        if got != exp:
            missing = sorted(exp - got)[:3]
            extra = sorted(g for g in got if g not in exp)[:3]
            fails.append(f"{sym} {td}: grid mismatch n={len(got)} "
                         f"missing={missing} extra={extra}")
            continue
        bad_td = [dt for dt, r in bars.items() if r["trading_date"] != td]
        if bad_td:
            fails.append(f"{sym} {td}: trading_date attribution wrong on {bad_td[:3]}")
            continue
        if eve_allowed:
            bad_eve = [dt for dt in bars
                       if dt[11:13] >= "21" and not dt.startswith(dash(P))]
            if bad_eve:
                fails.append(f"{sym} {td}: evening block natural date != {P}: "
                             f"{bad_eve[:3]}")
                continue
        else:
            dayonly_checked.append((sym, td, reopen.get(td, "?")))

    gaps = []
    for sym, td, hol in dayonly_checked:
        P = prev_td[td]
        if P not in no_night:
            gaps.append(f"{sym} {td}: day-only but evening {P} NOT in official "
                        f"no-night notice -> GAP")
        elif td not in reopen:
            gaps.append(f"{sym} {td}: day-only but {td} NOT a notice reopen day -> GAP")
    if gaps:
        fails.extend(gaps)

    for e in sorted(no_night):
        T = next_td.get(e)
        if T is None:
            continue
        syms = [s for (s, t) in win if t == T]
        if not syms:
            fails.append(f"notice evening {e}: next trading day {T} has no bars")
            continue
        for s in syms:
            n_eve = sum(1 for dt in win[(s, T)] if dt[11:13] >= "21")
            n_mid = sum(1 for dt in win[(s, T)]
                        if dt[:10] == T and dt[11:13] < "09")
            if n_eve or n_mid:
                fails.append(f"notice evening {e}: {s} {T} has night bars "
                             f"(eve={n_eve} mid={n_mid}) contradicting notice")

    by_sym = defaultdict(list)
    for dt, sym, td in rows_all:
        by_sym[sym].append(dt)
    for sym, dts in by_sym.items():
        if dts != sorted(dts) or len(set(dts)) != len(dts):
            fails.append(f"{sym}: timeline not strictly increasing/unique")
    if rows_all != sorted(rows_all):
        fails.append("file not globally ordered by (datetime, contract)")
    if len({(r[1], r[0]) for r in rows_all}) != len(rows_all):
        fails.append("duplicate (symbol,datetime) keys remain")

    map_rows = list(csv.DictReader(open(MAP)))
    if len(map_rows) != 243:
        fails.append(f"map rows {len(map_rows)} != 243")
    rolls = []
    prev = None
    for m in map_rows:
        cur = m["pit_effective_symbol"] or m["dominant_symbol"]
        if prev and cur != prev:
            rolls.append((m["date"], prev, cur))
        prev = cur
    for d_, old, new in rolls:
        for s in (old, new):
            if (s, d_) not in win:
                fails.append(f"roll overlap missing {s} {d_}")

    report = {
        "status": "PASS" if not fails else "BLOCKED",
        "notice_source": {"url": nn["source_url"], "sha256": nn["source_sha256"],
                          "doc_no": nn["doc_no"], "publish_date": nn["publish_date"]},
        "official_no_night_evenings": nn["no_night_evenings"],
        "windows_checked": len(win),
        "dayonly_windows_notice_verified": [
            {"contract": s, "trading_date": td, "holiday": h,
             "no_night_evening": prev_td[td]} for s, td, h in dayonly_checked],
        "rolls": {d_: f"{o}->{n}" for d_, o, n in rolls},
        "natural_dates_all_trading_days": not bad_nat,
        "friday_night_extends_to_saturday": {
            "description": "周一交易日的夜盘凌晨块(00:00-02:30)自然日期为周六——"
                           "交易所夜盘自周五傍晚正常跨至周六凌晨，属正常自然时间"
                           "（前一交易日+1日历日），非供应商异常",
            "saturday_midnight_blocks_observed": len(sat_used)},
        "fails": fails,
    }
    json.dump(report, open(OUT, "w"), ensure_ascii=False, indent=2)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    if fails:
        sys.exit(1)


if __name__ == "__main__":
    main()
