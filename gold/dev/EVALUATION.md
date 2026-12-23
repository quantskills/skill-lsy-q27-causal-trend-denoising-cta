# 评价轮复跑说明（DRAFT）

本说明对应本轮76项测试；原README保留为上一阶段42项测试快照，避免破坏历史索引。

**声明：本项目无可复用的既有 CTA 代码**（本研究项目此前仅有 `gold/scripts/prep_data.py` 数据整理脚本），
本目录为**新建可复用信号核心**，未接入任何生产 CTA 管线。

## 环境
- 解释器：`/opt/anaconda3/bin/python3`（Python 3.12.4，macOS）；仅标准库（unittest/dataclasses/csv/hashlib）。
- 依赖：无第三方包；不联网；不读写凭据。

## 复跑命令（一条）
```bash
cd gold/dev && /opt/anaconda3/bin/python3 -m unittest discover -s tests -v
```

## 模块

本轮新增 `cta_core/data_adapter.py`（有界行情加载、离线审计与显式缺口桥接）和 `cta_core/labels.py`（事后标签、逐笔匹配及分母统计）。

| 模块 | 内容 |
|---|---|
| `cta_core/kalman.py` | 前向局部水平 Kalman：q=0.1、m0=C0、p0=1，首根只初始化；逐根因果；`batch` 仅串行复用 `step` |
| `cta_core/rules.py` | 共用规则（20 通道严格突破 / 含当前根 60-SMA 水平约束 / 10 反向退出 / 120 预热）；两组唯一区别是 X 来源 |
| `cta_core/engine.py` | 成交时序语义核验器：先 on_open（原始开盘价执行上根 pending）后 on_close（产生本根信号）；显式缺口标记驱动指标重置/持仓保留/pending 阻断；逐合约独立状态 |

## 边界（不在本包内）
- 不计算盈亏/费用；信号与成交均为本地 synthetic 语义事件，非真实委托。
- 缺口只用显式外部标记（`Bar.gap`），无时间差启发式、无内置日历。
- 无换月执行实现；跨合约仅保证状态隔离与禁止跨合约 pending 成交。
- 真实数据 smoke 仅限 ≤240 根、截止 ≤2026-04-30 的开发期前缀（见 原 `gold/evidence/implementation/smoke-input-meta.json`（见 DATA_OMITTED.md））。

## 测试
- 76 个用例：`test_kalman.py`(4) `test_rules.py`(13) `test_execution.py`(6) `test_gap_contract.py`(7) `test_smoke_real.py`(4) `test_riskblock.py`(3) `test_time_semantics.py`(5)；
评价轮新增 `test_data_adapter.py`(10) `test_labels.py`(20) `test_gap_bridge.py`(4)。
- RED/GREEN 与迭代日志：`../evidence/implementation/*.log`（含真实退出码与时间戳）。

日志勘误：早期部分 RED 日志的 EXIT 是管道末端状态，详见核验报告；独立最终复跑42项与4项边界探针均实测exit 0。保守缺口阻断只用于开发核验，尚未冻结为最终研究规则。

本轮证据见 评估证据目录（原 `gold/evidence/evaluation/`，见 DATA_OMITTED.md），报告见 `../reports/evaluation-validation.md`。从项目外复跑：
```bash
cd /Users/dmiwu/Documents/QuantSkills/cta-causal-denoising/gold/dev
/opt/anaconda3/bin/python3 -m unittest discover -s tests -v
```

真实CSV保持原值；读取前240根AU2604仅适配器/Kalman。早期一版隔离测试曾运行130根真实前缀Engine，现改合成数据；无费用收益计算或真实委托。`engine_bars`显式把marker传到Bar.gap；实际源缺口known_at未知，因此尚无真实缺口交易回放。`bar_id`是观测序号，不能冒充交易所连续预期索引；标签的连续段及缺号须由可靠外部网格提供。主力映射PIT、真实费用、缺口/宽幅核验、模拟赛和Flash评审仍未完成。
