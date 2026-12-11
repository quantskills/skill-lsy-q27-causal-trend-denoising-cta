# 实现核验报告 — 信号核心 + 因果性与成交/缺口语义正确性

生成时间：2026-10-25（系统时间）。外部交付观察者已核验并补正文件计数、输入索引和退出码边界；平台原稿见 `evidence/implementation/platform-originals/`，修订见 `observer-corrections.json`。性质：**开发/单元核验，不是正式收益回测**；未生成全窗口信号/收益/调参排名；未下单；协议仍 DRAFT（费用/PIT/数据缺口未闭合）。

**最终独立复跑：42/42 单元测试通过（exit 0）＋4/4 边界回归通过（exit 0）。** 真实行情仅核验开发期 AU2604 的前240根；未运行正式收益回测。准确输出见 `observer-final-suite.log` 与 `observer-regression-green.log`。

## 1. 代码来源声明
项目内**无可复用既有 CTA 代码**（仅 `gold/scripts/prep_data.py` 数据整理脚本）。本轮为**新建可复用信号核心** `gold/dev/`，未接入、未声称接入任何生产 CTA 管线。

## 2. 交付物
- 代码：`gold/dev/cta_core/{kalman,rules,engine}.py`（标准库 Python，3 模块）；测试 `gold/dev/tests/`（7 文件）；`gold/dev/README.md`。
- 证据：`gold/evidence/implementation/` — RED/GREEN/迭代日志（含真实退出码与时间戳）、`smoke-input-meta.json`、`run-manifest.json`（逐文件 SHA256，不含自身；完整条目数以清单为准）。

## 3. TDD 过程（真实 red/green，保留失败迭代）
| 批次 | RED（实际失败；退出码边界见下文） | GREEN | 迭代记录 |
|---|---|---|---|
| 1 Kalman | red-batch1-kalman.log（4 errors） | green-batch1-kalman.log（4/4） | iter-batch1-handconstant-fix.log：手算常数笔误（m3 应为 34451/341），Fraction 独立 oracle 复核实现无误后修正常数，未改递推 |
| 2 规则 | red-batch2-rules.log（13 errors） | green-batch2-rules.log（13/13） | iter-batch2-test-construction / expectation-fix2 / equivalence-review：三处均为测试构造/期望错误（warmup 计数、SMA 门构造、无效自比较），实现未因错测试改动；按审阅换成有判别力的 120 根 SMA 窗口成员测试 |
| 3 引擎 | red-batch3-engine.log（13 errors；EXIT=0为管道状态，未正确捕获runner退出码） | green-batch3-engine.log（6+7/13） | iter-batch3-nextbar-fill.log：合法休市用例漏喂后继根，修正 |
| 4 真实数据 smoke | —（一次通过） | green-batch4-smoke.log（4/4） | — |
| 5 审阅修正（风险阻断/时间语义） | red-batch5-review.log（riskblock failures=1,errors=1；time failures=3；日志尾 EXIT=0 系管道 tail 退出码，ERRATA 已补记真实 exit 1） | green-batch5-review.log | risk_blocked 原只赋值未执行：补红测（跨缺口持仓重预热后被新行情打穿、flat pending 须转 blocked_pending 审计）；open/close 时间未校验：补红测（open<上根 close 拒绝且不改状态、open>=close 拒绝、相等边界允许、bar_id+2 无缺口标记拒绝且 pending 保留）；旧 fixture 的 t/x/y 非法时间全部改可解析 ISO |
| 4b smoke 审阅修正 | —（测试强化） | green-batch4b-smoke-review.log | load_prefix 改为读满 240 根立即 break（原读完整个 dev 期再切）；未来扰动改为完整 240 根原/扰动序列分别送入，断言 [:210] 相同且尾段确有改变；初版 green-batch4-smoke.log 保留（审阅前通过但断言不足） |
| 终跑 v1 | — | green-final-full-suite.log（34/34，exit 0） | 审阅前基线，保留 |
| 6 观察者回归（pending风险阻断） | observer-regression-iteration1.log（观察者独立复跑 3/4）+ red-batch6-pending-riskblock.log（1 failure，exit 1） | green-batch6-pending-riskblock.log（**42/42，exit 0**；观察者探针 4/4 OK） | gap 阻断条件最小改为 `position!=FLAT or blocked_pending 非空`：flat+pending 跨缺口也进入显式阻断，130根预热+新突破+后继open仍无SIGNAL/FILL；本轮不实现恢复。该策略是**保守开发边界**，不冒充最终冻结规则 |
| 终跑 v2 | — | green-final-full-suite-v2.log（41/41，exit 0） | 审阅修正后基线，保留 |
| 终跑 v3 | — | green-batch6-pending-riskblock.log 全量段（**42/42，exit 0**） | 最终通过数 |

原始日志时间戳为对应命令输出；准确的平台工具调用起点另见 `native-call-index.json`。早期批次3与5存在管道末端退出码误记：保留原始日志，不把EXIT=0解释为测试成功。观察者从原生seq178492提取初始引擎壳及两份测试，在隔离目录复跑，两个runner均实测exit 1（`observer-red-batch3-replay.log`，是本次补核，不能冒充历史平台执行）。风险/时序4项独立回归先实测exit 1（`observer-regression-red.log`），修复后exit 0（`observer-regression-green.log`）。最终全套独立复跑42项exit 0（`observer-final-suite.log`）。`run-manifest.json` 的 `compiled_at` 为编制时间，不冒充调用时间。

## 4. 语义核验结论（覆盖项）
1. **Kalman**：手算前 3 根（100,102,101）与 Fraction 严格推导一致（m2=2122/21, p2=11/21, m3=34451/341, p3=131/341）；首根只初始化；常数序列收敛且 p 单调；前缀一致；未来扰动不改变过去；逐根=batch；每实例独立状态。
2. **共用规则**：多/空严格突破（等于边界不触发）；通道/退出窗口不含当前根、SMA 含当前根且比较为价格水平（spike 在窗口内/外有判别性）；120 根前无信号、第 120 根可触发；参数保持 20/60/10/120。
3. **两组同一性**：同一 `evaluate`/引擎；identity 输入与基线结果完全一致；实验组仅替换 X 来源（`BaselineX`/`KalmanX`）。
4. **成交时序**：信号在本根收盘确认、**下一根原始开盘价**成交（fill 价=raw open）；同根成交拒绝（后继 bar_id 校验）；下一根 open_time 可等于上根 close_time 但必须是后继；末根信号保留 pending 无虚构成交；多/空退出、退出根不反手、持仓不加仓；持仓仅来自模拟成交事件。
5. **缺口与合约隔离**：合法午休/夜盘/周末（无显式标记、时间顺序正确）不触发 reset；显式 complete/partial 缺口统一处理——指标清空并从该合约新数据重新计 120 根预热、持仓保留不清零、pending 转入 `blocked_pending` 永久审计对象且不自动成交、已有仓位进入显式风险阻断且**预热完成不解除**（阻断期指标照常预热但不出新信号/成交，红测验证退出触发价打不穿）；新合约独立状态、Kalman 状态不继承、禁止跨合约 pending 成交。
5b. **时间与后继校验**：open/close 必须可解析 ISO 且 open<close；open 早于上根 close 拒绝且不改状态；相邻根 open_time==上根 close_time 允许；无缺口标记时 bar_id 必须严格 +1（+2 拒绝且 pending 保留）；已测试的时间/后继错误拒绝后保留既有合约计数、待执行及仓位状态；这不构成任意非法输入的完整schema校验保证。
6. **真实数据 smoke**：AU2604.SHF 前缀 240 根（2026-01-08 21:05 ~ 2026-01-12 22:30，截止 ≤2026-04-30，输入 SHA `a4b32e3b…9aff1`，读到 240 根即停）——前缀一致；完整 240 根原序列 vs 完整 240 根扰动序列（尾段 30 根，仅内存副本）：[:210] 输出完全相同且扰动尾段输出确有改变；逐根=batch；落盘数据未被修改。

## 5. 未覆盖/明确不在本轮
- 换月执行（仅验证状态隔离与禁止跨合约成交；计划换月与普通信号区分未实现）。
- 盈亏/费用/收益、假突破标签对账（标签定义在协议，评估属后续）、全窗口信号。
- 缺口标记的真实来源接线（本轮为显式 API；把 active 审计的缺口/部分日状态接入引擎属后续工作）。
- 真实行情缺口日的端到端持仓阻断演示（需全窗口数据，超出本轮范围）。

## 6. 边界与免责
- **因果计算正确性 ≠ 映射 PIT 已核验 ≠ 盈利有效**：映射可知时点仍 GAP（供应商页三次失败、方法文档无发布时间），费用与赛事收费 GAP，源缺口未补；任何后续收益输出在硬条件闭合前仅限"开发/单元核验"范围并带不可核验披露。
- 协议歧义按用户已明确语义开发（SMA 水平比较、先退不反手、缺口两组统一处理），未修改父草案；README 与 `engine.py` 文档串注明了语义来源。
- 外部观察者审阅已逐条落实（Fraction 独立预期、判别性 SMA 用例、删除无效自比较、risk_blocked 执行化、时间/后继校验、smoke 读入边界与扰动全序列执行），均未为错测试改正确规则；初版通过但审阅不足的日志（green-batch4-smoke.log、green-final-full-suite.log）原样保留。

## 7. 原生输入与独立核验索引

本轮6条实际输入与46次工具调用来自同一QuantStudio会话，逐字输入、调用起点和输出见 `evidence/implementation/native-events.jsonl`、`native-call-index.json` 和 `native-export-meta.json`；未导出推理或系统上下文。观察者复跑与平台调用分别标注，不能混记。上一阶段61个数据/清单/协议文件哈希未变。42项通过仅说明当前测试覆盖范围内的计算/语义正确性；不证明盈利、真实成交、历史映射PIT或完整数据有效。
