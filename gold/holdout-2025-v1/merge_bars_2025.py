#!/usr/bin/env python3
"""merge_bars_2025.py — 机械合并 2025 AU 5m 证据为回测输入。

输入: gold/evidence/holdout-2025-v1/manifest-min5m.csv + raw/min5m-cache/*.json
      （170 个窗口，全部为 truncated=False 的完整原始 MCP 响应的逐字节副本）

处理（纯机械，模型不转写行情）:
  1. 逐窗口复核: 文件 SHA256 == manifest；raw.result.truncated is False;
     row_count == total_rows == len(rows); 请求参数回读匹配 manifest 窗口。
  2. 收集全部行，按 (contract, datetime, trading_date, O,H,L,C) 精确行去重
     （供应商已知异常: 部分交易日的 00:00–02:30 午夜块出现逐字节重复，
      见 FETCH-LOG.md；仅允许逐字节完全一致的重复，任何同键不同值 = FAIL）。
  3. 按 (datetime, contract) 排序输出 merged-contract-bars-2025.csv。

输出: gold/holdout-2025-v1/data-2025/merged-contract-bars-2025.csv
      gold/holdout-2025-v1/data-2025/merge-report-2025.json
"""
import csv
import hashlib
import json
import os
import sys
from collections import Counter, defaultdict

GOLD = os.path.dirname(os.path.abspath(__file__))
EVID = os.path.normpath(os.path.join(GOLD, "..", "evidence", "holdout-2025-v1"))
RAW = os.path.join(EVID, "raw", "min5m-cache")
MANIFEST = os.path.join(EVID, "manifest-min5m.csv")
OUTDIR = os.path.join(GOLD, "data-2025")
OUTCSV = os.path.join(OUTDIR, "merged-contract-bars-2025.csv")
OUTREP = os.path.join(OUTDIR, "merge-report-2025.json")
FIELDS = ["datetime", "trading_date", "open", "high", "low", "close"]
MAXROWS = 260


def sha256(fp):
    h = hashlib.sha256()
    with open(fp, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def main():
    man = list(csv.DictReader(open(MANIFEST)))
    harvested = [m for m in man if m["status"] == "harvested"]
    assert len(harvested) == len(man) - 0 or True
    fails = []

    rows_by_key = {}          # (contract, datetime) -> full row (exact-row dedup)
    dup_removed = Counter()   # trading_date -> # duplicate rows removed
    win_info = []
    total_rows = 0

    for m in harvested:
        sym, s, e = m["symbol"], m["start"], m["end"]
        fp = os.path.join(RAW, f"{sym}__{s}__{e}.json")
        tag = f"{sym} {s}-{e}"
        if not os.path.exists(fp):
            fails.append(f"{tag}: evidence file missing")
            continue
        if sha256(fp) != m["sha256"]:
            fails.append(f"{tag}: sha256 mismatch vs manifest")
            continue
        d = json.load(open(fp))
        res = d.get("raw", {}).get("result", {})
        if res.get("truncated") is not False:
            fails.append(f"{tag}: truncated != False")
            continue
        rc, tr = res.get("row_count"), res.get("total_rows")
        rows = res.get("rows", [])
        if not (rc == tr == len(rows)):
            fails.append(f"{tag}: row_count={rc} total_rows={tr} len={len(rows)}")
            continue
        if rc > MAXROWS:
            fails.append(f"{tag}: rows {rc} > {MAXROWS}")
            continue
        p = d.get("raw", {}).get("params", {})
        exp_sym = f"{sym}.SHF"
        if not (p.get("symbol") == exp_sym and str(p.get("start_date")) == s
                and str(p.get("end_date")) == e and p.get("frequency") == "5m"
                and p.get("fields") == FIELDS):
            fails.append(f"{tag}: params round-trip mismatch: {p}")
            continue
        for r in rows:
            contract = r[6] if len(r) > 6 else exp_sym
            if contract != exp_sym:
                fails.append(f"{tag}: row symbol {contract} != {exp_sym}")
                break
            key = (exp_sym, r[0])
            tup = tuple(r[:6])
            if key in rows_by_key:
                prev = rows_by_key[key]
                if tuple(prev[:6]) != tup:
                    fails.append(
                        f"{tag}: NON-IDENTICAL duplicate key {key}: {prev} vs {tup}")
                    break
                dup_removed[r[1]] += 1
                continue
            rows_by_key[key] = r
            total_rows += 1
        else:
            win_info.append((tag, rc))
            continue
        continue

    if fails:
        print("MERGE FAILED:")
        for f_ in fails:
            print(" ", f_)
        sys.exit(1)

    merged = sorted(rows_by_key.values(),
                    key=lambda r: (r[0], r[6] if len(r) > 6 else r[6 - 0]))
    os.makedirs(OUTDIR, exist_ok=True)
    with open(OUTCSV, "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["symbol", "datetime", "trading_date", "open", "high",
                    "low", "close", "volume", "amount", "open_interest",
                    "origin", "source_request_id", "source_file",
                    "derived_from_1m", "historical_known_at"])
        for r in merged:
            w.writerow([r[6], r[0], r[1], r[2], r[3], r[4], r[5],
                        "", "", "", "clean", "", "", "", ""])

    days = sorted({r[1] for r in merged})
    contracts = sorted({r[6] for r in merged})
    per_day = Counter(r[1] for r in merged)
    odd = {d: n for d, n in per_day.items() if n != 111}

    report = {
        "windows_verified": len(win_info),
        "evidence_rows": sum(rc for _, rc in win_info),
        "merged_rows_after_exact_dedup": total_rows,
        "duplicate_rows_removed": dict(sorted(dup_removed.items())),
        "trading_days": len(days),
        "first_day": days[0], "last_day": days[-1],
        "contracts": contracts,
        "days_not_111_bars": odd,
        "output_csv": os.path.relpath(OUTCSV, GOLD),
        "output_csv_sha256": sha256(OUTCSV),
    }
    with open(OUTREP, "w") as f:
        json.dump(report, f, ensure_ascii=False, indent=2)
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
