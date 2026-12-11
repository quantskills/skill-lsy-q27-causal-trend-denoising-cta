# 关键执行场景核验报告（第2步，2026-10-26）

平台原稿保留于 `evidence/execution-scenarios/platform-originals/`；本版由观察者按原始证据校正措辞并补充独立核验。**执行验收仍为FAIL，本步核验已完成。**

**本轮边界**：观察者真实UI复核比赛页仍未连接（`ui-before.txt/jpg`），按预声明执行受限离线
场景核验。未登录/授权/读凭据或私有账户、未安装、未联网、未新建比赛会话、未下单/撤单/
盯盘/自动交易、未用子代理、未改冻结策略/参数/数据/历史输出/旧runner。**合成fills不等于
真实柜台回执**。旧1043文件基准见 observer-start.json（未覆盖）。

## 1. 结果总览

| 场景 | 结果 | 证据 |
|---|---|---|
| S1 下一可交易bar开盘 | PASS（6项） | audit-results.json；观察者独立join审计PASS（2833信号→2832 fills，88例signal→fill标签间隔>5min，observer-signal-fill-join.csv） |
| S2 夜盘/trading_date语义 | PASS（3项）+ 合成2例 | audit s2_examples；合成同td跨午夜平今0元、跨td相邻自然日平昨20元(按fill日冻表档) |
| S3 真实冻表费用 | PASS（5项） | 逐fill 2844笔=冻表(交易日,合约,开/平今/平昨)；平今0/平昨>0/档位变化均存在；两组Σ(gross−fee−slip)=Σnet=metrics（fee 16030/14270，slip 30480/26400，net 33470/44030，与旧输出不变） |
| S4 换月 | PASS（8项）+ **FAIL（1项已知缺陷）** | 真实：3迁移×2腿、先平后开、取消0如实、entry交易日重置逐笔匹配；合成：旧pending先取消、缺旧报价fail-closed、新合约状态隔离 |
| S5 未成交与尾部 | PASS（2项）+ NOT_VERIFIED | baseline末1条ENTER_SHORT pending未成交、filtered 0、无虚构fill；两组尾部flat、平仓费预留0 |

审计合计 PASS=24 FAIL=1 NOT_VERIFIED=1（audit-run.log）。合成套件 8 PASS / 1 FAIL
（synth-scenarios-run.log）。各轮初稿与RED日志均留存（*.initial.*）。

## 2. S1 要点（零延迟理想化明示）

- 每笔SIGNAL fill 与同合约**下一未使用信号**1:1有序匹配（signal收盘<=fill bar开盘标签；
  bar口径下恰为fill所在bar的前一根映射bar）；fill bar与signal bar之间同合约无中间映射bar。
- 成交价=raw_open±1tick：买方向=OPEN且direction 1 或 CLOSE且direction −1（direction是持仓
  方向，不是订单买卖方向）；**信号价/滤波价未替代raw_open**（合成例信号收盘101、fill bar
  raw_open 103、买价103.02）；raw_open逐笔与候选映射bar开盘价一致。
- 滑点20元/腿逐笔记录一次；net=gross−fee−slip。
- **休市间隔不按自然5分钟硬判**：88例signal→fill标签间隔>5min（含午休、盘间休息、夜盘结束至日盘及日盘至夜盘），
  语义为"下一可交易bar"而非时间等距。账本按同边界零延迟设定运行（假设fill在下一bar开盘、
  无排队/延迟）；这里只证明设定与输出一致，**不证明该假设在柜台成立**，柜台行为NOT_VERIFIED。

## 3. S2 历史回测样本（audit-results.json s2_examples）

这些记录来自真实合约行情上的离线回测，均为合成成交，不是柜台成交回执。

- 同交易日跨午夜平今：entry bar 自然日晚盘、exit bar 自然日已过午夜，entry/exit
  trading_date 相同 → close_today 费0。
- 跨交易日平昨：exit bar 为次一交易日夜盘首根，自然日与entry相邻（甚至同日傍晚）但
  trading_date 不同 → close_yesterday 按 **fill交易日**冻表档计费。
- 全部交易日取自冻结日历（calendar-vs-map.csv），未猜交易日。

## 4. S3 费用口径

- 逐fill按(交易日, 合约去后缀, 开/平今/平昨)查冻表 au-exchange-fees-by-date.csv，
  0/10/20元及档位变化（如 AU 系列在 20260202 前后 10→20）全部吻合；
  **1.5倍仅作为历史成本敏感度情景，不能当作该历史窗口的赛事实际收费**。本表为事后获取的交易所历史参考费，尚非账户实际扣费回执。
- 两组合计 fee 16030/14270、slip 30480/26400、net 33470/44030 与冻结输出逐分一致。

## 5. S4 换月与已知缺陷（如实FAIL）

- 真实数据：5个映射生效日、3次有持仓迁移（0114/0720/0914），双腿同刻、先平后开，
  双腿交易日=各自生效日，新开腿entry交易日逐笔=对应roll生效日（重置）；取消pending=0
  如实记录；各合约首笔交易>=生效日（当天可无信号）。
- 合成：旧pending在换月时刻先取消（取消记录datetime=换月时刻、信号源=旧信号bar）、
  旧SIGNAL平仓不执行、缺旧报价 `ValueError: roll fail: old contract ... lacks open`
  fail-closed、新合约序列隔离（A全程200空仓，B按自身100→101突破成交）。
- **FAIL（需求未满足，观察者权威探针 observer-missing-new-probe.json）**：新合约在生效日
  完全没有bar时，冻结GroupLedger.run() 静默返回、旧仓残留（pos=1），未fail-closed。
  分层说明：run_real 入口层的192日网格真实差集+OHLC对账会拒绝"映射合约整日无bar"的
  输入；本轮固定数据完整、原输出未改，本探针不据此推翻已有离线PnL数值；**裸GroupLedger不能直接当在线adapter**，需入口层守卫或修正。
  本轮按授权不改旧runner；合成套件中该例保持真实FAIL（未用expectedFailure转绿）。

## 6. S5 未成交与能力边界

- 真实：baseline 最后1条 ENTER_SHORT（2026-10-23 15:00收盘）无下一bar → pending_final=1
  审计保留、无虚构fill；filtered 0；两组最终持仓0，尾部flat、盯市平仓费预留0。
- NOT_VERIFIED：拒单/部分成交/超时/未知回执/重试幂等不在GroupLedger能力内
  （理想化满额1手成交模型），未伪造柜台ID或状态机冒充集成验证。

## 7. 结论：哪些离线执行假设成立、哪些需限制

输出与离线设定一致（本批证据）：假设下一可交易bar开盘成交且价格=raw±1tick；trading_date（非自然日）决定
平今/平昨与费率取值；冻表费用逐笔记账、gross−fee−slip=net；换月先平后开双腿、pending
优先取消、缺旧报价fail-closed、新合约状态隔离；尾部pending不虚构成交。

需限制：零延迟/满额成交/无拒单是理想化假设；裸GroupLedger缺"新合约无bar"守卫（FAIL）；
映射PIT、known_at、柜台回执语义仍未验证。以上不改变"暂不替换基线"的研究结论；
离线执行假设与模拟赛实际链路之间的缺口，仍需连接后按 simulation-capability 预声明清单核验。

## 8. 独立核验与输入输出记录

- 原生平台会话52639f2b-9026-4c01-8817-a77c8a62d6c3，本批seq501613..559462，7条真实平台输入、35次工具调用（Bash29/Write5/Read1），末事件turn/end。实际输入和每次调用/结果见actual-input-*.txt、native-call-index.json、native-tool-results/、native-events.jsonl（不含推理流）。
- 外部观察者另行只读逐笔重建：2833信号、2832普通成交、2844总成交；逐笔开盘价/方向/历史费用/单次滑点和两组净损益一致，见observer-history-audit.json、observer-signal-fill-join.csv。
- 五次映射变更逐次核对双方同刻raw open和当日费率行：0114/0311/0520/0720/0914；两组分别对应2/0/0/2/2腿。见observer-roll-coverage.json。这不证明映射历史发布时间或修订可知。
- 观察者独立实际复跑审计和9项合成测试，审计24PASS/1FAIL/1NOT_VERIFIED，合成8PASS/1FAIL，两命令均退出1且无未解决异常。observer-replay-verification.json中的verification_status=PASS仅指这些分类已被复现；execution_acceptance=FAIL_KNOWN_MISSING_NEW_BAR，不能解释为执行验收通过。
- 旧1043文件与22项声明输入SHA均保持一致。完整交付见delivery-index.csv；两份报告、程序、输入/输出/各轮错误/恢复提案/索引纳入其中。首轮审计字段/时序与合成夹具错误、平台写入版本冲突均保留在原生日志；最终仅余真实需求失败。

### 交易日与自然日的具体例子

以下时间均为**成交bar收盘标签**，所假设的开盘时刻再减5分钟；这是账本标签，不是真实委托或成交时间。

| 样本 | 合约 | 开仓bar标签 / 交易日 | 平仓bar标签 / 交易日 | 平仓类型 / 参考费 |
|---|---|---|---|---|
| 跨自然日、同交易日 | AU2602.SHF | 01-05 21:55 / 20260106 | 01-06 01:05 / 20260106 | 平今 / 0元 |
| 同自然日、跨交易日 | AU2602.SHF | 01-07 13:40 / 20260107 | 01-07 21:40 / 20260108 | 平昨 / 20元 |

周五夜盘例：2026-01-09 21:20标签归属20260112（周一）交易日，见observer-history-audit.json；不能用自然日决定开平今费用。

**决策影响**：保留“暂不替换基线”；在修复或新增经过核验的缺行情守卫之前，不把裸GroupLedger用于在线执行。此次发现的是执行适配缺口，尚未修改冻结模型、信号或原收益。
