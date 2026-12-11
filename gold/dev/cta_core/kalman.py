"""前向局部水平 Kalman（协议 v2 §6，q=Q/R=0.1 固定，纯逐根，无未来数据）。

递推（R 归一化为 1）：首根 m=C0, p=1（只初始化）；
其后 p_pred=p+q; k=p_pred/(p_pred+1); m=m+k*(C-m); p=(1-k)*p_pred。
"""


class LocalLevelKalman:
    """m0=C0, p0=1；首根只初始化不重复 update。"""

    Q = 0.1

    def __init__(self):
        self.reset()

    def reset(self):
        self.m = None
        self.p = None
        self.n = 0  # 已观测根数（首根记第1根）

    def step(self, close):
        """输入第 n 根收盘，返回 (m, p)。逐根因果，只用当前及过去。"""
        c = float(close)
        self.n += 1
        if self.m is None:
            self.m = c
            self.p = 1.0
            return self.m, self.p
        p_pred = self.p + self.Q
        k = p_pred / (p_pred + 1.0)
        self.m = self.m + k * (c - self.m)
        self.p = (1.0 - k) * p_pred
        return self.m, self.p

    def batch(self, closes):
        """串行调用同一 step 逻辑（非独立向量化实现）。"""
        return [self.step(c) for c in closes]
