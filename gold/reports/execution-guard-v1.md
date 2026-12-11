# 缺行情守卫补齐与全窗复跑报告（execution-guard-v1，2026-10-26）

平台原稿及平台最终运行元数据保留于 `evidence/execution-guard-v1/platform-originals/`；本版补充独立复跑与使用边界。**新增离线守卫已修复本次缺行情失败；原冻结账本的缺陷样例仍按原样保留。**

**用户已授权的最小方案**：新增完整输入回放前置守卫，复用冻结 GroupLedger（前置子类，
不修改/复制旧账本）。原账本/信号/数据/旧输出/失败证据保持原样；未新增滤波算法、未按
收益调参。旧1131文件基准 observer-start.json 未覆盖。本轮全程未联网/安装/登录/凭据/
下单/盯盘/子代理。

## 1. 设计与选择（design-and-plan.md）
比较"修改旧账本 / 复制账本 / 前置子类"后落实第三种：GuardedGroupLedger(GroupLedger)
在 super().run() 之前对 roll_plan 全部生效日做完整预检，本轮声明的缺失或冲突抛 ValueError
（报价检查含生效td、合约、预期首bar收盘标签、原因；缺少预期配置时列明配置/交易日），不生成 signal/fill、不 reset、不变更账本。
预期首bar表由调用方显式提供（{td: {old,new}}），从冻结 calendar 前驱 +
grid_audit.expected_for 计算（expected-roll-first-bar.json），禁止从行情首行反推；
旧/新标签 parse 后必须相同，且该合约在该交易日不得有比应到时刻更早的 bar。
范围：仅完整输入回放前置验证，不声称在线流式风控或柜台验证。

## 2. RED/GREEN 证据（真实日志，无 expectedFailure/跳过）
- 需求RED：`red-old-class.log` — 旧class相同fixture静默返回、旧仓残留（断言失败非导入错）；
  与观察者权威探针 observer-missing-new-probe.json 一致。
- 实现前日志：`red-guard-pre-impl.log` 仅记录守卫模块尚未存在时的**导入错误**
  （且其 PRE_EXIT=0 是 grep 管道尾状态，非有效行为RED），不构成需求RED，保留原样仅作过程留痕。
  本批真实有效的需求RED是 `red-old-class.log` 的 AssertionError（旧class静默不拒绝）。
- 首轮GREEN失败留痕：`green-guard.first.log`（__init__ 默认params破坏原RuleParams默认值 +
  夹具缺旧报价等），修复后 `green-guard.log` **26/26 OK**（含9场景适配副本；实际用例以test_guarded_runner中的26个方法为准）。
- 旧class下原失败仍保留（本批未改旧class），新class下 `test_missing_new_first_bar_now_fail_closed` 转绿。

## 3. 守卫扩展用例（26项中14项拒绝类）
未给预期表/缺td/缺新首bar/有后续bar但不许延后/双缺/trading_date错/首时刻重复/
open非数值/NaN/<=0/旧首bar缺/旧新标签不一致/应到时刻前存在更早bar —— 均 ValueError 且
报价错误信息含 td/合约/预期时刻/原因，预期表缺失时列明配置缺口；正常数据、HH:MM 与 HH:MM:SS 同刻、空 roll_plan 原行为均接受；
失败时账本保持构造后状态（无任何记录）；观察者另验证“已有成功运行后再给坏输入”，旧状态与结果也不会被清空。

## 4. 全窗复跑与一致性
- `run_guarded.py`：importlib 加载原 backtest/run_real.py 为独立模块，仅**模块局部**替换
  GroupLedger 引用（绑定预期表的子类）+ --outdir 指向本批 out，调用原 main()；原冻结SHA/
  192日网格差集/OHLC对账/费覆盖检查全部保留；未替换全局 sys.modules，未改任何旧文件。
- 4成本情景×2组 exit 0；postprocess --outdir 生成 segment_metrics/matches_overall。
- **12个确定性输出与 backtest/out 逐文件字节一致（IDENTICAL=12/12）**；
  manifest 运行时间/路径/版本仅作语义核对，未伪造字节一致；guard-manifest.json 记录
  wrapper/guard 代码SHA、真实 command/cwd/time、依赖路径与注入方式，并说明 single_run
  语义（本批为守卫版本的本次重放，此前多次运行/重放；不作历史仅运行一次的暗示；
  空out首跑 guarded-replay-runA.log 与已有out重跑 guarded-replay-runB.log 均验证
  12数据与旧out全同、manifest登记哈希与磁盘一致，含guard-manifest先写后算的完整索引）。
- 关键结论不变：baseline 净 +33,470 / filtered 净 +44,030；test1–3 合计 filtered 落后
  基线 −23,930——**"暂不替换基线"维持**。

## 4b. 对抗验收与manifest证据修正
- 观察者对抗20例（observer-challenge-guard.py 可复跑）：首跑16/4 FAIL（open=None抛
  TypeError、更早bar被接受、新旧时刻不一致被接受等，留存 observer-challenge-first-run.log
  /observer-guard-challenges.first.json 不可覆盖）；守卫修订后复跑 **20/20 PASS**
  （observer-challenge-rerun.log）——open异常统一归一为规范ValueError、同td最早bar检查
  覆盖旧/新两合约、old/new应到时刻parse后一致才放行。
- manifest证据：新out的manifest.json `single_run` 已更正为 **False**（前期多次运行/重放），
  记录wrapper实际命令/guard代码SHA/注入方式；postprocess在wrapper内完成后统一更新输出
  清单与SHA（13项，元数据不与12确定性结果混比）；旧backtest/out的manifest未动。
- constructor：`*args, expected_roll_first_bar=None, **kwargs` 全透传，保留原
  params/kalman_cls默认能力；run_guarded的类级table绑定保留（None不覆盖类属性）。

## 5. 回归
旧76测试与合成25测试在本批守卫改动后复跑：均 OK（regression-old76.log /
regression-synth25.log，固定正确 cwd）。冻结23输入SHA零漂移（frozen-inputs-sha.json）。

## 6. 限制（不变）
本次仅补离线前置守卫；本轮未进行比赛账户连接或柜台核验；映射PIT/known_at/实际扣费限制
仍在；不能宣称整体执行验收或上线通过。守卫防的是"输入不完整时静默错回放"，不防
"数据本身被篡改"（入口SHA/网格检查负责）。

## 7. 独立验收与原生输入输出

- 原生会话52639f2b-9026-4c01-8817-a77c8a62d6c3，本批seq559463..588265，4条真实平台输入、31次Bash调用，最后事件turn/end。原始输入、每次调用及其真实输出分别见actual-input-*.txt、native-call-index.json、native-tool-results/、native-events.jsonl（不含推理流）。
- 观察者直接运行独立20例对抗检查最终20PASS/0FAIL，保留首次16PASS/4FAIL证据；验证首次报价缺失/仅缺首根/更早异常bar/无效价/错误交易日/重复、预期表缺失或冲突、已有状态保留及默认参数兼容。没有修改原账本来改变原研究结果。
- 观察者在新临时目录重建最小项目，26项新测试全部通过；旧缺陷对照仍为1项真实AssertionError。空out首次运行和已有out重放两次均成功，12个数据文件每次均同时与平台新out及原backtest/out逐字节一致；manifest输出清单与磁盘集合一致，全部登记SHA有效，guard/driver代码SHA、实际cwd和冻结输入语义均一致。见observer-isolated-replay.json。
- 首次隔离验收因macOS /var与/private/var路径别名的字面比较失败，仅修正观察者校验为resolve后比较，原失败记录保留；说明中包含旧76/25测试及12参考输出，隔离包还需包含这些依赖，遗漏后已补齐并保留两次打包失败记录；运行程序未因此修改。此前guard-manifest先后写序造成的真实哈希失败也已保留，当前顺序经空目录和重放独立验证。
- 旧1131文件哈希、冻结参数/核心/数据/历史输出保持不变。交付索引delivery-index.csv同时包含新入口、测试、12数据输出、运行元数据、真实RED/GREEN、失败迭代、报告和原生I/O。

**本次改变的决策**：新入口可以继续用于受限离线研究回放，遇到换月应到报价缺失会在账本开始前拒绝整次回放。若继续使用原backtest/run_real.py或裸runner.GroupLedger，不会自动继承新增守卫；应明确改用execution-guard-v1/run_guarded.py。

正常样本结果未变，不能把这项修复解读为滤波收益改善。维持“暂不替换基线”；在线行情持续中断处理、柜台接受/撮合/部分成交/回执幂等、实际费和保证金仍未验证；PIT/known_at缺口未补造。
