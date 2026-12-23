# baseline-only-attribution 复跑说明

环境：Python 3.12.4（/opt/anaconda3），macOS；仅标准库，无新增依赖、无网络。

```bash
set -euo pipefail
cd /Users/dmiwu/Documents/QuantSkills/cta-causal-denoising/gold/baseline-only-attribution
PY=/opt/anaconda3/bin/python3
$PY classify.py --outdir out                 # 主分析: 断言失败即非零退出
$PY synthetic_checks.py                      # 7 个手工合成案例
$PY observer_check.py                        # 独立核验 V1/V2/V3 + 临时目录重放
```

输入（只读，SHA 见 evidence/baseline-only-attribution/input-sha.json）：
- `../backtest/out/trades.csv`（冻结成交/持仓腿，含 6 条 ROLL 腿）
- 原 `gold/trade-attribution-v1/out/s3_bar_intervals.csv`（本地复跑生成）（S3 逐 bar 区间分类）
- `../trade-attribution-v1/out/s3_position_categories_by_segment.csv`（逐段核对基准）
- `../trade-attribution-v1/out/s4_event_chains_all.csv`（背景核对用）
- 本批脚本 classify.py / synthetic_checks.py / observer_check.py

预期输出（out/）：bo_interval_classification.csv（1,804 行逐相位分类）、
bo_class_summary_by_segment.csv、bo_class_summary_tests.csv（TOTAL = −37,680）、
bo_leg_summary.csv（293 条腿）、bo_sensitivity.csv、bo_top_cases.csv、bo_summary.json。
三命令退出码均为 0，observer_check 末尾打印 OVERALL PASS。
