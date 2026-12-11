# mixed-entry-exit-v1 复跑说明

## 环境（与运行一致）

- Python：Python 3.12.4（/opt/anaconda3/bin/python3）
- 平台：macOS-10.16-x86_64-i386-64bit
- 工作目录：`cta-causal-denoising/gold/mixed-entry-exit-v1/`
- 无联网、无安装、无子代理、无下单；仅用仓库冻结输入。

## 命令（依次执行，任一步失败即停）

```bash
cd gold/mixed-entry-exit-v1
set -euo pipefail
/opt/anaconda3/bin/python3 synthetic_checks.py            # 合成用例 39/39（先验证后回放）
/opt/anaconda3/bin/python3 run_mixed.py --outdir out      # 四组回放 + A/B 冻结对齐硬断言
/opt/anaconda3/bin/python3 observer_check.py              # 独立核验，期望 OVERALL PASS
```

## 输入（只读，运行前 SHA 快照：evidence/mixed-entry-exit-v1/pre-run-input-sha.json）

- configs/protocol.offline-frozen.md、configs/offline-machine.json
- data/supplement/merged-contract-bars-v1.csv（24,069 根六合约原始价）
- data/supplement/mapped-candidate-bars-v2.csv（20,916 根映射视图）
- data/main-contract-map.csv、data/supplement/au-exchange-fees-by-date.csv
- reports/calendar-vs-map.csv
- dev/cta_core/{rules,kalman,labels}.py、backtest/runner.py、backtest/run_real.py
- backtest/out/{trades,fills,signals,equity}.csv（A/B 对齐基准）

run_mixed.py 启动时 fail-closed 复核冻结 SHA 与输入 SHA 基准（evidence/backtest/
freeze-sha256.json、inputs-sha256-baseline.json），漂移即失败。

## 输出

gold/mixed-entry-exit-v1/out/ 共 11 个产物（manifest.json 含全部输入/输出 SHA、
命令与环境）；输出索引见 evidence/mixed-entry-exit-v1/output-index.csv。
