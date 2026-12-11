"""真实数据适配器（开发草案，非上线声明）。

- 有界前缀加载：保留原始 OHLC；open_time = 收盘标签 - 5min（naive 按 Asia/Shanghai 解释）；
  bar_id 从 1 顺序分配；读满 max_bars 或越过 cutoff 立即停。
- 缺口只接受显式 GapRecord：gap_id 唯一、contract、gap_type、affected_from（适用范围起点=
  恢复首根 open_time）、known_at、reason、source。
  * 附着条件：同合约、known_at <= bar.open_time、bar.open_time >= affected_from；
    每条记录只消费一次（附着于满足条件的首根，不逐根重复 reset）；
    晚知标记只影响其首次可知开盘起的 bar，不重写更早 Bar（流式单向）。
  * known_at=None 即"未知"，绝不视为已知；只可进离线审计侧表；
    build_engine_feed 遇到未知 known_at → GapKnowabilityError（fail closed，不运行交易模拟）。
- 时区：naive 一律按 Asia/Shanghai；naive 与 aware 混用 → ValueError；
  aware 必须统一 +08:00。
- active-coverage-audit.csv 属事后审计：只生成离线质量侧表（known_at 恒空、source 标
  post_hoc_only），整日/部分日标签不得提前用作开盘交易决定。
"""
import csv
from datetime import datetime, timedelta

SHANGHAI_OFFSET = "+08:00"


class GapKnowabilityError(Exception):
    """缺口可知时刻不可靠 → fail closed，不生成交易模拟流。"""


def _parse(ts):
    return datetime.fromisoformat(ts)


def _aware(ts):
    return datetime.fromisoformat(ts).tzinfo is not None


class GapRecord:
    def __init__(self, gap_id, contract, gap_type, affected_from, known_at, reason, source):
        if not gap_id:
            raise ValueError("gap_id required")
        if gap_type not in ("complete", "partial"):
            raise ValueError("gap_type must be complete|partial")
        self.gap_id = gap_id
        self.contract = contract
        self.gap_type = gap_type
        self.affected_from = affected_from
        self.known_at = known_at
        self.reason = reason
        self.source = source


class _AdapterBar:
    __slots__ = ("bar_id", "contract", "open_time", "close_time",
                 "open", "high", "low", "close", "gap")

    def __init__(self):
        self.gap = None  # 引擎兼容：缺口标记由 build_engine_feed 附着

    def __repr__(self):
        return f"AdapterBar({self.bar_id},{self.contract},{self.close_time})"


class DataAdapter:
    def _check_max_bars(self, max_bars):
        # bool 是 int 子类，必须显式排除；防无界加载
        if isinstance(max_bars, bool) or not isinstance(max_bars, int) or max_bars < 1:
            raise ValueError("max_bars must be a positive int (no unbounded loads)")

    def load_prefix(self, path, max_bars, cutoff):
        self._check_max_bars(max_bars)
        cutoff_dt = _parse(cutoff)  # 解析后比较：'T'/' ' 分隔同一时刻等价
        bars = []
        with open(path, newline="") as f:
            for r in csv.DictReader(f):
                ct = _parse(r["datetime"])
                if ct > cutoff_dt:
                    break
                b = _AdapterBar()
                b.bar_id = len(bars) + 1
                b.contract = r["symbol"]
                b.open_time = (ct - timedelta(minutes=5)).isoformat()
                b.close_time = ct.isoformat()
                b.open, b.high, b.low, b.close = (float(r["open"]), float(r["high"]),
                                                  float(r["low"]), float(r["close"]))
                bars.append(b)
                if len(bars) == max_bars:
                    break
        return bars

    # ---- 时区与可知时刻 ----
    def timezones_consistent(self, a, b):
        ta, tb = _aware(a), _aware(b)
        if ta != tb:
            raise ValueError("mixed naive/aware datetimes rejected (Asia/Shanghai only)")
        if ta and datetime.fromisoformat(a).utcoffset().total_seconds() != 8 * 3600:
            raise ValueError("aware datetimes must be +08:00 (Asia/Shanghai)")
        if tb and datetime.fromisoformat(b).utcoffset().total_seconds() != 8 * 3600:
            raise ValueError("aware datetimes must be +08:00 (Asia/Shanghai)")
        return True

    def is_known(self, rec):
        return rec.known_at is not None

    # ---- 交易模拟流（fail closed） ----
    def build_engine_feed(self, bars, gap_records):
        ids = [g.gap_id for g in gap_records]
        if len(ids) != len(set(ids)):
            raise ValueError("duplicate gap_id rejected")
        for g in gap_records:
            if not self.is_known(g):
                raise GapKnowabilityError(
                    f"gap {g.gap_id}: unknown known_at → fail closed (offline audit only)")
        pending = list(gap_records)
        for bar in bars:
            marker = None
            still = []
            bar_ot = _parse(bar.open_time)
            for g in pending:
                self.timezones_consistent(bar.open_time, g.known_at)
                known_ok = _parse(g.known_at) <= bar_ot  # 解析后比较，非字符串
                af_ok = True
                if g.affected_from is not None:
                    self.timezones_consistent(bar.open_time, g.affected_from)
                    af_ok = bar_ot >= _parse(g.affected_from)
                if (g.contract == bar.contract and af_ok and known_ok):
                    marker = g.gap_type  # 只消费一次
                else:
                    still.append(g)
            pending = still
            yield bar, marker

    # ---- Engine 桥接（显式接线：marker 必须落到 Bar.gap，而非只验数组） ----
    def engine_bars(self, bars, gap_records):
        """把 build_engine_feed 的 (bar, marker) 显式桥接为 engine.Bar(gap=marker)。

        调用端不得只消费 marker 数组就声称引擎已接线；未知 known_at 在首个
        next() 前即 GapKnowabilityError（不启动模拟）。
        """
        from cta_core.engine import Bar  # 延迟导入，保持适配器可独立加载
        for bar, marker in self.build_engine_feed(bars, gap_records):
            yield Bar(bar_id=bar.bar_id, contract=bar.contract,
                      open_time=bar.open_time, close_time=bar.close_time,
                      open=bar.open, close=bar.close, gap=marker)

    # ---- 事后审计侧表（离线，不可喂交易） ----
    def audit_side_table(self, active_audit_csv):
        rows = []
        with open(active_audit_csv, newline="") as f:
            for r in csv.DictReader(f):
                status = r["status"]
                if status not in ("MISSING", "PARTIAL_ANOMALY",
                                  "DAY_SESSION_ONLY_HOLIDAY_PENDING_VERIFY",
                                  "FIRST_DAY_NO_PRIOR_MAPPING"):
                    continue
                gt = {"MISSING": "complete",
                      "PARTIAL_ANOMALY": "partial"}.get(status)
                rows.append({
                    "gap_id": f"audit-{r['date']}-{status}",
                    "contract": r["pit_effective_symbol"] or "UNKNOWN",
                    "gap_type": gt or "not_a_source_gap",
                    "affected_from": None,
                    "known_at": None,  # 事后审计恒无可知时刻 → 永不喂交易
                    "reason": f"active-audit:{status}:bars={r['active_contract_rows']}",
                    "source": "post_hoc_only:active-coverage-audit.csv",
                    "date": r["date"], "status": status})
        return rows
