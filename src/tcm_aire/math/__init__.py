"""M2 中医数学研究库：纯函数，无 I/O，无全局状态。

子库：fuzzy（模糊集）、bayes（贝叶斯）、graph（图论）、dynamics（动力系统）、stats（统计检验）。
"""

from . import bayes, dynamics, fuzzy, graph, stats

__all__ = ["bayes", "dynamics", "fuzzy", "graph", "stats"]
