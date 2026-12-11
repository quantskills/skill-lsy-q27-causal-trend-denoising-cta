# 期货模拟赛 AU 支持核查（第1步：有界只读能力核查，2026-10-26）

平台原稿保留于 `evidence/simulation-capability/platform-originals/`；最终说明由外部观察者按原始证据校正，未修改接口、策略或数据。

**本轮边界**：仅核查 QuantStudio 期货模拟赛是否支持 AU 及接口/费用/日志/后续核验范围。
不下单、不启动盯盘或自动交易、不登录/绑定/新建账户、不读取凭据或私有账户、不改冻结
参数/代码/数据、不重跑策略、不安装、不用子代理。旧 970 文件基准
`evidence/simulation-capability/observer-start.json` 未覆盖。

## 0. 来源分层（证据等级）

| 层 | 来源 | 本批文件 |
|---|---|---|
| A 观察者真实 UI（本平台浏览器 AX 树+截图） | 比赛页、JEV 设置、AU 目录与月份下拉 | `ui-au-catalog.txt/jpg`、`ui-au-months-unconnected.txt/jpg` |
| B 观察者真实公开网页渲染 | 赛事规则、CLI 安装指南、agent-spec v1.1.7、交易规范 v0.6.7 | `observer-contest-rules-ui.txt/jpg`、`observer-cli-guide-ui.txt`、`observer-agent-spec-ui.txt`、`observer-trading-spec-ui.txt` |
| C 平台本轮真实抓取（curl，HTTP 200，TLS，≤30s，各 1 次） | PandaAI 公开文档 4 URL | `docs_*.raw.html + *.fetch-meta.json` |
| D 已安装公开源码文档（只读） | QuantStudio `docs/contest.md`、`docs/futures-instruments.md`、`README.md` | 路径见正文 |
| E 既有冻结证据（前轮） | 赛事规则 DOM、上期所时段/通知 | `evidence/readiness-closure/observer-contest-rules.dom.txt` 等 |
| F 本机只读探测 | command -v、有界目录存在性 | `cli-discovery.log`、`sim-client-help.log` |

## 1. 逐项矩阵

| 项 | 状态 | 依据与边界 |
|---|---|---|
| 比赛模式默认关闭；开启后"未连接"；JEV 未启动 | 已验证(A) | ui-au-*；连接缺失只阻断账户级核验，**不等于 AU 不支持** |
| 设置中可勾选"黄金 AU·SHF"（临时查看后取消，未应用） | 已验证(A) | ui-au-catalog.txt；勾选品种≠已连接交易 |
| 月份下拉与"同步柜台品种"禁用，提示必须先连接 | 已验证(A) | ui-au-months-unconnected.txt；**实际可交易月份以柜台为准** |
| 本地品种目录 2026-09-22 快照 91 条含 AU、tick 0.02 | 已验证(D/A) | futures-instruments.md（catalogVersion 85304a41…）；tick 是可编辑参考值，须按合约规格核对 |
| 赛事公开规则：赛期 2026-10-08..2027-04-07；手续费=交易所标准 1.5 倍；每交易日最大委托 1000 笔；交割月前一月最后交易日 15:00 后停止交易并按当日结算价强平；500 万模拟资金、不可出入金；交易时间/涨跌停/限仓与实盘一致 | 已验证(B/E) | observer-contest-rules-ui.txt/jpg、observer-contest-rules.dom.txt；**不是 AU 具体费率数值、不是柜台支持 AU 的证明** |
| 交易柜台 OpenCTP；所有行情与成交均为仿真环境 | 仅文档支持(B/E) | 规则页页脚；未连接柜台实证 |
| 官方 CLI：`@chongqingliangyunzhijing/contest-cli`（npm latest，Node 18+），agent-spec v1.1.7 / skill v0.6.7，minimumCliVersion 0.1.9（varieties/resolve 需 ≥0.1.23，contract-spec 需 ≥0.1.20）；命令族 `panda --version / login / whoami / doctor / agent describe / skill install/status / update / varieties --json / resolve / contract-spec / orders [--status --last-id --count] / trades / settlements / rollover / close-all / cancel-all / target-position`（查询支持 `--json`；文档所列订单/批次交易预演使用 `--dry-run`，不能给所有命令统一添加该选项），浏览器 OAuth 唯一授权，scope `futures:read futures:trade` | 仅文档支持(B/D) | observer-cli-guide-ui.txt、observer-agent-spec-ui.txt、observer-trading-spec-ui.txt、contest.md；本次检查的 PATH 与 QuantStudio 默认及实际运行目录中未找到可用 CLI（见下）；不据此断言整机无其它安装 |
| 行情 quote：仅单品种最新快照（contractCode/symbol/latestPrice/change/changeRate/O/H/L/preclose/bid1/ask1/volume/openInterest/quoteTime），**不支持 K线/历史/批量/扫描** | 仅文档支持(B) | observer-agent-spec-ui.txt |
| 委托/成交字段：orderId（撤单用柜台委托号）/clientOrderId（超时幂等）/orderTime；tradeId/orderId/tradeTime；按 id 倒序+游标分页（meta.hasMore/nextLastId，禁无界循环）；结算 settlements 含结算日/盈亏/收益率/净值/回撤/**手续费**/累计盈亏（默认5、最多30个交易日）；**已检查公开规范未列出独立 commission 查询**（不据此断言服务全局不存在） | 仅文档支持(B) | observer-agent-spec-ui.txt、observer-trading-spec-ui.txt |
| 执行协议：prepare_trade（仅澄清+dry-run）→ prepare_plan（冻结计划，含乘数/四项保证金/最后交易日/交割日）→ 用户确认 → execute_plan(planId, confirmed=true)；确认后禁止改参数或绕过计划直接 place_order；限价=gfd/市价=ioc；状态机 prepared/executing/queued/submitted/completed/partial/failed/expired/unknown；queued≠柜台受理；MQ 命令 120s 超时收口规则 | 仅文档支持(B) | observer-agent-spec-ui.txt、observer-trading-spec-ui.txt |
| QuantStudio 集成：首次连接安装 CLI 至 `<DSH_HOME>/quantskills/contest/runtimes/<id>/`；连接后可查资金/持仓/挂单/委托/成交/排名/结算/单品种行情；查询 60 次/分、交易 10 次/分；预演→生成计划→执行计划（各计 1 次交易额度）；计划确认卡展示实际合约/方向/手数/价格/行情时间；成交明细按委托号+合约+方向+开平标记手数加权 | 仅文档支持(D) | contest.md；未连接实证 |
| 本机 CLI 存在性：观察者实际执行 `command -v panda` 返回退出码1、无输出；`~/.dsh/quantskills/contest/`（默认 DSH_HOME）不存在；真实原生会话 `~/.dsh-quantstudio/quantskills/contest/` **存在但仅 state.json，无 runtimes/**（无已安装 CLI 包，无法读版本/帮助；state.json 属私有状态未读） | 已验证(F) | observer-panda-path-check.json、cli-discovery.log、cli-runtimes-check.log；默认目录不存在≠整机未安装，已按真实会话路径复核；与 UI"未连接"一致；按授权本轮不安装 |
| PATH 名称探测返回 `sim_client` 等多个近似名 | 身份未充分证实(F) | 保存的 sim-client-help.log 只显示通用 host/port/message/service 参数，不能据此归属 gensim，也不能认定它是比赛 CLI；不作为赛事能力证据，不再扩散 |
| 柜台 varieties 协议返回代码/名称/交易所/启用状态，**不返回 tick**；目录含 90 启用+1 未启用（LR） | 仅文档支持(D) | futures-instruments.md；"目录表示品种覆盖，不保证每个交割月有行情或开放交易" |
| symbol 格式：柜台/下单用小写实际合约（如 `au2608`），PandaData 历史用大写带后缀（`AU2608.SHF`），持仓匹配兼容两式 | 仅文档支持(C/D) | docs_strategy_futures、contest.md §持仓匹配 |
| 回测引擎（非柜台）支持 commission_multiplier/margin_multiplier/future_slippage/matching_type 与订单 status/message/filled_quantity 回报 | 仅文档支持(C) | docs_strategy_futures、docs_strategy_futures-rollover；**这是回测链路，不是模拟赛柜台** |
| AU 具体月份合约实时行情、柜台可交易月份、实际费率数值、订单接受/拒单/撮合/成交回执/实际扣费、导出 | 必须连接后验证 | 全部账户级/柜台级，本轮无连接、无账户操作 |
| 平今/平昨与最小手数 | 尚待柜台验证 | 公开下单方向表只列 open/close；不能据此推定已支持显式 close_today/close_yesterday 或明确其选择顺序。文档以“手”为单位、模板默认1手，不构成 AU 当前最小委托量与限量参数的实测证明。实际分项费用须关联委托/成交及结算核对。 |
| 历史回放/dry-run：CLI 指南要求首次真实下单前 dry-run；赛事链路未见公开"历史回放"声明；QuantStudio 回测引擎历史回测是另一条链路 | 部分未知 | 赛事侧历史回放能力未知；不可把回测引擎能力当作模拟赛能力 |

## 2. 结论

1. **AU 支持状态**：公开规则泛称五大交易所期货品种（§交易品种），本地目录含 AU（SHF, tick 0.02
   参考值），UI 可勾选 AU——三层证据一致指向"AU 在支持范围内"；但本地适配文档和 UI 明确
   "实际以柜台为准"，且连接缺失，**本轮不能宣称"AU 已被赛事柜台实证可交易"**。
   本地目录或 get_future_dominant 均不作为柜台支持实证（本轮未用后者的赛事含义）。
2. **连接缺失的性质**：仅阻断账户级核验（行情/委托/成交/费用/导出）；不否定 AU 品种级支持。
3. **费用口径**：1.5 倍为赛事现行公开规则、适用正式赛期 2026-10-08..2027-04-07；AU 具体数值、
   开平今分项与盘中生效以柜台回执为准，不可用交易所历史费或本地目录倒推。
4. **接口面**（文档级）：查询=资金/持仓/挂单/委托/成交/排名/结算/最新行情；交易=下单/撤单/清仓/
   移仓/调仓/生成计划/执行计划；导出能力未见公开文档明确，列连接后核验。
5. **日志与数据位置**（文档级）：`<DSH_HOME>/quantskills/contest/`（auth/ 独立授权、runtimes/ CLI
   与规则、state.json 计划回执）；Jev 记录 jev-watch.json / jev-requests.json。本轮未读取 auth 内容。

## 3. 后续等价回放的事前范围声明（本轮不跑）

**只能验证**：固定（冻结）信号 → 委托意图的转换一致性；合约/方向/手数/价格口径（小写实际合约
vs 大写带后缀历史代码）；换月先平后开语义；开/平今/平昨费用记账；输出与既有 backtest/out 的
一致性（signals→计划→回执字段映射）；拒单/未成交等**离线可注入状态**的处理逻辑。

**不能验证**：柜台是否接受委托、真实撮合/排队/延迟/部分成交、成交回执真实性、实际扣费与
保证金占用、行情实时性与完整覆盖、导出能力、服务端限流真实行为；等价回放**不能替代模拟赛
实际链路核验**，回放结果不得标注真实委托/成交标识。

**连接后最小核验清单**（届时逐项取证）：① `panda --version` vs agent-spec minimumCliVersion；
② `panda whoami/doctor` 账户绑定与 scope；③ `panda varieties --json` 同步后 AU 条目启用状态；
④ AU 具体月份柜台 quote（ready、时间、价格）和 contract-spec，最小手数/成交量限制待实测；⑤ 预演实际返回字段（合约/方向/手数/价格/有效期、乘数、四项保证金、最后交易日/交割日）；预估费字段若缺失如实记未知，不推定已提供；
⑥ 最小单笔计划生成→确认→委托号→委托状态→成交号/成交均价/手数/开平标记/费用/时间戳；
⑦ 撤单与拒单路径；⑧ 以 --json 和游标分页留存委托/成交/结算原始响应，界面专用导出按钮与 CSV 格式仍待实测；⑨ 移仓与到期强平提示；
⑩ 记录正常核验的请求次数和限流响应，不为核验主动耗尽额度。

**研究结论保持不变**：当前 backtest 为代理映射下的条件化离线回放，"暂不替换基线"；
JEV 内置模板（区间回归/LLM 决策）与冻结 CTA 执行器是不同链路，前者参数"未经收益回测"，
不能冒充本研究的冻结执行器。赛事 quote 仅最新快照、无历史/K线——历史数据链路仍依赖
PandaData/本地冻结数据，与柜台quote分工不同，等价回放不得用柜台quote补历史。

## 4. 抓取记录（本轮）
4 URL 全部 HTTP 200、TLS 开启、≤30s、各 1 次、0 重试：`/docs/`、`/docs/api`（正文仅导航壳，
内容级无 API 细节）、`/docs/strategy/futures`、`/docs/strategy/futures-rollover`（后两个为
服务端渲染正文）。原始响应与元数据见本批 `docs_*.raw.html`、`docs_*.fetch-meta.json`。
未猜未公开 HTTP 接口、未绕过登录、未调用账户/订单/成交查询。

## 5. 可复核记录与本步完成范围

原生会话 `52639f2b-9026-4c01-8817-a77c8a62d6c3`，本批 seq490583..501612；3 条真实用户输入、28 次工具调用（Bash24/Read3/Write1），最后事件 turn/end。见 `actual-input-*.txt`、`native-call-index.json`、`native-tool-results/` 和 `native-events.jsonl`（不含推理流）。另有观察者真实 UI 操作、4 个公开网页渲染来源及精确 PATH 检查，分别归档，不冒充平台工具调用。

平台本批 HTTP 抓取为4次，观察者浏览器公开页面为4个；本地首次名称探测没有包含 panda，已由观察者精确只读补测并保留退出码。sim_client 归属和命令选项的原稿误述已修正文档，原稿不覆盖。完整 SHA 与输入输出索引见本批 `delivery-index.csv`，旧970文件完整性见 `observer-verification.json`。

**本步已完成能力盘点与限制声明，AU 柜台级支持尚待连接后实证。** 下一步进入比赛页“连接比赛”，由用户本人在官网完成 OAuth 授权；随后先同步 AU 目录、读取柜台实际月份和新鲜报价，再做冻结策略的执行适配与预演。当前页面停留在“未连接”的比赛首页；未进行授权、报名、账户查询、安装、下单、盯盘或回放。

账户连接会涉及单独的比赛授权；本轮没有新增或使用授权。后续实际执行仍需逐笔核对冻结计划。本项目保持“暂不替换基线”，Q/V 和 DeepSeek Flash 评审未开展。
