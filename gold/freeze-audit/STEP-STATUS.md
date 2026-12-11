# 五步计划执行状态记录（freeze-audit，QuantStudio 会话）

生成时刻见各 JSON；全程只读检查 + 既有机械留证数据上的冻结规则回放。
**未**改回测规则/数据、未安装、未登录、未连接账户、未下单、未启动盯盘。
**不得宣称前瞻收益已验证**：现有冻结后数据(20261026–20261103)为事后取得的
历史快照，映射为 shift(1) 代理（无 PIT 证据），本记录仅为事后一致性观察。

## 步骤 1 — 冻结配置清点 ✅ 完成
- 冻结规则（自 mixed-entry-exit-v1 / PROTOCOL-FREEZE-2025）：20 通道 / 60 SMA /
  10 退出通道 / 120 预热；q=0.1 Kalman 局部水平（只用当时及之前 close）；
  单手；MULT=1000、TICK=0.02；单边滑点 1 tick = 20 元；信号 bar 收盘产生、
  下一有效 bar 开盘成交（绝不同 bar）；缺行情守卫；换月双平开两腿；平今/平昨
  按同 trading_date；费率 primary ×1。A = raw/raw，C = raw/Kalman退出。
- 产物：`freeze-audit/step1-freeze-manifest.json` — 16 个冻结文件
  （引擎代码 cta_core、runner、runner_mixed、run_mixed；两份协议文档；
  2026 冻结输入 4 件；2025 留出期输入 4 件；事后窗证据 2 件）的 SHA256 /
  字节数 / birth / mtime。
- 缺失项（非阻塞）：`mixed-entry-exit-v1/REPORT.md` 不存在（该轮报告以其他
  形式留档）；未找到独立"冻结原件"封装，以代码+输入+协议的当前只读哈希为准；
  **未覆盖任何原件**。

## 步骤 2 — 冻结后数据与映射证据核验 ⚠️ 部分通过（映射 GAP 保持）
- 行情新鲜度与完整性 ✅：窗口 20261026–20261103 共 4 响应全部
  `truncated:false`、逐窗 params 回核、行数 111/222/222/222、SHA256 双算
  （`evidence/posthoc-2026/manifest-posthoc.csv`）；平台 fetchedAt =
  2026-11-04T01:33–01:34Z，**晚于冻结时刻**（冻结件 birth 2026-10-26 前，
  冻结 dev 窗截止 20261023）；交易所最新交易日 20261106（`get_last_trade_date`）。
- 费率/日历 ✅：官方 Settlement 日参数 au2612 全程 open=20（7 份 .dat 存证，
  TRADINGDAY 与窗口日一一对应）；日历 MCP 原始响应存证。
- 主力映射证据 ❌ GAP：`get_future_dominant` 响应**无发布/修订时间戳字段**，
  语义声明 "Market coverage and key uniqueness are not verified"；
  date_role=calendar_date。即供应商主力映射**不构成 PIT 证据**，本项目沿用
  shift(1) 代理（协议既定边界，非本轮新放宽）。
- 待采集清单（不冒充前瞻样本、不回填模拟数据）：交易日 20261104、20261105、
  20261106 的 AU2612 5m 行情 + 当日 Settlement 费率 + dominant/日历核对；
  以及未来每个新交易日的同套四件。采集通道 = PandaData MCP 完整响应缓存
  机械收割（方法见 FETCH-LOG.md）。
- 结论：数据前提（行情/费率/日历）通过；映射前提保持 GAP 标注 → 继续步骤 3
  但全部结果标注"事后观察，非前瞻验证"。

## 步骤 3 — 冻结规则逐日运行 ✅ 完成（输入 = 步骤 2 已核验数据）
- 驱动：`posthoc-2026/run_posthoc_2026.py`（前缀等价硬断言通过后）+
  `posthoc-2026/daily_paired.py`。
- 逐日配对（成本后净损益，元；A / C / C−A）：

| 日 | A | C | C−A |
|---|---|---|---|
| 1026 | −4,300 | −6,360 | −2,060 |
| 1027 | −6,260 | −5,560 | +700 |
| 1028 | +5,360 | +7,740 | +2,380 |
| 1029 | −11,240 | −15,560 | −4,320 |
| 1030 | +940 | +6,880 | +5,940 |
| 1102 | +8,360 | +6,480 | −1,880 |
| 1103 | +7,060 | +9,540 | +2,480 |
| 合计 | −80 | +3,160 | +3,240 |

- 换手（成交笔数/日）：A 66 窗内共、C 55；A 暴露 0.58–0.80、C 0.61–0.88。
- 窗内最大回撤：A −24,480（1029）、C −25,520（1029）。
- 共同入退场：A 入场 33、C 入场 27，C 全部在 A 后 ≤5 bar 内同向匹配（27/33）；
  逐日入退场分布见 `posthoc-2026/out/daily-paired.json`。
- 1023 尾盘 A/C 各一笔 PENDING_SHORT 均于首根新 bar（2026-10-23 21:05）成交，
  未被忽略；期末两组各空 1 手、无未成交挂单。

## 步骤 4 — 分块重采样稳健性 ⏸ 样本不足，标记待积累
- 配对日样本 n=7（且为事后单一路径），不足以做任何有意义的分块 bootstrap
  （不产生 p 值、不报告区间，避免伪精确）。**不重选窗口、不回填**。
- 待积累：按步骤 2 待采集清单逐日机械采集，累计 ≥60 个配对交易日后再做
  分块重采样（块长建议 5–10 日，方案届时冻结后再执行）。

## 步骤 5 — 模拟赛 AU 账户只读检查 ⛔ 不可得（不越权尝试）
- 本会话没有任何账户连接/只读查询工具；未尝试授权、未读取任何私有账户细节、
  未预演、未下单。实际合约/费率/回执证据：**不可得**。
- 若用户日后提供只读凭证通道，需取得：账户实际合约列表、成交回执、费用单。
  当前费用口径仍为交易所公开费率 ×1（非账户费率），此边界不变。

## 输入/输出索引
- 冻结清单：`freeze-audit/step1-freeze-manifest.json`
- 数据证据：`evidence/posthoc-2026/`（manifest-posthoc.csv、raw/min5m-cache/、
  raw/dominant-*.json、raw/calendar-*.json、raw/shfe-fees/）
- 结果：`posthoc-2026/out/posthoc-summary.json`、`out/daily-paired.json`、
  `posthoc-2026/POSTHOC-REPORT.md`、`HASHES-POSTHOC.json`

## 可复跑命令
```
cd gold/posthoc-2026
python3 run_posthoc_2026.py     # 前缀等价断言失败即退出
python3 daily_paired.py         # 逐日配对诊断
```
（数据再采集须按 FETCH-LOG.md 的机械缓存收割流程，禁止模型转写行情。）
