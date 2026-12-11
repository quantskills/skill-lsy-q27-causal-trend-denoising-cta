# 缺行情守卫复跑说明（2026-10-26）

环境：macOS、Asia/Shanghai、Python 3.12.4，解释器 `/opt/anaconda3/bin/python3`；使用现有依赖，无联网、安装或比赛账户要求。默认项目根为下方绝对路径；环境变量CTA_GOLD可指向具有相同相对目录的完整项目副本。

## 新入口与绿色流程

新入口为 `execution-guard-v1/run_guarded.py`。原backtest/入口保留，未自动替换成新守卫；后续使用需明确选择新入口。下面的独立bash进程会在任一步失败时停止：

```bash
bash <<'CTA_RUN'
set -e
CTA_GOLD="${CTA_GOLD:-/Users/dmiwu/Documents/QuantSkills/cta-causal-denoising/gold}"
CTA_PY=/opt/anaconda3/bin/python3
cd "$CTA_GOLD/execution-guard-v1"
"$CTA_PY" -m unittest test_guarded_runner -v
"$CTA_PY" run_guarded.py
cd "$CTA_GOLD/dev"
"$CTA_PY" -m unittest discover -s tests -v
cd "$CTA_GOLD/backtest/tests"
"$CTA_PY" -m unittest test_backtest_synth -v
"$CTA_PY" - "$CTA_GOLD" <<'CTA_CHECK'
from pathlib import Path
import sys,hashlib,json
g=Path(sys.argv[1]);o=g/'execution-guard-v1/out'
names=['signals.csv','fills.csv','trades.csv','equity.csv','labels.csv','matches.csv','metrics.json','pairs.csv','common_events.csv','events.csv','segment_metrics.csv','matches_overall.csv']
for n in names:
    assert (o/n).read_bytes()==(g/'backtest/out'/n).read_bytes(),n
m=json.loads((o/'manifest.json').read_text())
assert m['single_run'] is False
assert set(m['outputs'])=={p.name for p in o.iterdir() if p.is_file() and p.name!='manifest.json'}
for n,h in m['outputs_sha256'].items():
    assert hashlib.sha256((o/n).read_bytes()).hexdigest()==h,n
print('PASS: 12 data outputs identical; metadata inventory and SHA verified')
CTA_CHECK
CTA_RUN
```

预期：新26项、旧76项和25项均通过，绿色流程退出0；12个数据输出与原结果逐字节一致。run_guarded内部已执行postprocess，无需再执行一遍。两份manifest是运行实例元数据，其时间/路径会随重放变化，单独核对SHA和语义，不要求与原版字节一致。

## 旧缺陷对照：单独执行，预期失败

```bash
cd /Users/dmiwu/Documents/QuantSkills/cta-causal-denoising/gold/execution-guard-v1
/opt/anaconda3/bin/python3 -m unittest test_old_class_silent_RED -v
```

此命令**预期退出1**，且只有“Exception not raised”这一需求AssertionError。它验证原冻结class的缺陷仍存在于保留对照中，不是绿色流程失败。不要用跳过、expectedFailure或忽略任意错误来掩盖；导入/语法等其它错误也不能充当有效RED。red-guard-pre-impl.log的导入错误和PRE_EXIT=0管道尾状态仅为历史过程记录，有效行为RED见red-old-class.log。

## 输入、输出与边界

原core/runner/driver、数据及历史out只读。冻结输入SHA见evidence/execution-guard-v1/frozen-inputs-sha.json；全体旧1131文件基准见observer-start.json。新守卫和wrapper代码SHA在新out/guard-manifest.json以及manifest.wrapper中记录。

预期首bar表从冻结交易日历前驱和grid_audit.expected_for计算，保存至evidence/execution-guard-v1/expected-roll-first-bar.json。它不是从已见行情的第一根反推，也不证明历史映射发布时间。首bar标签为收盘时间，假设开盘为标签前5分钟。

新输出仅写execution-guard-v1/out；metadata先写guard-manifest，再统一写manifest输出清单和SHA（排除manifest自身）。原始命令、日志、索引与平台原稿位于evidence/execution-guard-v1；原生I/O和完整交付清单见delivery-index.csv。

本守卫要求完整回放输入及调用方提供的预期表，只检查本轮声明的换月首报价条件；不是在线逐bar执行器或通用行情清洗器。未来场景/日历与数据窗口需重新登记，不能沿用固定五日表泛化。柜台接受、成交、队列延迟/部分成交、实际扣费和PIT仍待核验。
