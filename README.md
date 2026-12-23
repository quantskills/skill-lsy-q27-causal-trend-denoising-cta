<!-- LIANGSHUYUAN:BADGE:START -->
<div align="center">

[![量枢院](https://img.shields.io/static/v1?label=%E9%87%8F%E6%9E%A2%E9%99%A2&message=Quant+Pivot+Academy&color=0f172a&style=for-the-badge)](https://lsy.quant789.com/)
[![期次](https://img.shields.io/static/v1?label=%E6%9C%9F%E6%AC%A1&message=%E9%87%8F%E6%9E%A2%E9%99%A2%E5%9B%9B%E6%9C%9F&color=0e6ba8&style=for-the-badge)](https://github.com/quantskills/LiangShuYuan)
[![成员](https://img.shields.io/static/v1?label=%E9%87%8F%E6%9E%A2%E9%99%A2%E6%88%90%E5%91%98&message=%E7%86%8A%E5%87%BA%E6%9D%A5%E6%B2%A1&color=d97706&style=for-the-badge)](https://lsy.quant789.com/honors)

**🏛️ 量枢院（Quant Pivot Academy）共创成果** · **量枢院四期（2026年11月）** · 编号 `LSY04-Q27` · 作者：**熊出来没**

量枢院是 PandaAI 生态中的 AI 量化研究共建社区 · [🏛️ 量枢院官网](https://lsy.quant789.com/) · [🏆 公开荣誉榜](https://lsy.quant789.com/honors) · [📚 全部往期成果](https://github.com/quantskills/LiangShuYuan) · [🌐 三平台策略展厅](https://quantskills.github.io/LiangShuYuan/)

</div>

---
<!-- LIANGSHUYUAN:BADGE:END -->

简体中文 | [English](README.en.md)

# QuantStudio · AU CTA 因果趋势去噪

交付状态为**送审稿**。历史研究和有界离线执行复跑已留证。模拟赛柜台回执、DeepSeek Flash 原始评审输出及选题受理回执待补。

| 从这里开始 | 内容 |
|---|---|
| [成果说明](成果说明.md) | 送审摘要、关键结果、研究决策和验收边界 |
| [主报告](REPORT.md) | 冻结规则、假突破、滞后、换手、成本后收益、跨时段结果和决策 |
| [证据索引](EVIDENCE-INDEX.md) | 平台输入输出、真实行情与费率、回放边界、各实验的可核对文件 |
| [评审材料](REVIEW.md) | 待补回执、DeepSeek Flash 评审输入稿和评分口径 |
| [独立复跑日志](REPLAY-VERIFICATION.log) | 本交付副本的实际验证命令和结果 |
| [全包 SHA-256](SHA256SUMS) | 相对于此 README 所在目录的交付文件清单 |

## 环境与运行

已验证环境为 macOS、Python 3.12.4，回放代码使用 Python 标准库，交易日与自然日按 Asia/Shanghai 解释。复跑读取项目内的固定行情、日历、主力映射和费率快照。原研究由 QuantStudio 会话 `52639f2b-9026-4c01-8817-a77c8a62d6c3` 触发并保存原生记录。此处命令供评审者在本地复核。也可在 QuantStudio 中将此文件夹设为工作目录，再让平台运行相同命令并保存新的输入输出。

从此 README 所在目录运行 `shasum -a 256 -c SHA256SUMS` 可核验完整包。以下 Bash 命令也从该目录执行。默认 `python3`，如它指向其他版本，可先执行 `export PYTHON=/path/to/python3.12`。命令把项目复制到一个新的临时目录，复跑产物和日志可在打印的路径查看。

<!-- BEGIN REPLAY -->
```bash
set -euo pipefail
PACKAGE="$(pwd -P)"
PYTHON="${PYTHON:-python3}"
"$PYTHON" --version
unset PYTHONOPTIMIZE
export PYTHONDONTWRITEBYTECODE=1
WORK="$(mktemp -d "${TMPDIR:-/tmp}/au-cta-replay.XXXXXX")"
printf '复跑副本：%s\n' "$WORK"
cp -R "$PACKAGE/gold" "$WORK/gold"
GOLD="$WORK/gold"

# 移开副本里的参考结果，确认固定输出目录由本次复跑创建。
mv "$GOLD/execution-guard-v1/out" "$WORK/reference-guard"
mv "$GOLD/mixed-entry-exit-v1/out" "$WORK/reference-mixed"
mv "$GOLD/holdout-2025-v1/out-2025" "$WORK/reference-2025"

(cd "$GOLD/dev" && "$PYTHON" -m unittest discover -s tests -q)
(cd "$GOLD/backtest" && "$PYTHON" -m unittest discover -s tests -q)
"$PYTHON" "$GOLD/backtest/run_real.py" --outdir "$WORK/baseline"
"$PYTHON" "$GOLD/backtest/postprocess.py" --outdir "$WORK/baseline"
(cd "$GOLD/execution-guard-v1" && "$PYTHON" -m unittest test_guarded_runner -q && "$PYTHON" run_guarded.py)
(cd "$GOLD/mixed-entry-exit-v1" && "$PYTHON" synthetic_checks.py && "$PYTHON" run_mixed.py && "$PYTHON" observer_check.py)
(cd "$GOLD/holdout-2025-v1" && "$PYTHON" check_integrity_2025.py && "$PYTHON" run_holdout_2025.py --selftest-2026 && "$PYTHON" run_holdout_2025.py && "$PYTHON" metrics_2025.py)

"$PYTHON" - "$PACKAGE" "$WORK" <<'PY'
import json
import sys
from pathlib import Path

package, work = map(Path, sys.argv[1:])
frozen = package / "gold"
replay = work / "gold"
baseline_files = (
    "signals.csv", "fills.csv", "trades.csv", "equity.csv", "labels.csv",
    "matches.csv", "metrics.json", "pairs.csv", "common_events.csv", "events.csv",
    "segment_metrics.csv", "matches_overall.csv",
)
holdout_files = (
    "trades.csv", "fills.csv", "signals.csv", "equity.csv", "events.csv",
    "summary.json", "checks.json", "metrics-2025.json",
)
comparisons = (
    ("2026 A/B", frozen / "backtest/out", work / "baseline", baseline_files),
    ("2026 guard", frozen / "backtest/out", replay / "execution-guard-v1/out", baseline_files),
    ("2026 A/B/C/D", frozen / "mixed-entry-exit-v1/out", replay / "mixed-entry-exit-v1/out",
     sorted(p.name for p in (frozen / "mixed-entry-exit-v1/out").iterdir() if p.name != "manifest.json")),
    ("2025 A/C", frozen / "holdout-2025-v1/out-2025", replay / "holdout-2025-v1/out-2025", holdout_files),
)
for label, expected, actual, names in comparisons:
    different = [name for name in names if (expected / name).read_bytes() != (actual / name).read_bytes()]
    if different:
        sys.exit(f"{label} differs: {different}")
    print(f"{label}: {len(names)} files byte-identical")

checks = json.loads((replay / "holdout-2025-v1/data-2025/integrity-report-2025.json").read_text())
if checks["status"] != "PASS":
    sys.exit("2025 data integrity report did not pass")
print("Replay verification PASS")
PY
```
<!-- END REPLAY -->

运行输出依次位于临时副本的 `baseline/`、`gold/execution-guard-v1/out/`、`gold/mixed-entry-exit-v1/out/`、`gold/holdout-2025-v1/out-2025/`。逐笔输出、权益和确定性统计做字节比对。运行实例中的时间、绝对路径和平台字段会变化。2025 的 `quarterly-summary.json` 为保存的分季汇总快照，可从重新生成的 `metrics-2025.json` 核对。

## 使用和失败边界

- 适用于包内冻结 AU 合约、样本和成本口径。发现哈希漂移、时间网格缺口、合约或日期对不上、费率缺失或换月所需首根报价缺失，应停在校验阶段核对输入。缺行情守卫覆盖固定 2026 回放中的换月首报价。新窗口需要自己的日历、报价、映射留证和测试。
- 历史合约选择使用上一交易日的供应商主力行作为代理。发布与修订时间缺失。行情采用收盘信号、下一可交易 bar 原始开盘价加滑点的离线成交模型。由此得到的是固定假设下的研究结果。
- 本工作流涵盖等价历史回放。柜台受理、成交、保证金、拒单或部分成交、实际扣费仍待模拟赛核验。范围及先后顺序见[证据索引](EVIDENCE-INDEX.md)。
- 请用[主报告](REPORT.md)作为正文。包内 `gold/` 的历史报告、失败日志和早期草稿保留各自阶段的结论与修订轨迹。

## 风险边界、社区声明与开源协议

- **数据来源**：SHFE AU specific-contract 5-minute/1-minute futures prices and exchange fee schedules from PandaData (large raw caches omitted per `DATA_OMITTED.md`).
- **核心假设**：Causal filter calculations use only observations at or before each bar close; contract rolls follow the archived dominant-contract mapping.
- **关键参数**：5-minute bar interval, frozen breakout lookbacks, causal denoising filter cutoffs, AU exchange fee tables, and 2025/2026 split windows.
- **适用限制**：Empirical scope is limited to SHFE gold (AU) at 5-minute resolution under frozen parameters; prospective live execution receipts remain pending.
- **风险边界**：Intraday futures CTA strategies incur slippage, overnight gap risk, and leverage exposure; this study is strictly for research and methodology review.
- **非投资建议声明**：本仓库内容仅用于量化研究与教育学习，**不构成任何投资建议**、交易要约或收益承诺；历史回测与样本研究不代表未来表现。
- **社区项目状态**：本项目由量枢院（PandaAI 生态下的 AI 量化研究共创社区，非 QuantSkills 下属机构）成员 **熊出来没** 共创贡献，属于 QuantSkills 社区项目（Community Project），未宣称获得 QuantSkills 官方认证或背书。
- **开源协议**：本项目采用 [GNU GPL-3.0-only](LICENSE) 开源协议。
