#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""带完整输入前置守卫的全窗复跑（execution-guard-v1）。

- 预期首bar表来自冻结 calendar-vs-map.csv 前驱 + grid_audit.expected_for（禁止从行情首行反推）。
- 用 importlib 加载原 backtest/run_real.py 为独立模块；仅模块局部替换其 GroupLedger 引用为
  绑定预期表的 GuardedGroupLedger 子类、以 --outdir 指向本批 out；调用原 main()。
  不替换全局 sys.modules，不修改任何旧文件。
- 另写 guard-manifest.json：wrapper/guard 代码SHA、真实 command/cwd/time、依赖路径、注入说明。
"""
import hashlib
import importlib.util
import json
import os
import sys
from datetime import date as _date

HERE = os.path.dirname(os.path.abspath(__file__))
GOLD = os.path.normpath(os.path.join(HERE, ".."))
sys.path.insert(0, os.path.join(GOLD, "backtest"))
sys.path.insert(0, os.path.join(GOLD, "evidence", "readiness-closure"))
from grid_audit import expected_for, day_labels  # noqa: E402
from guarded_runner import GuardedGroupLedger  # noqa: E402

OUT = os.path.join(HERE, "out")
RUN_REAL = os.path.join(GOLD, "backtest", "run_real.py")
ROLL_EFF = ["20260114", "20260720", "20260914", "20260311", "20260520"]  # 5个映射生效日


def sha(fp):
    h = hashlib.sha256()
    with open(fp, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def build_expected_table():
    cal = [r["date"] for r in csv_rows(GOLD, "reports/calendar-vs-map.csv")]
    prev_of = {cal[i]: cal[i - 1] for i in range(1, len(cal))}
    table = {}
    for td in ROLL_EFF:
        ds = _date(int(td[:4]), int(td[4:6]), int(td[6:8]))
        pv = prev_of[td]
        ps = _date(int(pv[:4]), int(pv[4:6]), int(pv[6:8]))
        first = min(expected_for(ds, ps, td))  # 该交易日预期首bar收盘标签
        table[td] = {"old": first, "new": first}
    return table


def csv_rows(base, rel):
    import csv
    return list(csv.DictReader(open(os.path.join(base, rel))))


def main():
    os.makedirs(OUT, exist_ok=True)
    table = build_expected_table()
    with open(os.path.join(GOLD, "evidence/execution-guard-v1/expected-roll-first-bar.json"),
              "w") as f:
        json.dump({"source": "calendar-vs-map prev + grid_audit.expected_for",
                   "note": "旧/新合约在生效日首bar收盘标签相同（同一时刻对价）",
                   "table": table}, f, ensure_ascii=False, indent=1)

    class _Guarded(GuardedGroupLedger):
        expected_roll_first_bar = table

    # importlib 加载原 driver；argv 在模块导入时解析 --outdir
    sys.argv = ["run_real.py", "--outdir", OUT]
    spec = importlib.util.spec_from_file_location("run_real_guarded_v1", RUN_REAL)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)          # 原入口的冻结SHA/网格/价格/费覆盖检查全部保留
    injected_from = mod.GroupLedger       # 原引用（= runner.GroupLedger），仅用于记录
    mod.GroupLedger = _Guarded            # 模块局部依赖注入（不替换全局 sys.modules）
    print(f"guard: injected GuardedGroupLedger into loaded run_real module "
          f"(was {injected_from}); expected table {len(table)} roll days")
    mod.main()

    # ---- postprocess（wrapper内完成）----
    import subprocess
    r = subprocess.run([sys.executable, os.path.join(GOLD, "backtest", "postprocess.py"),
                        "--outdir", OUT], capture_output=True, text=True)
    print(r.stdout.strip())
    if r.returncode != 0:
        raise SystemExit(f"postprocess failed: {r.stderr}")

    # ---- 先写 guard-manifest.json ----
    with open(os.path.join(OUT, "guard-manifest.json"), "w") as f:
        json.dump({
            "batch": "execution-guard-v1",
            "run_at": __import__("datetime").datetime.now().astimezone().isoformat(timespec="seconds"),
            "command": f"/opt/anaconda3/bin/python3 {os.path.join(HERE, 'run_guarded.py')}",
            "cwd": os.getcwd(),
            "python": sys.version.split()[0],
            "wrapper_code_sha256": {
                "run_guarded.py": sha(os.path.join(HERE, "run_guarded.py")),
                "guarded_runner.py": sha(os.path.join(HERE, "guarded_runner.py"))},
            "driver_loaded_from": RUN_REAL,
            "driver_sha256": sha(RUN_REAL),
            "injection": ("module-local: mod.GroupLedger <- bound GuardedGroupLedger "
                          "subclass with expected_roll_first_bar; global sys.modules untouched; "
                          "no file modified"),
            "expected_roll_first_bar": table,
            "lineage_note": ("本批为守卫版本的本次重放；此前已存在多次运行/重放，"
                             "不作历史上仅运行一次的暗示。out/manifest.json 的 single_run "
                             "已更正为 False。"),
        }, f, ensure_ascii=False, indent=1)
    print("guard-manifest.json written")

    # ---- 再统一计算全部输出清单/SHA（排除manifest自身，含guard-manifest），写manifest ----
    mp = os.path.join(OUT, "manifest.json")
    mf = json.load(open(mp))
    mf["single_run"] = False  # 前期已多次运行/重放；本批为守卫版本重放，不声称历史仅一次
    mf["replay_lineage"] = ("guarded replay (execution-guard-v1); earlier runs/replays exist; "
                            "run_at see guard-manifest.json")
    mf["wrapper"] = {
        "wrapper_command": f"/opt/anaconda3/bin/python3 {os.path.join(HERE, 'run_guarded.py')}",
        "wrapper_cwd": os.getcwd(),
        "guard_code_sha256": sha(os.path.join(HERE, "guarded_runner.py")),
        "wrapper_code_sha256": sha(os.path.join(HERE, "run_guarded.py")),
        "injection": ("module-local GroupLedger replacement in loaded run_real module; "
                      "global sys.modules untouched; no file modified")}
    mf["outputs"] = sorted(f for f in os.listdir(OUT) if f != "manifest.json")
    mf["outputs_sha256"] = {f: sha(os.path.join(OUT, f)) for f in mf["outputs"]}
    json.dump(mf, open(mp, "w"), ensure_ascii=False, indent=1)
    print("out/manifest.json written: single_run=False, wrapper fields, outputs+SHA (fresh)")


if __name__ == "__main__":
    main()
