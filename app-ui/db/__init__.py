"""数据层。

对外只暴露数据库无关的接口，业务代码通过这里访问数据。

    from db import bootstrap, get_db, new_id, now_iso

    bootstrap()                       # 服务启动时建库 + 升级 + 触发器
    db = get_db()
    rows = db.query("SELECT ... FROM verification WHERE status = ?", ("draft",))

★ 数据库无关性
    ``connection.py`` 是唯一允许出现数据库专有语句的地方。
    ``models/`` 只写标准 SQL，``services/`` 不碰 SQL。
    等设计评审确定"是否分离部署"后，补一个 PostgresDatabase 即可，
    业务代码一行都不用改。
"""

from .connection import (
    BACKEND,
    DB_FILENAME,
    DatabaseError,
    SQLiteDatabase,
    connect,
    data_dir,
    default_db_path,
    get_db,
    set_db,
)
from .migrate import (
    MIGRATIONS,
    Migration,
    backup,
    backup_dir_for,
    bootstrap,
    current_version,
    ensure_triggers,
    migrate,
    pending,
    split_statements,
)
from .util import (
    LOCAL_TZ,
    date_only,
    new_id,
    now,
    now_iso,
    parse_iso,
    to_bool_int,
    to_iso,
)

__all__ = [
    # 连接
    "BACKEND",
    "DB_FILENAME",
    "DatabaseError",
    "SQLiteDatabase",
    "connect",
    "data_dir",
    "default_db_path",
    "get_db",
    "set_db",
    # 迁移
    "MIGRATIONS",
    "Migration",
    "backup",
    "backup_dir_for",
    "bootstrap",
    "current_version",
    "ensure_triggers",
    "migrate",
    "pending",
    "split_statements",
    # 工具
    "LOCAL_TZ",
    "date_only",
    "new_id",
    "now",
    "now_iso",
    "parse_iso",
    "to_bool_int",
    "to_iso",
]
