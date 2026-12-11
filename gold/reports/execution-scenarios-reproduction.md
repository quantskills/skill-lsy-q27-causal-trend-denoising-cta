# 执行场景核验复跑说明（2026-10-26）

本轮是受限离线核验。冻结账本有一个已知需求失败；以下审计和合成测试均应退出1，不应通过忽略失败或expectedFailure转绿。无须联网、登录、比赛账户或安装依赖。

## 环境与命令

macOS，Asia/Shanghai；实际解释器 `/opt/anaconda3/bin/python3`，Python 3.12.4。在完整项目目录复跑：

```bash
set +e
cd /Users/dmiwu/Documents/QuantSkills/cta-causal-denoising/gold/execution-checks
EX_PY=/opt/anaconda3/bin/python3
"$EX_PY" audit_scenarios.py
EX_AUDIT_STATUS=$?
printf 'audit_exit=%s\n' "$EX_AUDIT_STATUS"
"$EX_PY" -m unittest test_execution_scenarios -v
```

预期：审计24PASS/1FAIL/1NOT_VERIFIED；9项合成测试8通过、1失败。唯一失败为 `test_missing_new_contract_first_bar_fail_closed`（期待显式报错，实际静默返回）；这是有效负结果，不能声称执行验收通过。最终记录的命令输出见audit-run.log、synth-scenarios-run.log及observer-replay-verification.json。

## 输入与依赖

- 冻结backtest/runner.py，及其dev/cta_core中的规则、Kalman和标签模块。合成案例使用独立的小参数夹具，仅检验账本边界，不更改研究参数。
- backtest/out下signals.csv、fills.csv、trades.csv、events.csv、metrics.json。
- data/supplement下mapped-candidate-bars-v2.csv、au-exchange-fees-by-date.csv；reports/calendar-vs-map.csv。
- evidence/execution-scenarios/observer-missing-new-probe.json供审计记录失败；合成测试还会独立复现该需求失败。
- scope-and-inputs.json记录22项本批输入SHA；旧1043文件基准见observer-start.json。

## 输出与失败历史

程序位于execution-checks/audit_scenarios.py和test_execution_scenarios.py。审计会更新evidence/execution-scenarios/audit-results.json的实例时间；不更新策略、数据或backtest/out。重复执行比较分类、数值和唯一失败，运行时间不要求字节一致。

audit-run.log、synth-scenarios-run.log保存平台真实终版输出；各initial/iter/draft文件和native-tool-results保留早期字段/方向/夹具错误、版本锁失败及修正。测试代码的535594原生write因版本锁未落盘，其提案由观察者原样导出，再由真实平台工具复制并修正；不是外部伪造平台运行。

平台最终文稿留在platform-originals；后续观察者修正“设定一致”与“现实可成交”的措辞，并补充五次映射覆盖和独立复跑。最终文件SHA清单见delivery-index.csv和sha256-index.csv（索引自身排除）。

## 使用及失败边界

这组检查用于核对已冻结项目的离线账本，并暴露缺新合约bar时未明确拒绝的缺陷。原固定回测入口另有SHA、完整网格和价格对账；本轮未在旧实现上修复缺陷。

后续修复应另存版本、保留本次负结果、重跑受影响检查并核对原输出；当前不能宣称执行验收通过。零延迟、全部成交、拒单、部分成交、未知回执、实际手续费/保证金和模拟赛链路仍需柜台验证。主力映射历史PIT与feed known_at缺口仍在。
