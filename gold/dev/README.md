# dev/ — gold 研究可复用信号核心（DRAFT 协议配套）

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
- 42 个用例：`test_kalman.py`(4) `test_rules.py`(13) `test_execution.py`(6) `test_gap_contract.py`(7) `test_smoke_real.py`(4) `test_riskblock.py`(3) `test_time_semantics.py`(5)。
- RED/GREEN 与迭代日志：`../evidence/implementation/*.log`（含真实退出码与时间戳）。

日志勘误：早期部分 RED 日志的 EXIT 是管道末端状态，详见核验报告；独立最终复跑42项与4项边界探针均实测exit 0。保守缺口阻断只用于开发核验，尚未冻结为最终研究规则。
