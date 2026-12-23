# 证据索引

以下路径均相对于交付目录。研究主线见[主报告](REPORT.md)。[全包 SHA-256](SHA256SUMS)覆盖本次实际交付文件。[复跑日志](REPLAY-VERIFICATION.log)记录独立副本的验证结果。

## QuantStudio 真实入口

- 会话 **`52639f2b-9026-4c01-8817-a77c8a62d6c3`**，标题「CTA因果去噪｜环境与数据盘点」。
- 2026 冻结主回测的实际输入、调用索引、原生事件和输出见原生导出说明（`gold/evidence/backtest/native-export-meta.json`，见 DATA_OMITTED.md）、调用索引（`gold/evidence/backtest/native-call-index.json`，见 DATA_OMITTED.md）、原生事件（`gold/evidence/backtest/native-events.jsonl`，见 DATA_OMITTED.md）和交付索引（`gold/evidence/backtest/delivery-index.csv`，见 DATA_OMITTED.md）。原生事件导出含 6 条用户输入和 103 次工具调用。
- 四组机制对照、2025 留出及后续回合见[原生会话摘录](platform-evidence/native-excerpt-716388-1078305.jsonl)和[摘录元数据](platform-evidence/native-excerpt-meta.json)。摘录包含 18 条用户输入、652 个工具调用及其结果块哈希、8 个回合的最后一条公开助手文本和结束事件。结果正文见下表对应的原始响应、运行日志和产物。原会话容器的 SHA-256 保存在摘录元数据，供平台侧复核。

## 输入和输出

| 证据 | 输入与执行记录 | 关键输出 |
|---|---|---|
| 冻结规则与因果性 | [协议](gold/configs/protocol.offline-frozen.md) · 冻结 SHA（`gold/evidence/backtest/freeze-sha256.json`，见 DATA_OMITTED.md） · 输入 SHA（`gold/evidence/backtest/inputs-sha256-baseline.json`，见 DATA_OMITTED.md） | [实现核验](gold/reports/implementation-validation.md) · [评估核验](gold/reports/evaluation-validation.md) |
| 2026 真实合约行情与费用 | 请求索引（`gold/evidence/requests.json`，见 DATA_OMITTED.md） · 数据清单（`gold/data/manifest.json`，见 DATA_OMITTED.md） · 补充来源清单（`gold/data/supplement/supplement-manifest.json`，见 DATA_OMITTED.md） | [完整性说明](gold/reports/data-completion.md) · 实际合约合并行情（`gold/data/supplement/merged-contract-bars-v1.csv`，见 DATA_OMITTED.md） · 冻结主力映射（`gold/data/main-contract-map.csv`，见 DATA_OMITTED.md） · 分日费率（`gold/data/supplement/au-exchange-fees-by-date.csv`，见 DATA_OMITTED.md） |
| 2026 冻结 A/B | [回放入口](gold/backtest/run_real.py) · 原生工具与文件索引（`gold/evidence/backtest/delivery-index.csv`，见 DATA_OMITTED.md） | [指标](gold/backtest/out/metrics.json) · 分段盯市结果（`gold/evidence/backtest/observer-segment-performance.csv`，见 DATA_OMITTED.md） · [共同事件](gold/backtest/out/common_events.csv) · [逐笔合成成交](gold/backtest/out/fills.csv) |
| 2026 四组机制对照 | 预运行输入哈希（`gold/evidence/mixed-entry-exit-v1/pre-run-input-sha.json`，见 DATA_OMITTED.md） · [回放入口](gold/mixed-entry-exit-v1/run_mixed.py) | [四组指标](gold/mixed-entry-exit-v1/out/metrics.json) · [事件匹配](gold/mixed-entry-exit-v1/out/common_events.csv) · 输出索引（`gold/evidence/mixed-entry-exit-v1/output-index.csv`，见 DATA_OMITTED.md） |
| 2025 历史留出 A/C | [冻结协议](gold/holdout-2025-v1/PROTOCOL-FREEZE-2025.md) · 171 份完整行情响应索引（`gold/evidence/holdout-2025-v1/manifest-min5m.csv`，见 DATA_OMITTED.md） · 费率证据（`gold/evidence/holdout-2025-v1/fee-evidence-2025.md`，见 DATA_OMITTED.md） · [完整性核验](gold/holdout-2025-v1/data-2025/integrity-report-2025.json) | [指标](gold/holdout-2025-v1/out-2025/metrics-2025.json) · [逐笔合成成交](gold/holdout-2025-v1/out-2025/fills.csv) · [哈希索引](gold/holdout-2025-v1/HASHES-2025.json) |
| 2026 差异归因和补充观察 | [交易归因](gold/reports/trade-attribution-v1.md) · 七日事后回放输入（`gold/evidence/posthoc-2026/manifest-posthoc.csv`，见 DATA_OMITTED.md） | [七日事后回放](gold/posthoc-2026/POSTHOC-REPORT.md) · 盘前映射观察补记（`gold/evidence/forward-au-v1/VERIFICATION.md`，见 DATA_OMITTED.md）。前瞻结果待补 |
| 模拟赛能力和等价回放 | [事前范围声明及连接状态](gold/reports/simulation-capability.md) · 能力核查索引（`gold/evidence/simulation-capability/delivery-index.csv`，见 DATA_OMITTED.md） · 模拟赛未连接取证（`gold/evidence/simulation-capability/ui-connection-blocker.txt`，见 DATA_OMITTED.md） | [关键执行场景](gold/reports/execution-scenarios.md) · [守卫修复报告](gold/reports/execution-guard-v1.md) · 守卫核验证据索引（`gold/evidence/execution-guard-v1/delivery-index.csv`，见 DATA_OMITTED.md） |

2025 的包内哈希索引统一相对于 `gold/`，按最后留存版本解析 7 处新旧路径冲突，核对后共 209 个路径。四组输出索引剔除自引用，并以当前存档内容校正修订日志哈希，共 30 项。[2025 历史索引原件](original-indexes/HASHES-2025.json)与[四组索引原件](original-indexes/mixed-entry-exit-output-index.csv)原样保存。冻结策略、行情、费率和既有结果沿用存档字节。

## 执行验收边界

1. **事前界定。** 2026-10-26 的[模拟赛能力核查第 3 节](gold/reports/simulation-capability.md#3-后续等价回放的事前范围声明本轮不跑)先声明等价范围。平台目录可选 AU，当时未连接比赛账户，具体月份和柜台能力待查。
2. **已验证。** 同合约下一可交易 bar 开盘及滑点记账、按交易日区分平今／平昨、换月先平后开、尾部待成交单独记录。原执行场景暴露了缺少新合约首根报价时旧账本静默保留仓位的问题。新增独立守卫针对声明范围阻断，原失败样例和修复证据均保存。详见[场景报告](gold/reports/execution-scenarios.md)和[守卫核验](gold/reports/execution-guard-v1.md)。
3. **待验。** AU 月份的柜台行情与可交易性、委托与成交编号、拒单和部分成交、实际手续费、保证金及结算。历史成交表是本地合成账本。等价范围能否满足平台验收，由负责人确认。
