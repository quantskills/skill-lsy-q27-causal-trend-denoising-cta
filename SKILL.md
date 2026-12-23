---
name: skill-lsy-q27-causal-trend-denoising-cta
description: Evaluate whether causal trend denoising reduces false breakouts in SHFE gold (AU) 5-minute CTA strategies while accounting for filter lag, turnover, transaction costs, and 2025/2026 holdout splits. Use when testing causal smoothing filters in CTA systems.
quantSkills:
  schema_version: "2.0.0"
  organization: quantskills
  organization_url: https://github.com/quantskills
  repository: skill-lsy-q27-causal-trend-denoising-cta
  repository_url: https://github.com/quantskills/skill-lsy-q27-causal-trend-denoising-cta
  project_type: skill
  license: GPL-3.0-only
  maintainer: LiangShuYuan / 熊出来没
  catalog:
    category: "05"
    subcategory: 05.strategy-signal
  workflow:
    primary_stage: backtesting
    workflow_stages:
    - feature-engineering
    - backtesting
    - evaluation
  tags:
  - cta
  - causal-filtering
  - trend-denoising
  - gold-futures
  - false-breakout
  requires: []
  summary_zh: 在沪金 AU 5 分钟 CTA 策略上检验因果趋势去噪能否减少假突破，综合评估滞后、换手与扣费后跨期表现。
  summary_en: Evaluates whether causal trend denoising reduces SHFE gold (AU) 5-minute CTA false breakouts net of lag, turnover, and fees.
  status: active
  validation_level: listed
  maintainer_type: community
  platforms:
  - cursor
  - claude-code
  - codex
  - hermes
  - openclaw
  interface:
    mode: natural-language
---

# 因果趋势去噪能否减少CTA假突破 (`skill-lsy-q27-causal-trend-denoising-cta`)

> **量枢院（LiangShuYuan）社区共创项目** · 期次：`LSY-04` · 任务编号：`LSY04-Q27` · 成员作者：**熊出来没**

## 定位与适用场景

- **中文简介**：在沪金 AU 5 分钟 CTA 策略上检验因果趋势去噪能否减少假突破，综合评估滞后、换手与扣费后跨期表现。
- **English Summary**: Evaluates whether causal trend denoising reduces SHFE gold (AU) 5-minute CTA false breakouts net of lag, turnover, and fees.
- **触发与适用场景**：Evaluate whether causal trend denoising reduces false breakouts in SHFE gold (AU) 5-minute CTA strategies while accounting for filter lag, turnover, transaction costs, and 2025/2026 holdout splits. Use when testing causal smoothing filters in CTA systems.

## 仓库入口与结构

核心文档与证据入口：

- [`README.md`](README.md)
- [`README.en.md`](README.en.md)
- [`REPORT.md`](REPORT.md)
- [`EVIDENCE-INDEX.md`](EVIDENCE-INDEX.md)
- [`DATA_OMITTED.md`](DATA_OMITTED.md)
- [`成果说明.md`](成果说明.md)

主要目录：`gold/`、`original-indexes/`、`platform-evidence/`

## 多端运行时兼容（5 Runtimes）

| 运行时 | 加载入口 | 说明 |
|---|---|---|
| Claude Code | 根目录 `SKILL.md` | 直接读取声明、仓库文档与脚本目录 |
| Codex | 根目录 `SKILL.md` | 作为规范入口指导任务执行与复现 |
| Cursor | 根目录 `SKILL.md` | 结合仓库规则与脚本运行研究流程 |
| Hermes | 根目录 `SKILL.md` | 便携加载并遵守下方风险边界约束 |
| OpenClaw | 根目录 `SKILL.md` | 按声明的分类与工作流阶段调用 |

## 风险边界、社区声明与开源协议

- **数据来源（Data Source）**：SHFE AU specific-contract 5-minute/1-minute futures prices and exchange fee schedules from PandaData (large raw caches omitted per `DATA_OMITTED.md`).
- **核心假设（Assumptions）**：Causal filter calculations use only observations at or before each bar close; contract rolls follow the archived dominant-contract mapping.
- **关键参数（Parameters）**：5-minute bar interval, frozen breakout lookbacks, causal denoising filter cutoffs, AU exchange fee tables, and 2025/2026 split windows.
- **适用限制（Limitations）**：Empirical scope is limited to SHFE gold (AU) at 5-minute resolution under frozen parameters; prospective live execution receipts remain pending.
- **风险边界（Risk Boundary）**：Intraday futures CTA strategies incur slippage, overnight gap risk, and leverage exposure; this study is strictly for research and methodology review.
- **研究与教育用途 / 非投资建议**：本项目仅用于量化研究与教育学习，**不构成任何投资建议**、交易推荐或收益承诺；历史回测与样本分析不代表未来表现。
- **社区项目声明**：本项目为量枢院（PandaAI 生态下的 AI 量化研究共创社区，非 QuantSkills 下属机构）成员 **熊出来没** 贡献的 QuantSkills 社区项目（Community Project），未宣称获得 QuantSkills 官方认证或背书。
- **开源协议**：[GNU GPL-3.0-only](LICENSE)
