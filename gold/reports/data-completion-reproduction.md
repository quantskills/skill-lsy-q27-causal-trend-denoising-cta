# 黄金补充数据：离线复跑入口

这份说明由外部交付观察者整理。四个运行脚本、数据查询及导出由 QuantStudio 真实会话执行；原始输入输出见 原 `gold/evidence/data-completion/native-events.jsonl`（见 DATA_OMITTED.md）。无需安装依赖或联网，使用已核验的 `/opt/anaconda3/bin/python3`（Python 3.12，标准库）。

## 一次复跑并核验十个输出

以下命令从已保存输入读取，输出只写入新的临时目录，不覆盖交付数据。四个脚本只适用于本次冻结快照；源数据变化后须重新核验，不能通过重建哈希掩盖差异。

```bash
cd /Users/dmiwu/Documents/QuantSkills/cta-causal-denoising/gold
au_replay_out="$(mktemp -d)"
for au_replay_script in repro_gap_1m repro_fees repro_daily_compare repro_merge_grid; do
  /opt/anaconda3/bin/python3 "data/supplement/repro/$au_replay_script.py" "$au_replay_out" || exit 1
done
/opt/anaconda3/bin/python3 - "$au_replay_out" <<'PY'
from pathlib import Path
import sys, hashlib
out = Path(sys.argv[1])
names = [
    'supplement-gap-bars-derived-1m.csv', 'gap-1m-derivation-analysis.json',
    'au-exchange-fees-by-date.csv', 'au-dominant-fee-index-192d.csv',
    'fee-full-reconciliation.json', 'fee-index-192d-meta.json',
    'independent-daily-comparison.csv', 'merged-contract-bars-v1.csv',
    'mapped-candidate-bars-v2.csv', 'supplement-manifest.json',
]
for name in names:
    expected = Path('data/supplement') / name
    assert (out/name).read_bytes() == expected.read_bytes(), name
    print('IDENTICAL', name, hashlib.sha256(expected.read_bytes()).hexdigest())
print('PASS: 10/10 outputs byte-identical; output directory:', out)
PY
```

预期：330 根一分钟派生补充、35 根供应商原始五分钟补充；合并 24,069 根，前映射候选视图 192 日共 20,916 根；逐日网格 missing/extra 均为 0。费用 193 日、733 条可用合约记录，192 个有前映射日期有对应费用，五次换月两侧费用齐备。1 月 13 日仍取 AU2602@20，1 月 14 日才取 AU2604@10。日级对照 42 MATCH、0 MISMATCH；宽幅单根只能检查官方日范围，不能从日线证明五分钟价格路径。

## 使用与失败边界

- 使用 `data/supplement/mapped-candidate-bars-v2.csv` 读取条件化离线候选行情；`merged-contract-bars-v1.csv` 包含各合约预热和换月重叠，不能把总行数当活跃样本数。
- 按交易日、实际合约和开平类型查询 `au-exchange-fees-by-date.csv`；这是交易所一般投机费，套保费、账户实际扣费和模拟赛回执分别处理。现行模拟赛 1.5 倍规则不能倒推整个历史窗口实际扣费。
- `derived_from_1m` 和来源字段区分 330 根派生记录与 35 根供应商原五分钟记录。原 `data/clean` 保留；没有插值、跨合约补洞或改写历史行情。
- `historical_known_at` 留空。补齐离线行情不等于已经取得历史 feed 接收日志；不能把今天的获取时间当成历史上已知时间。
- 主力映射的判定规则、历史发布时间及修订记录仍未取得。前映射 `shift(1)` 是约定，不能替代 PIT 证据。用户提供的最新接口文档核验结论见补数报告。
- 正式协议仍为 DRAFT，本次未计算策略收益或执行委托。缺少映射 PIT/接收证据时，不能将这份离线数据交付称为正式无泄漏回测已经就绪。

来源、逐笔补充、独立探针及当前交付文件哈希见 [补数报告](data-completion.md) 与 原 `gold/evidence/data-completion/delivery-index.csv`（见 DATA_OMITTED.md）。
