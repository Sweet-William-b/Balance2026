"""数据访问层（DAO）。

★ 规则：**只有这一层写 SQL**，而且只写标准 SQL（占位符统一用 ``?``）。
★ 规则：这一层**不做业务判断** —— "能不能停用""密码对不对"在 services/ 里。
"""

from . import accounts, audit, balance, corrections, tasks, verification, weights

__all__ = ["accounts", "audit", "balance", "corrections", "tasks",
           "verification", "weights"]
