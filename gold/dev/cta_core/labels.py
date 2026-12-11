"""事后评价器（开发草案）：假突破标签 + 滞后匹配。标签只用于事后评价，不能传入策略。

假突破标签（协议 v2 §7）：
- 事件 = 冻结基线 entry：同合约同连续段的 bar 索引 t、当时前20根通道边界 B；
- long：t+1..t+5 任一 C<=B；short：任一 C>=B（等号计入）；
- 索引必须恰好是 t+1..t+5（连续预期 bar），缺号不得拿第6根补第5根；
- 未来不足5根、跨缺口/换月（合约或段变化）→ UNEVALUABLE（保守完整窗口：即使前面
  已回穿，后续五根不完整也不记已评估）；NaN 永不计成功；NaN 边界/时刻 → LabelError。

滞后匹配：
- 基线按 (t, event_id) 稳定排序（乱序输入稳定排序并记录规则）；
- 候选 = 未使用、同合约、同段、同方向、f.t ∈ [t, t+5]；取最早，一对一、不择优、不跨段；
- lag = 共同连续段 bar 索引差（非列表序号、非墙钟分钟）；
- 流内重复 event_id 拒绝（两流 id 各自独立）；NaN/负 lag 拒绝；
- 空匹配报告"无滞后"（None），不得报告 0 滞后；
- 分位数口径：线性插值，rank=(n-1)q。
"""
import math
from dataclasses import dataclass, field


class LabelError(Exception):
    pass


@dataclass(frozen=True)
class EntryEvent:
    event_id: str
    contract: str
    direction: int   # +1 long / -1 short
    t: int           # 共同连续段内 bar 索引
    boundary: float  # 当时前20根通道边界 B
    segment: int = 0


@dataclass
class LabelResult:
    event_id: str
    label: str       # FALSE_BREAKOUT | NO_RETURN | UNEVALUABLE
    reason: str = ""


@dataclass
class MatchResult:
    lags: list
    unmatched_baseline: list
    unmatched_filtered: list
    rule: str = ""
    pairs: list = field(default_factory=list)  # (baseline_id, filtered_id, lag) 逐笔追溯


def _check_event(e, allow_dir=True):
    if isinstance(e.t, bool) or not isinstance(e.t, int) or e.t < 0:
        raise LabelError(f"invalid bar index t for {e.event_id}")
    if not math.isfinite(e.boundary):
        raise LabelError(f"non-finite boundary for {e.event_id}")  # ±inf/NaN 均拒绝
    if allow_dir and e.direction not in (1, -1):
        raise LabelError(f"invalid direction for {e.event_id}")


def label_false_breakouts(events, bars_view):
    """bars_view.at(i) -> (close, contract, segment) | None（缺号=None）。"""
    ids = [e.event_id for e in events]
    if len(ids) != len(set(ids)):
        raise LabelError("duplicate event_id in label batch rejected")
    out = {}
    for e in events:
        _check_event(e)
        res = LabelResult(e.event_id, "UNEVALUABLE", "")
        closes = []
        ok = True
        for i in range(e.t + 1, e.t + 6):  # 恰好 t+1..t+5，缺号不得后补
            row = bars_view.at(i)
            if row is None:
                res.reason = "incomplete_future_5"
                ok = False
                break
            c, contract, segment = row
            if contract != e.contract or segment != e.segment:
                res.reason = "cross_segment_or_contract"
                ok = False
                break
            if isinstance(c, float) and not math.isfinite(c):  # NaN/±inf 永不计成功
                res.reason = "non_finite_close"
                ok = False
                break
            closes.append(c)
        if not ok:
            out[e.event_id] = res
            continue
        if e.direction == 1:
            hit = any(c <= e.boundary for c in closes)
        else:
            hit = any(c >= e.boundary for c in closes)
        res.label = "FALSE_BREAKOUT" if hit else "NO_RETURN"
        out[e.event_id] = res
    return out


def _validate_stream(events, name):
    ids = [e.event_id for e in events]
    if len(ids) != len(set(ids)):
        raise LabelError(f"duplicate event_id in {name} stream")
    for e in events:
        _check_event(e)


def match_lags(baseline, filtered):
    _validate_stream(baseline, "baseline")
    _validate_stream(filtered, "filtered")
    rule = "sorted_by:(t,event_id)_stable"
    base = sorted(baseline, key=lambda e: (e.t, e.event_id))
    filt = sorted(filtered, key=lambda e: (e.t, e.event_id))
    # 注意：f.t < b.t 的滤波事件是合法未匹配候选（历史事件不得拒绝）
    used = set()
    pairs = []
    lags, unmatched_b = [], []
    for b in base:
        pick = None
        for j, f in enumerate(filt):
            if j in used:
                continue
            if (f.contract == b.contract and f.segment == b.segment
                    and f.direction == b.direction
                    and b.t <= f.t <= b.t + 5):
                if f.t < b.t:
                    raise LabelError("negative lag rejected")
                pick = j
                break  # 升序中首个即最早：不择优
        if pick is None:
            unmatched_b.append(b.event_id)
        else:
            used.add(pick)
            lags.append(filt[pick].t - b.t)
            pairs.append((b.event_id, filt[pick].event_id, filt[pick].t - b.t))
    unmatched_f = [filt[j].event_id for j in range(len(filt)) if j not in used]
    return MatchResult(lags=lags, unmatched_baseline=unmatched_b,
                       unmatched_filtered=unmatched_f, rule=rule, pairs=pairs)


def lag_stats(result):
    lags = sorted(result.lags)
    n = len(lags)
    n_b = n + len(result.unmatched_baseline)
    n_f = n + len(result.unmatched_filtered)
    coverage = (n / n_b) if n_b > 0 else None  # 匹配数/总基线；空分母 None
    base = {"n_match": n, "n_baseline": n_b, "n_filtered": n_f,
            "coverage": coverage, "p90_method": "linear_rank_(n-1)q",
            "unmatched_baseline": len(result.unmatched_baseline),
            "unmatched_filtered": len(result.unmatched_filtered),
            "pairs": list(result.pairs)}
    if n == 0:
        return {**base, "median": None, "p90": None}  # 空匹配不报告 0 滞后
    def pct(q):
        rank = (n - 1) * q
        lo = int(math.floor(rank))
        hi = min(lo + 1, n - 1)
        frac = rank - lo
        return lags[lo] + frac * (lags[hi] - lags[lo])
    return {**base, "median": pct(0.5), "p90": pct(0.9)}


def label_summary(results):
    """分母汇总：可评价/不可评价/假突破数及率（false_rate 分母=可评价）。"""
    n = len(results)
    unev = sum(1 for r in results.values() if r.label == "UNEVALUABLE")
    ev = n - unev
    fb = sum(1 for r in results.values() if r.label == "FALSE_BREAKOUT")
    return {"n_events": n, "evaluable": ev, "unevaluable": unev,
            "false_breakout": fb, "no_return": ev - fb,
            "false_rate": (fb / ev) if ev > 0 else None}
