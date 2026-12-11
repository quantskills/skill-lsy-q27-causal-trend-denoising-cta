"""共用策略规则（协议 v2 §5，两组唯一区别是 X 的来源）。

参数固定 20/60/10/120，不为测试改值。比较均为严格不等式（等于边界不触发）。
通道与退出窗口不含当前根；SMA 含当前根（60 个值），比较为价格水平而非斜率。
"""

from dataclasses import dataclass

FLAT, LONG, SHORT = 0, 1, -1
NONE, ENTER_LONG, ENTER_SHORT, EXIT_LONG, EXIT_SHORT = (
    "NONE", "ENTER_LONG", "ENTER_SHORT", "EXIT_LONG", "EXIT_SHORT")


@dataclass(frozen=True)
class RuleParams:
    channel: int = 20
    sma: int = 60
    exit_channel: int = 10
    warmup: int = 120


def evaluate(xs, position, count, params=RuleParams()):
    """xs: X 序列（含当前根）；count: 该合约自上次指标重置以来的观测根数（当前根计入）。

    只返回动作；持仓变化只能由 engine 的模拟成交产生。
    """
    if count < params.warmup:
        return NONE
    cur = xs[-1]
    if position == LONG:
        if cur < min(xs[-(params.exit_channel + 1):-1]):
            return EXIT_LONG
        return NONE
    if position == SHORT:
        if cur > max(xs[-(params.exit_channel + 1):-1]):
            return EXIT_SHORT
        return NONE
    # FLAT：空仓才入场；先退出不在同根反手（持仓分支已先行返回）
    if len(xs) < params.channel + 1 or len(xs) < params.sma:
        return NONE
    if cur > max(xs[-(params.channel + 1):-1]) and cur > sum(xs[-params.sma:]) / params.sma:
        return ENTER_LONG
    if cur < min(xs[-(params.channel + 1):-1]) and cur < sum(xs[-params.sma:]) / params.sma:
        return ENTER_SHORT
    return NONE
