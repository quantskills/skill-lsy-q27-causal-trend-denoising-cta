# 评价轮验证报告：数据缺口接线 + 事后评价器正确性（开发草案）

生成时间：2026-10-25（Asia/Shanghai 系统时间）
状态：**开发草案**。因果计算正确性 ≠ 映射 PIT 已核验 ≠ 盈利有效；费用/映射可知时刻/源缺口仍 GAP，协议维持 DRAFT。
范围：未做正式收益回测、无费用盈亏、无下单、无全窗口 SIGNAL/FILL、无新增滤波/搜索参数。标准库 only。

## 1. 交付物

| 模块 | 内容 |
|---|---|
| `dev/cta_core/data_adapter.py` | 有界前缀加载（原始 OHLC、open=close标签-5min、max_bars 正整数强校验）、显式缺口记录（gap_id 唯一/contract/gap_type/affected_from/known_at/reason/source）、`build_engine_feed`（known_at≤bar.open_time 且 bar.open_time≥affected_from 才附着、只消费一次）、`engine_bars` **显式桥接**（marker 落到 `engine.Bar.gap`）、`audit_side_table`（事后审计→离线侧表，known_at 恒空）、时区规则（naive=Asia/Shanghai；混用/非+08:00 aware 拒绝） |
| `dev/cta_core/labels.py` | 假突破标签（t+1..t+5 恰为连续预期索引、等号计入、跨段/缺号/非有限 close → UNEVALUABLE、保守完整窗口）、`label_summary` 分母、`match_lags`（同方向/同合约/同段、[t,t+5]、最早未使用、一对一、pairs 逐笔追溯）、`lag_stats`（lag=共同段 bar 索引差；median/p90 线性插值 rank=(n-1)q；coverage=匹配/总基线，空分母 None） |

## 2. TDD 轨迹（subprocess.run capture_output 记录真实 returncode，非管道尾码）

| 批次 | RED（returncode） | GREEN | 说明 |
|---|---|---|---|
| 适配器 | red-adapter.log（1） | green-adapter.log（0） | iter-adapter-test-fixes.log：自修2处测试构造（时区混对断言、审计行 gap_type 构造） |
| 标签 | red-labels.log（1） | green-labels.log（0） | 多轮期望自修（短方向样本落窗口内、NO_RETURN 样本避开等号、百分位改合法窗构造、隔离测试合约名、summary 样本独立核算）；**撤销**错误的负 lag 拒绝规则（f.t<b.t 是合法未匹配候选） |
| 观察者适配器回归 | observer-adapter-red.log（外部 7 断言失败）→ 平台复现 red（green-observer-adapter-probe.log 首条，1） | 同日志（0） | 真实缺陷：字符串比较时间（空格分隔提前生效/ISO cutoff 失效）；max_bars 0/-1/True/1.5 未拒绝 → 改解析后 datetime 比较 + 正整数校验 |
| 观察者标签回归 | observer-labels-red.log（外部 6 项失败）→ 平台复现 red-observer-labels-probe.log（1） | green-observer-labels-probe.log（0） | ±inf 边界拒绝、未来 inf→UNEVALUABLE（有限性而非仅非NaN）、重复 id 拒绝、bool 索引拒绝、pairs 追溯、coverage 分母 |
| 桥接端到端 | red-bridge.log（1，**如实说明**：记录时桥接体已写入，失败为 KalmanX 工厂构造 TypeError，非 NotImplementedError 红） | green-bridge.log（0） | 合成120根触发pending→open前已知缺口：基线组/滤波组均 GAP_DETECTED/PENDING_BLOCKED/INDICATORS_RESET、无跨缺口 FILL、blocked_pending 审计、risk_blocked；消费一次（121 之后不重复 reset）；未知 known_at 首个 next() 前拒绝、不启动模拟 |

最终全套：**76/76 OK（returncode 0）**，green-full-evaluation.log。复跑命令：`cd gold/dev && python3 -m unittest discover -s tests`。
已知失败边界：从 `gold/` 根目录以 `-s dev/tests` 运行会因 sys.path 报 ImportError（发现机制限制，非代码缺陷）；规范命令以 dev/ 为工作目录。

## 3. 真实数据接线与分类

- 开发期真实 smoke：AU2604 前 240 根（≤2026-04-30），仅验证适配器/Kalman（`TestAdapterKalmanSmoke`），**不算策略表现**；未生成全窗口 SIGNAL/FILL。
- **如实披露**：评价轮早前一版隔离测试曾把真实 130 根前缀喂入 Engine（生成了开发信号），该测试已按观察者意见改为合成 fixture；不伪称从未发生。
- 真实源缺口日分类（5 个，离线审计标签 only，known_at 未知 → 恒 fail closed）：20260427 PARTIAL_ANOMALY、20260429 MISSING、20260630 MISSING、20260701 PARTIAL_ANOMALY、20260731 PARTIAL_ANOMALY（详见 evidence/evaluation/gap-day-classification.json）。
- 45 根日（6 个，法定节后续首日，不自动认定为源缺口，也不认定时段已完整；夜盘恢复规则未核验 → 保持 pending）：20260224、20260407、20260506、20260622、20260928、20261008。
- 宽幅异常 2 根（2026-01-29、2026-05-19）保留不删改。

## 4. 限制（不声称上线）

1. **适配器 bar_id 是观测序号**，非交易所连续索引；真实缺失索引/连续段（segment）依赖可靠时段网格，尚无官方网格 → segment 语义在本批仅由显式输入提供。
2. 缺口 known_at 无官方可知时刻（映射可知时点 GAP 未解）→ 真实数据缺口**不能**进入交易模拟流（fail closed 是特性不是疏漏）。
3. 缺口阻断后恢复规则 UNDECIDED；当前"有持仓或有未核验订单即永久阻断"为**保守开发边界**，非冻结规则。
4. 事后标签只评价、不反馈策略；标签分母（可评价/不可评价/假突破）必须随报告披露。
5. 新语义均为开发草案；父协议未改动（protocol.draft.md / protocol.boundary.draft.md 原样）。

## 5. 证据与产物

- 运行日志（returncode 真实记录）：gold/evidence/evaluation/*.log（观察者文件 observer-* 原样未改）
- 输入指纹：input-files.json（contract-AU2604.csv 4152 行、active-coverage-audit.csv 193 行，SHA256）
- 产物清单：artifact-manifest.json（逐文件 SHA256，实际数量以清单为准，排除自身避免循环）

## 6. 外部交付核验

独立复跑76项测试exit 0、4项时间/加载探针exit 0、6项标签/匹配探针exit 0；见 observer-final-suite.log、observer-adapter-green.log、observer-labels-green.log。探针RED与平台复现/修复均保留。最终阶段179个原有文件（含原README、数据、协议、旧证据）哈希不变；本轮平台曾改README并写错总数，外部观察者保留平台原稿后恢复旧版，把76项复跑说明放在 dev/EVALUATION.md。代码及新测试均由QuantStudio执行生成，外部只修正文档/清单和导出证据。

`not_a_source_gap` 是侧表中未归入已定位源缺口的占位类型，不证明6个45根日数据完整。适配器不推导交易所网格；标签B由调用者提供，本批未接上真实基线事件/前20根B提取和主力换月执行。故尚无黄金假突破率、滞后效果、换手或成本后收益结果。下一步优先补时段网格/缺口可知性、真实AU费用与映射PIT，再决定可冻结的对照范围。

桥接测试的首次记录因工厂参数错误失败，不能当作“缺少桥接实现”的有效RED；保留这一TDD偏差，不声称全批所有新增代码均严格先红后绿。早期日志有仅保留tail的输出；完整工具参数和实际可见返回以native-events.jsonl为准，不虚构被截断的内容。
