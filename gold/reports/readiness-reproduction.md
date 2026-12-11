# 黄金补证阶段：离线复跑与校验

解释器：`/opt/anaconda3/bin/python3`（Python3.12，标准库）。从副本运行，避免覆盖已交付记录。原始来源、抓取时间、HTTP状态和指纹见`evidence/readiness-closure/*.fetch-meta.json`；本轮已有6次实际抓取，不需为了复跑重复联网。

## 1. 副本运行离线审计和跨合约回归

```bash
cta_audit_copy=$(mktemp -d)
cp -R /Users/dmiwu/Documents/QuantSkills/cta-causal-denoising/gold "$cta_audit_copy/gold"
cd "$cta_audit_copy/gold/evidence/readiness-closure"
/opt/anaconda3/bin/python3 grid_audit.py
/opt/anaconda3/bin/python3 observer-grid-probe.py "$PWD/grid_audit.py"
```

预期：脚本及探针exit0；普通日111根、仅日盘45根；活跃合约110根、非活跃补洞1根时仍计110根，缺1根、额外0。首行无前日依据显式拒绝；20260105没有前映射，观测代理只作质量审计并排除交易评价。

## 2. 在同一终端继续逐段对账

```bash
/opt/anaconda3/bin/python3 - <<'PYCODE'
import json,csv
mine=json.load(open('grid-audit-output.json'))['gap_days']
obs=json.load(open('observer-expected-gap-grid.json'))['rows']
for o in obs:
    m=mine[o['trading_date']]
    assert (m['contract'],m['expected_n'],m['actual_n'],m['missing_n'],len(m['extra_bars'])) == (o['contract'],o['expected'],o['actual'],o['missing'],o['extra'])
    assert [(s['first'],s['last'],s['n']) for s in m['missing_segments']] == [(s['first'],s['last'],s['count']) for s in o['missing_blocks']]
assert sum(o['missing'] for o in obs)==365
rows=list(csv.DictReader(open('grid-audit-counts.csv')))
normal=[x for x in rows if x['date'] not in [o['trading_date'] for o in obs] and 'EXCLUDED' not in x['mapping_basis']]
assert len(normal)==187
assert all(int(x['missing'])==int(x['extra'])==0 for x in normal)
print('RECONCILED: 5 gap dates, 365 missing bars, 187 mapped normal dates; first date excluded')
PYCODE
```

## 3. 验证原交付文件索引

```bash
cd /Users/dmiwu/Documents/QuantSkills/cta-causal-denoising/gold/evidence/readiness-closure
/opt/anaconda3/bin/python3 - <<'PYCODE'
from pathlib import Path
import csv,hashlib
root=Path.cwd().parents[1]
rows=list(csv.DictReader(open('delivery-index.csv')))
for row in rows:
    p=root/row['path']
    assert p.is_file(),str(p)
    assert hashlib.sha256(p.read_bytes()).hexdigest()==row['sha256'],str(p)
print('INDEX VERIFIED',len(rows))
PYCODE
```

不要重新生成索引以掩盖差异；发现哈希不同时先定位变化。若未来需要重新抓取网页，先在新副本中从gold目录调用fetch_one.sh并使用新的输出名，保留旧响应；网页变化不能倒推首次发布日期。现行赛事倍率1.5不等于真实AU各合约历史费率，离线缺失时点不等于actual_known_at。本次没有下载补齐行情、下单或算策略收益。
