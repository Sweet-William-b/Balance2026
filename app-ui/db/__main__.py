"""``python -m db`` 的入口。

★ 为什么不用 ``python -m db.migrate``
    ``db/__init__.py`` 会导入 ``.migrate``（这样业务代码可以直接
    ``from db import bootstrap``）。于是 ``python -m db.migrate`` 会让该模块
    先作为 ``db.migrate`` 被加载、再作为 ``__main__`` 执行一次，Python 会给出：

        RuntimeWarning: 'db.migrate' found in sys.modules after import of
        package 'db', but prior to execution of 'db.migrate'

    把入口放在 ``__main__.py`` 就绕开了这个问题 —— 它不在 ``__init__``
    的导入链里。

用法::

    python -m db                    # 建库 / 升级
    python -m db --status           # 只看当前版本与待应用项
    python -m db --backup           # 只做一次备份
    python -m db --db <路径>        # 指定库文件
"""

from .migrate import main

if __name__ == "__main__":
    raise SystemExit(main())
