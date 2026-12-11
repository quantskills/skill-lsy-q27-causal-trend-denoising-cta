# 数据补齐报告（data-completion，v2 最终版）

生成时间：2026-10-25（Asia/Shanghai）。初版见 evidence/data-completion/platform-originals/data-completion.initial.md（未覆盖，保留迭代含历史错误表述）。
本批真实工具执行：PandaData MCP 15 次 + 官方 curl 1 次（费用通知，最后 1 次直取额度已用）；无子代理/安装/凭据读取/下单/策略信号收益；旧数据与协议/测试核心未改；observer-* 原样未覆盖。新证据均在 gold/evidence/data-completion/、gold/data/supplement/。

## 1. 公共方法目录（修正初版越界表述）

- list_methods 确认支持分页（limit/offset），目录 total=219；**本批仅实际读取 offset 20..69（50 条）**，未读完全部 219。
- 精确检索"手续费 费率 commission fee"（1 次）返回 4 条，commission 字段仅在 `get_option_underlying_detail`（期权）；**仅限本次检索范围与已读目录部分，不能断言全目录无期货历史费率接口**。`get_future_detail.margin_rate` 是保证金率，非手续费。
- get_method_doc 全文（get_future_dominant / get_future_min）：前者仅四字段（date/underlying_symbol/symbol/trading_code），无判定规则/发布时刻/修订声明；后者文档对 start/end_date **仅写格式示例，未明写交易日语义**——"按交易日过滤、夜盘归属次日"是**实证推断**（请求 0424..0430 返回 04-23 晚 bar 归属 trading_date 20260424），非文档明文。
- 结论：映射 PIT 三要素在公开接口文档层仍无证据（GAP，见 §5）。

## 2. 缺口补查与 1m 派生（原365缺点剩0）

### 2.1 供应商 5m 有界补查（3 次新 5m 请求，每合约 1 次）
| 请求（request_id） | 行数 | 结论 |
|---|---|---|
| AU2606 20260424..0430（61b5fe7a） | 409=111+76+111+111 | 0427 当时仍缺 04-24 晚 35 根（1m 补）；0429 该窗 0 行 |
| AU2608 20260629..0702（076917da） | 333=111×3 | 0630 该窗 0 行（1m 补）；0701 的 06-30 晚 35 根**供应商5m补回** |
| AU2610 20260730..0803（a92274b5） | 295 | 0731 现 38 根与原 clean 重叠 0 冲突；响应内 20260803 夜盘区块重复 35 行（质量观察） |

### 2.2 1m 更细数据（4 次 1m 请求：原 3 次 + 0429 单日追加 1 次）
| 请求（request_id） | 行数 | 结论 |
|---|---|---|
| AU2606 0427..0429 1m（407cfe2f） | 1000/1665 **截断** | time_zone 参数服务端未生效；覆盖 0427 全日 555（含 04-24 晚缺失段）+0428 前 445；total_rows=1665 提示存在未展示行；不能仅凭总数证明逐日完整，0429 经单日另查证实 |
| **AU2606 0429 单日 1m（7959abe3，追加）** | 555/555 无截断 | **0429 全日 1m 完整** |
| AU2608 0630 1m（deb3db6d） | 555/555 | 0630 全日完整 |
| AU2610 0731 1m（4c813c6c） | 555/555 | 0731 全日完整（含 00:00-02:30 与 09:01 起日盘） |

派生规则：仅对旧网格缺失 timestamp；5m=T 必须具备同合约同交易日 T-4..T 五根 1m，O=首/H=max/L=min/C=末/量额=sum/持仓=末；不足五联不补、不跨休市/合约/交易日、不前值/插值；全部标记 `derived_from_1m=yes`（非供应商原5m）。

| 交易日 | 合约 | 原缺 | 1m 派生补 | 重叠校验 | 冲突 |
|---|---|---|---|---|---|
| 0427 | AU2606 | 35 | **35** | 76 | 0 |
| 0429 | AU2606 | 111 | **111** | 0 | 0 |
| 0630 | AU2608 | 111 | **111** | 0 | 0 |
| 0731 | AU2610 | 73 | **73** | 38 | 0 |

**历史解释修正**：0429 曾记为"供应商源缺失/仍缺111"，实为三日窗响应被 1000 行预览上限截断（truncated=true, total_rows=1665），**非源数据缺失**；observer 指出并授权追加单日请求后取回。错误版本保留于 platform-originals/ 与初版 meta 未覆盖。
缺口总账（365）：**剩0** = 供应商5m补回 35（0701，入 supplement-gap-bars.csv）+ 1m 五联派生 330（supplement-gap-bars-derived-1m.csv）。重叠校验203根七字段全一致；observer 独立探针（observer-verify-data.py exit0 / observer-verification.json PASS）逐根复核通过。

### 2.3 日线核对（PandaData 日线为同源，非独立）
- 0429 AU2606 / 0630 AU2608：供应商日线有记录而 5m 无 → 供应商内部分表不一致；**交易所真实成交以独立官方来源为准**（见 2.4）。
- 两宽幅 bar 与同供应商日线相容的表述保留在初版；最终以 2.4 独立源结论为准。

### 2.4 独立官方日行情（observer-shfe-quotes/ 7 日，真实上期所 UI，独立于 PandaData）
- **0427/0429/0630/0731 四个完整 1m 日**：全日 555 根聚合的 O/H/L/C/成交手/金额(万元×10000)/末持仓与官方日行情**全部一致**（金额容差 50 元 = 官方仅保留 0.01 万元的舍入精度；价格/量/持仓严格相等）。比较脚本 repro_daily_compare.py 输出 42 MATCH / 0 MISMATCH。
- 两宽幅 bar（AU2604 01-29 23:20；AU2606 05-19 21:05）：OHLC 均落于官方日范围内（8 项 WITHIN_RANGE）；量/额/持仓为 bar 级，不与全日等值比较；**不证明 5m 路径真实**，保留不改不删。
- 0701：官方日行情有记录，PandaData 日线窗未覆盖该日（无日级对照，记 OFFICIAL_ONLY_NO_DAY_COMPARAND）。

## 3. 费用（193/193 实表 CLOSED_AS_RETRIEVED；边界另列）

- 官方 UI 逐日实表（观察者外部浏览器，非平台抓取）：observer-shfe-daily/ 193 日×六合约 **733 行**全部实读；取 row[4]"一般交易手续费额(元/手)"（一般投机；row[5] 为套保额，初版脚本曾取错列已修正留痕）与 row[11] 平今折扣率。
- 逐日费用表 au-exchange-fees-by-date.csv（open/平昨=一般额；平今=一般额×折扣/100，全表折扣=0 即免收，0 不作默认值；status=CLOSED_AS_RETRIEVED；observed_at 为取证时刻非历史发布时刻）。
- 对 136 号通知规则表逐行对账 **733/733 一致**；三跳变精确命中：AU2604 20260202、AU2608 20260601、AU2610 20260803 各 10→20（初版60日阶段只实测过 0202，六月/八月跳变系本批全量验证，初版措辞已修正）。
- 192 日费用索引 au-dominant-fee-index-192d.csv：**按 pit_effective_symbol 前映射取费**；索引193行含 1 个 EXCLUDED_FIRST_DAY（首日无前映射，不进交易评价），eligible=192；5 个换月生效日两侧费用可用。**真实反例断言通过：20260113 dominant 已是 AU2604 但 effective=AU2602 → 当日费用 AU2602@20；20260114 起才 AU2604@10**——不得提前使用当日新主力费用。
- **日期对齐修正**：0629/0811 曾暂显示前一日旧表（费额未变，date 证据不准）；观察者已将旧件移存 observer-originals/fee-date-alignment/ 并经真实 UI 等待加载后重存（193 日期/733 行数不变，observed_at 更新）；外部结算价对齐审计 203 项 0 差异。
- **保留边界**：2025-05 之后修订历史未核对；费用生效盘中时刻未知；实际账户/赛事 1.5 倍回执另项。
- 官方通知原文：shfe-fee-notice-20250514-827756.raw.html（从 readiness-closure 误写目录原样移入，未重抓）。

## 4. 映射（仍 GAP；as_of 旁证 + 最新接口文档核验）

- 真实快照 get_future_dominant AU 20261019..20261023（60acd293）= 全 AU2612.SHF，与既有映射一致（2026-10-25 查询）。**不能证明历史 PIT 可知时刻/修订；shift(1) 仍是保守约定**。
- 用户提供的供应商《最新接口文档.md》（/Users/dmiwu/work/PythonProject/PandaAIQuant/rules/，sha256 7893e021…287aa，1,383,305 字节，21456 行；mtime 2026-07-14 仅文件元数据、非供应商发布时刻）已实读留证（pandaai-api-doc-dominant-section.txt 行5472..5532、pandaai-api-doc-min-detail-sections.txt 行5150..5195/5415..5460，按原始行号）：
  - **get_future_dominant 响应为5字段**（date/underlying_symbol/symbol/**symbol_code**（观察者所称新字段，已核实存在）/trading_code），**无发布时间/修订/判定规则/历史快照参数**——与观察者一致；
  - get_future_min 新增"指数仅支持1m"注记；get_future_detail 含 listed/delisted/margin_rate/trading_hours/is_trading，与判定规则无关；
  - 有界检索"主力/发布/修订/as_of/version/快照"：所读期货行情与主力接口节（5007..5532）未找到发布时间/修订依据；其他章节的相关性接口也不能替代主力映射 PIT。所检到的"信息发布日期/publish_date"命中位于**股票公告/解禁/持股/新闻**章节（如行166/3135/3239/3973），**跨章节不能移用于期货主力映射**。
- 结论：**此份最新文档仍不能关闭映射 PIT**（判定规则/发布时刻/修订历史三项仍缺，§5 需求清单不变）。

## 5. 历史映射证据需求清单（不联系他人、不伪造）

冻结映射 PIT 需：①映射发布日期时间（含时区）；②生效交易日/合约范围；③版本 ID 与修订前后对照；④主力判定规则明文（指标/阈值/切换条件）及带日期判定样本。全部缺失前，映射按"前映射 shift(1) + 保守失败闭合"处理。

## 6. 调用账（统一口径）

PandaData MCP 本批 15 次：list_methods 1（offset20/limit50）、search_methods 2、get_method_doc 2、get_future_min 7（5m×3 + 1m×3 + **0429 单日追加×1**，依据截断证据）、get_future_daily 2、get_future_dominant 1；本地缓存/目录检查另列，不算 PandaData MCP；官方 curl 1（HTTP 200，保持 TLS 验证）。15 次 MCP 均返回成功；其中一份 1m 响应截断，已保留并按单日补查，不能把截断解释为缺失。逐件原始响应与元数据（request_id/截断/缓存位置）在 evidence/data-completion/。

## 7. 产物清单（最终）

- 数据 data/supplement/：
  - **merged-contract-bars-v1.csv**（24069 = clean 23704 + 补充365；同合约时间戳唯一；核心字段不变；补充带 source_request_id/source_file/derived_from_1m 标记；historical_known_at 恒空；条件化离线数据，不进 Engine、不覆盖 clean）
  - **mapped-candidate-bars-v2.csv**（按 pit_effective_symbol 前映射取192日 = **20916 根**；逐日以 expected_for 预期标签集合对实际 datetime（fromisoformat 规范化）做**真实差集**核验：total_missing 0 / total_extra 0 / 补充表内部重复 0（含符号+解析后时间查重），非仅比行数；首日排除；**非映射 PIT 证明**）
  - 补充明细：supplement-gap-bars.csv（35 供应商5m补回）/ supplement-gap-bars-derived-1m.csv（330 派生）/ au-exchange-fees-by-date.csv（733）/ au-dominant-fee-index-192d.csv / au-contract-conditional-fees.csv / independent-daily-comparison.csv（63 判定：42 MATCH / 0 MISMATCH / 8 WITHIN_RANGE / 6 bar级不可日比 / 7 官方独有无日级对照）
  - **supplement-manifest.json**（旧 clean 与补充输入 sha256、行数、差集、来源、网格核验 PASS）
- 离线复跑 data/supplement/repro/：**repro_gap_1m.py / repro_fees.py / repro_daily_compare.py / repro_merge_grid.py**，只依赖已落盘永久文件；隔离复跑 exit 0×4 且 **10/10 输出字节一致**（verification.log）；无网络、无临时 spill 路径依赖。
- 证据 evidence/data-completion/：min5m×3+min1m×4 原响应与元数据、日线2、映射快照、费用通知3、检索件、分析 json×4、observer-shfe-daily/193日、observer-shfe-quotes/7日、observer-originals/fee-date-alignment/、sha256-index.csv（排除自身）。

## 8. 最终状态与失败边界

- 缺口：**原365缺点剩0**（35 供应商5m + 330 1m派生；重叠203根七字段全一致；observer 独立探针 PASS）
- 费用：733/733 CLOSED_AS_RETRIEVED；三跳变精确命中；平今全免；索引193行（eligible 192）；Jan13 前映射反例断言通过
- 独立日线：四个完整1m日七字段与上期所 UI 全部一致；宽幅 bar OHLC 在官方日范围内（不证明 5m 路径）
- **仍缺（不伪称 CLOSED）**：历史 known_at 全空；映射 PIT 三项仍缺（§5）；费用修订历史与生效盘中时刻未知；实际账户/赛事回执另项
- 已停在受限补数交付：无网络扩张，未启动策略回测

## 9. 外部交付核验与复跑入口

行情与费用查询原生记录为 2026-10-25；用户提供最新接口文档的追加核验为 2026-10-26。来源文件完整 SHA256、行号及边界见 observer-latest-api-doc-meta.json；源文档未修改，mtime 未用作供应商发布时刻。

本批原生事件导出包含 **11 条实际输入、101 次工具调用**（其中 PandaData MCP 15 次），最后事件 turn/end，见 native-call-index.json。外部浏览器的 193 日费用表和 7 日日行情取证单列，不混入平台调用次数。原有 **321 个文件 SHA256 全部不变**。

独立检查：35 根供应商五分钟补充逐字段对原响应缓存，330 根派生补充从一分钟记录重算；203 根重叠记录七字段一致；四个完整一分钟日与独立官方日行情七字段一致；合并 24,069 行同合约解析后时间戳唯一，192 日候选视图 20,916 行真实网格差集为零；费用索引逐日核对前映射并通过 Jan13/14 反例。见 observer-verification.json。

[离线复跑说明](data-completion-reproduction.md) 的实际 shell 代码块已执行：四脚本退出码均为 0，十个输出与交付文件逐字节一致，见 observer-document-replay.json。完整交付索引见 ../evidence/data-completion/delivery-index.csv。

外部观察者仅整理说明、补充独立核验和重建本批索引；保留平台最终原稿及原索引于 platform-originals/。本批曾有误写报告目录、被读取前覆盖保护拒绝、脚本 KeyError、UI 旧表竞态和截断判断等失败，原生日志与保留快照不删除；不将成功结果倒写为首次即成功。正式协议仍为 DRAFT，未计算策略收益或执行交易。
