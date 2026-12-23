[简体中文](README.md) | English

> **LiangShuYuan (量枢院) Community Contribution** · Contributor: **熊出来没** · Program: Cohort 4 (LSY-04) (`LSY04-Q27`)  
> [LiangShuYuan](https://lsy.quant789.com/) is an AI quantitative research co-creation community in the PandaAI ecosystem (independent of and not subordinate to QuantSkills). Full community showcase: [quantskills/LiangShuYuan](https://github.com/quantskills/LiangShuYuan).

# Causal Trend Denoising CTA Study Skill (AU)

A controlled CTA signal-processing study on SHFE gold (AU) 5-minute futures contracts evaluating whether causal trend denoising reduces false breakouts without losing excess return to filter lag and cost drag. Includes frozen backtest runners, baseline-only trade attribution, 2025 historical holdout and 2026 post-hoc continuity reports, and provenance manifests (`gold/`, `REPORT.md`, `EVIDENCE-INDEX.md`).

## Key Highlights

- Strictly causal denoising filters compared against an identical frozen CTA breakout baseline on real AU contracts.
- Jointly evaluates false-breakout reduction, entry/exit lag, turnover, net-of-fee returns, and trade-level attribution (`gold/baseline-only-attribution/`).
- Preserves lightweight code, reports, freeze audits, and platform excerpts while transparently documenting omitted raw cache files (`DATA_OMITTED.md`).

## Entrypoint & Repository Layout

- **Canonical Declaration**: [`SKILL.md`](SKILL.md)
- **Primary Chinese Documentation**: [`README.md`](README.md)

### Top-Level Files & Directories

- `gold/`
- `original-indexes/`
- `platform-evidence/`
- `.gitignore`
- `DATA_OMITTED.md`
- `EVIDENCE-INDEX.md`
- `LICENSE`
- `README.en.md`
- `README.md`
- `REPLAY-VERIFICATION.log`
- `REPORT.md`
- `REVIEW.md`
- `SHA256SUMS`
- `SKILL.md`
- `成果说明.md`

## Multi-Runtime Compatibility

| Runtime | Entrypoint | Notes |
|---|---|---|
| Claude Code | `SKILL.md` | Load the root declaration and inspect local docs/scripts |
| Codex | `SKILL.md` | Use root declaration and scripts for reproducible execution |
| Cursor | `SKILL.md` | Reference root declaration alongside repository workflows |
| Hermes | `SKILL.md` | Portable root declaration with explicit risk boundaries |
| OpenClaw | `SKILL.md` | Invoked by declared catalog category and workflow stage |

## Quant Risk & Methodological Boundaries

- **Data Source**: SHFE AU specific-contract 5-minute/1-minute futures prices and exchange fee schedules from PandaData (large raw caches omitted per `DATA_OMITTED.md`).
- **Assumptions**: Causal filter calculations use only observations at or before each bar close; contract rolls follow the archived dominant-contract mapping.
- **Parameters**: 5-minute bar interval, frozen breakout lookbacks, causal denoising filter cutoffs, AU exchange fee tables, and 2025/2026 split windows.
- **Limitations**: Empirical scope is limited to SHFE gold (AU) at 5-minute resolution under frozen parameters; prospective live execution receipts remain pending.
- **Risk Boundary**: Intraday futures CTA strategies incur slippage, overnight gap risk, and leverage exposure; this study is strictly for research and methodology review.

## Community Project Status & Disclaimer

- **Research & Education Only**: This repository is published strictly for quantitative research and education. It **does not constitute investment advice**, a solicitation, or a guarantee of future returns.
- **Community Project**: This is an independent community contribution from LiangShuYuan member **熊出来没** to the QuantSkills catalog (`maintainer_type: community`, `validation_level: listed`). It does not claim official QuantSkills verification or endorsement.
- **Third-Party Data**: Any external data accessed via PandaData or public sources remains subject to the respective provider's terms of use.

## License

This repository is licensed under the [GNU General Public License v3.0 only (GPL-3.0-only)](LICENSE).
