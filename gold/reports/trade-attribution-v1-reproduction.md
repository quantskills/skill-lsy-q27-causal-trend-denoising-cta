# trade-attribution-v1 复跑说明（绝对路径，定稿）

```bash
#!/usr/bin/env bash
set -euo pipefail
PY=/opt/anaconda3/bin/python3
G=/Users/dmiwu/Documents/QuantSkills/cta-causal-denoising/gold
cd $G/trade-attribution-v1
$PY attribution.py --outdir out      # S1-S3（断言失败非零退出）
$PY events.py --outdir out           # S4-S5（同上，含图）
$PY synthetic_checks.py              # 手算合成检查（调用真实归因函数）
$PY $G/evidence/trade-attribution-v1/observer-path-check.py   # 独立路径验收（应PASS）
```
环境：Python 3.12.4（/opt/anaconda3）、matplotlib 3.8.4、macOS、Asia/Shanghai。
输入与源码：平台初始登记后扩充为19项，详见 `evidence/trade-attribution-v1/plan-and-inputs-sha.json`（包括10份原输出、runner.py、行情/费用及参考报告等）。该登记不等同完整运行依赖清单。
完整补充清单见 `evidence/trade-attribution-v1/observer-runtime-dependencies.json`：包含实际源码及 cta_core 的 __init__/labels/rules/kalman 等、两份可选观察者对照表；没有使用 run_real.py 重新生成策略交易。
observer-start.json 不覆盖；初稿留痕：*.first/v2/v3-pre-refactor/pre-final、
out.snapshot-first/、out.v2/、out.first/、报告 .initial.md、图 .initial.png。

最终独立验收：`evidence/trade-attribution-v1/observer-final-verification.json`；空目录复跑及逐文件比较：`observer-replay-verification.json`。
复跑的输入行情为代理映射下事后完整数据，不消除PIT、真实费用及柜台撮合限制。
