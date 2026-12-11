#!/usr/bin/env python3
"""harvest.py — 机械收割 PandaData 平台缓存中的完整 get_future_min 原始响应。

渠道（2026-11-03 验证，见 FETCH-LOG.md）：
  QuantStudio 应用在收到 truncated=False 的完整 MCP 响应时，将完整原始
  响应（含 raw.result.rows / total_rows / sha256 / request_id）写入平台
  缓存库 $DSH_HOME/quantskills/database/panda-<id>.json。
  本脚本按 (method, params) 精确匹配计划窗口，机械校验完整性后字节复制到
  证据目录并记录 SHA256。模型不接触行情数值本身，只做文件级复制与计数校验。

时间语义（2026-11-03 用户裁定）：
  fetched_at = 平台缓存条目 fetchedAt（平台记录的网关取数时刻，可核验：
               该值同时存在于证据 JSON 内部，且缓存文件为平台所写）。
  copied_at  = 证据文件 birthtime（本地副本创建时间；≤ 首次收割时刻的近似，
               不等于 PandaData 实际取数时刻，仅作上界参考）。
  已收割行（status=harvested）一经写入永不被本脚本修改或重复制
  （断点重跑幂等：保持首采集时间、哈希及文件字节不变）。

用法: python3 harvest.py
输出: 打印简短摘要；更新 manifest-min5m.csv 与 raw/min5m-cache/。
"""
import csv
import hashlib
import json
import os
import shutil
import sys
from datetime import datetime, timezone, timedelta

GOLD = os.path.dirname(os.path.abspath(__file__))
EVID = os.path.join(GOLD, "..", "evidence", "holdout-2025-v1")
PLAN = os.path.join(EVID, "fetch-windows.csv")
MANIFEST = os.path.join(EVID, "manifest-min5m.csv")
OUTDIR = os.path.join(EVID, "raw", "min5m-cache")
DB = os.path.expanduser("~/.dsh-quantstudio/quantskills/database")
FIELDS = ["datetime", "trading_date", "open", "high", "low", "close"]
TZ8 = timezone(timedelta(hours=8))
FIELDNAMES = ["symbol", "start", "end", "rows", "sha256", "cache_id",
              "fetched_at", "copied_at", "status"]

os.makedirs(OUTDIR, exist_ok=True)


def sha256_of(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def to8(iso):
    dt = datetime.fromisoformat(iso.replace("Z", "+00:00"))
    return dt.astimezone(TZ8).strftime("%Y-%m-%dT%H:%M:%S+0800")


def load_db_index():
    """扫描平台缓存库，返回 {(symbol,start,end): (path, mtime, entry)}，取最新。"""
    idx = {}
    for name in os.listdir(DB):
        if not name.startswith("panda-") or not name.endswith(".json"):
            continue
        p = os.path.join(DB, name)
        try:
            d = json.load(open(p))
        except Exception:
            continue
        src = d.get("source") or {}
        if src.get("kind") != "pandadata" or src.get("method") != "get_future_min":
            continue
        prm = src.get("params") or {}
        key = (prm.get("symbol"), prm.get("start_date"), prm.get("end_date"))
        if key[0] is None:
            continue
        mtime = os.path.getmtime(p)
        if key not in idx or mtime > idx[key][1]:
            idx[key] = (p, mtime, d)
    return idx


def verify_and_copy(sym, start, end, cache_path, entry):
    """机械校验完整性；通过后字节复制。返回 (ok, msg, rows, sha, fetched_at, copied_at)."""
    raw = (entry.get("raw") or {})
    res = raw.get("result") or {}
    # 1) 响应必须自称完整
    if res.get("truncated") is not False:
        return False, f"raw.result.truncated={res.get('truncated')}", 0, "", "", ""
    rows = entry.get("rows") or []
    total = res.get("total_rows")
    # 2) 行数三重一致：rows / total_rows / rowCount
    if total is None or len(rows) != total or entry.get("rowCount") != total:
        return False, f"row mismatch rows={len(rows)} total_rows={total} rowCount={entry.get('rowCount')}", len(rows), "", "", ""
    # 3) 请求参数回核（raw 内的 params 与缓存 source params 一致）
    rp = raw.get("params") or {}
    sp = (entry.get("source") or {}).get("params") or {}
    full_sym = sym if "." in sym else f"{sym}.SHF"
    for d in (rp, sp):
        if not (d.get("symbol") == full_sym and d.get("start_date") == start
                and d.get("end_date") == end and d.get("frequency") == "5m"):
            return False, f"params mismatch {d}", len(rows), "", "", ""
    if sp.get("fields") != FIELDS:
        return False, f"fields mismatch {sp.get('fields')}", len(rows), "", "", ""
    # 4) 行数必须在单窗物理上限内（2 个交易日 <= 222 行 + 余量）
    if not (1 <= len(rows) <= 260):
        return False, f"row count out of range: {len(rows)}", len(rows), "", "", ""
    dst = os.path.join(OUTDIR, f"{sym}__{start}__{end}.json")
    shutil.copyfile(cache_path, dst)  # 字节复制
    sha = sha256_of(dst)
    if sha256_of(cache_path) != sha:
        return False, "copy sha mismatch", len(rows), "", "", ""
    fetched_at = to8(entry["fetchedAt"]) if entry.get("fetchedAt") else ""
    copied_at = datetime.fromtimestamp(os.stat(dst).st_birthtime, TZ8).strftime(
        "%Y-%m-%dT%H:%M:%S+0800")
    return True, "ok", len(rows), sha, fetched_at, copied_at


def main():
    idx = load_db_index()
    # 读已有 manifest。done 键与 plan 一致：symbol 不带 .SHF 后缀
    # （2026-11-03 修复：此前键带后缀永远 miss，导致每轮重收并覆盖时间戳；
    #   受影响的历史 manifest 留存为 manifest-min5m.csv.hist-20261103-overwritebug）。
    done = {}
    if os.path.exists(MANIFEST):
        with open(MANIFEST) as f:
            for r in csv.DictReader(f):
                if r.get("status") == "harvested":
                    done[(r["symbol"], r["start"], r["end"])] = r
    plan = list(csv.DictReader(open(PLAN)))
    out_rows, new_n, pend_n, fail = [], 0, 0, []
    for w in plan:
        sym, start, end = w["symbol"], w["start"], w["end"]
        if (sym, start, end) in done:  # 已收割：原样保留，不复制、不改写
            out_rows.append(done[(sym, start, end)])
            continue
        key = (f"{sym}.SHF", start, end)
        hit = idx.get(key)
        if not hit:
            out_rows.append({"symbol": sym, "start": start, "end": end, "rows": "",
                             "sha256": "", "cache_id": "", "fetched_at": "", "copied_at": "",
                             "status": "pending"})
            pend_n += 1
            continue
        path, mtime, entry = hit
        ok, msg, n, sha, fetched_at, copied_at = verify_and_copy(sym, start, end, path, entry)
        cache_id = os.path.basename(path).replace("panda-", "").replace(".json", "")
        row = {"symbol": sym, "start": start, "end": end, "rows": str(n), "sha256": sha,
               "cache_id": cache_id, "fetched_at": fetched_at, "copied_at": copied_at,
               "status": "harvested" if ok else f"FAILED:{msg}"}
        out_rows.append(row)
        if ok:
            new_n += 1
        else:
            fail.append((sym, start, end, msg))
    sym_order = {s: i for i, s in enumerate(
        ["AU2504", "AU2506", "AU2508", "AU2510", "AU2512", "AU2602"])}
    out_rows.sort(key=lambda r: (sym_order.get(r["symbol"], 99), r["start"]))
    with open(MANIFEST, "w", newline="") as f:
        wr = csv.DictWriter(f, fieldnames=FIELDNAMES)
        wr.writeheader()
        wr.writerows(out_rows)
    harv_n = sum(1 for r in out_rows if r["status"] == "harvested")
    print(f"harvested_new={new_n} total_harvested={harv_n}/{len(out_rows)} pending={pend_n} failed={len(fail)}")
    for s, st, e, m in fail[:10]:
        print(f"  FAILED {s} {st}-{e}: {m}")
    pend = [r for r in out_rows if r["status"] == "pending"][:6]
    for r in pend:
        print(f"  pending {r['symbol']} {r['start']}-{r['end']}")


if __name__ == "__main__":
    sys.exit(main())
