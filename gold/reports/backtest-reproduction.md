# AU 回测复跑说明（2026-10-26）

固定快照工作流；不联网、不安装、不读私有账户、不下单。平台版本原文保留在 evidence/backtest/platform-originals/。默认Anaconda Python3.12.4，只用标准库；图为外部已有产物，复跑交易计算不需要matplotlib。

## 建议执行：新临时目录重建项目

以下脚本从当前项目复制23份冻结输入、2份冻结协议/配置、共用核心及入口必需文件，在全新临时目录执行run_real.py和postprocess.py，不覆盖原结果；其日志JSON保存在本批observer-isolated-replay.json。独立核验重算已有输出，不调参数。

```bash
/opt/anaconda3/bin/python3 /Users/dmiwu/Documents/QuantSkills/cta-causal-denoising/gold/evidence/backtest/observer-replay.py
/opt/anaconda3/bin/python3 /Users/dmiwu/Documents/QuantSkills/cta-causal-denoising/gold/evidence/backtest/observer-ledger-tests.py
cd /Users/dmiwu/Documents/QuantSkills/cta-causal-denoising/gold/dev
/opt/anaconda3/bin/python3 -m unittest discover -s tests -v
cd /Users/dmiwu/Documents/QuantSkills/cta-causal-denoising/gold/backtest
/opt/anaconda3/bin/python3 -m unittest discover -s tests -v
```

脚本会打印新临时项目绝对路径并校验12份确定性输出：signals/fills/trades/equity/labels/matches/metrics/pairs/common_events/events/segment_metrics/matches_overall。manifest实例时间和cwd不同，不要求字节相同；python/platform/inputs/ranges/code_sha256五项语义相同。run_real的manifest在该入口阶段记录输出，postprocess随后产生的汇总及历史manifest副本由最终delivery-index.csv统一覆盖哈希，不能误称全部由入口manifest冻结。

## 输入与口径

输入根为本项目gold/。baseline23文件清单在evidence/backtest/inputs-sha256-baseline.json；本轮协议及机器配置SHA在freeze-sha256.json。数据来源和费用证据见data-completion.md；main-contract-map.csv的shift1不是历史发布时间证明。grid_audit.py为必需只读依赖，最小重建脚本会复制，漏复制会在导入时失败。

run_real.py --outdir <新目录> 可自定义输出目录；postprocess.py需要同一个--outdir。它们按脚本所在位置定位gold输入，不能只移动脚本不带依赖。原目录backtest/out/留存主输出，不建议覆盖；manifest-run1.json为历史实例，不参与12份数据字节一致的要求。

原生错误日志、每次工具输入输出与平台测试日志在evidence/backtest/；独立探针和复跑在observer-*。首次TypeError真实原输出已从原生日志恢复，见native-first-typeerror.txt；不以tee的退出状态掩盖Python失败。独立测试曾因错误cwd导入失败，留存observer-test-replay.initial-wrong-cwd.json，正确cwd复跑76/25/4全部通过。

失败即停止：冻结或输入SHA变化、192日网格差集非零、OHLC不一致、非有限价格、真实合约开平费缺失、换月旧报价缺失。此为固定输入工作流，不保证任意新数据适配；新窗口/规则应另行预注册。未来known_at/PIT/真实撮合未验证；不能用于实盘决策或冒充模拟赛核验。最终DeepSeek Flash评审、负责人Q/V与行政回执继续待办。
