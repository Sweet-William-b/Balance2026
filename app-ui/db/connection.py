"""数据库连接管理。

★ 本文件是整个项目里**唯一**允许出现数据库专有语句的地方（PRAGMA 等）。
  models/ 与 services/ 只能看到下面这套**数据库无关**的方法。

对外接口（换 PostgreSQL 时保持同名同义）
----------------------------------------
    execute(sql, params)   -> int          执行写操作，返回受影响行数
    query(sql, params)     -> list[dict]   查询多行
    query_one(sql, params) -> dict | None  查询单行
    executescript(text)                    执行多语句脚本（**会隐式提交，勿在事务里用**）
    transaction()                          事务上下文管理器（可重入）
    table_exists(name)     -> bool
    backup_to(path)        -> Path         一致性热备份
    close()                                关闭当前线程的连接

线程模型
--------
服务端是 ThreadingHTTPServer，每个请求一个线程，而 sqlite3 的连接默认不能跨线程。
因此这里用**每线程一个连接**（thread-local）。WAL 模式支持多读单写，
配合 busy_timeout 足以应付本项目的并发量。

换数据库怎么做
--------------
新增一个 ``PostgresDatabase`` 类，实现上面同一套方法，然后在 :func:`connect`
里按配置返回即可。**models/ 与 services/ 一行都不用改。**
"""

from __future__ import annotations

import os
import sqlite3
import threading
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator, Sequence

# --------------------------------------------------------------------------- #
# 默认位置
# --------------------------------------------------------------------------- #
#: 数据目录：产品包里这一整个目录是需要备份的东西。
#: 可用环境变量 BALANCE_DATA_DIR 覆盖（安装到服务器时通常要指到数据盘）。
DEFAULT_DATA_DIR = Path(__file__).resolve().parent.parent / "data"

#: 数据库文件名
DB_FILENAME = "balance.db"


def data_dir() -> Path:
    """数据目录（数据库、视频、PDF 都在它下面）。"""
    return Path(os.environ.get("BALANCE_DATA_DIR", DEFAULT_DATA_DIR))


def default_db_path() -> Path:
    """数据库文件的默认完整路径。"""
    return data_dir() / DB_FILENAME


# --------------------------------------------------------------------------- #
# 异常
# --------------------------------------------------------------------------- #
class DatabaseError(RuntimeError):
    """数据层错误。业务层只捕获这一个，不依赖具体数据库的异常类型。"""


# --------------------------------------------------------------------------- #
# SQLite 实现
# --------------------------------------------------------------------------- #
class SQLiteDatabase:
    """SQLite 实现。与应用同机部署时使用。"""

    backend = "sqlite"

    def __init__(self, path: str | Path | None = None):
        self.path = Path(path) if path else default_db_path()
        self._local = threading.local()
        self._all_connections: list[sqlite3.Connection] = []
        self._registry_lock = threading.Lock()

    # -- 连接 ------------------------------------------------------------ #
    @property
    def _connection(self) -> sqlite3.Connection:
        conn = getattr(self._local, "conn", None)
        if conn is None:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            try:
                conn = sqlite3.connect(
                    str(self.path),
                    isolation_level=None,   # 自动提交模式：事务由 transaction() 显式控制
                    timeout=5.0,
                )
            except sqlite3.Error as exc:
                raise DatabaseError(f"无法打开数据库 {self.path}：{exc}") from exc

            # ↓↓↓ 数据库专有语句只允许出现在这里 ↓↓↓
            conn.execute("PRAGMA journal_mode = WAL")      # 多读单写，读写不互斥
            conn.execute("PRAGMA foreign_keys = ON")       # SQLite 默认关闭，必须显式打开
            conn.execute("PRAGMA busy_timeout = 5000")     # 遇到锁等待而不是立刻报错
            conn.execute("PRAGMA synchronous = NORMAL")    # WAL 下的安全/性能平衡点
            # ↑↑↑ 数据库专有语句只允许出现在这里 ↑↑↑

            conn.row_factory = sqlite3.Row
            self._local.conn = conn
            with self._registry_lock:
                self._all_connections.append(conn)
        return conn

    # -- 写 -------------------------------------------------------------- #
    def execute(self, sql: str, params: Sequence[Any] = ()) -> int:
        """执行一条写语句，返回受影响行数。"""
        try:
            return self._connection.execute(sql, tuple(params)).rowcount
        except sqlite3.Error as exc:
            raise DatabaseError(f"执行失败：{exc}\nSQL: {sql.strip()[:200]}") from exc

    def execute_many(self, sql: str, rows: Sequence[Sequence[Any]]) -> int:
        """批量写入，返回受影响行数。"""
        try:
            cur = self._connection.executemany(sql, [tuple(r) for r in rows])
            return cur.rowcount
        except sqlite3.Error as exc:
            raise DatabaseError(f"批量执行失败：{exc}\nSQL: {sql.strip()[:200]}") from exc

    def executescript(self, script: str) -> None:
        """执行多语句脚本。

        ⚠️ sqlite3 的 ``executescript`` 会**先隐式提交当前事务**，
           所以**不要在 transaction() 内部调用它**。
           建表脚本请用 :func:`migrate.split_statements` 拆开逐句执行。
        """
        try:
            self._connection.executescript(script)
        except sqlite3.Error as exc:
            raise DatabaseError(f"脚本执行失败：{exc}") from exc

    # -- 读 -------------------------------------------------------------- #
    def query(self, sql: str, params: Sequence[Any] = ()) -> list[dict]:
        """查询多行，返回 ``list[dict]``（换 PostgreSQL 也是这个形状）。"""
        try:
            cur = self._connection.execute(sql, tuple(params))
            return [dict(row) for row in cur.fetchall()]
        except sqlite3.Error as exc:
            raise DatabaseError(f"查询失败：{exc}\nSQL: {sql.strip()[:200]}") from exc

    def query_one(self, sql: str, params: Sequence[Any] = ()) -> dict | None:
        """查询单行，没有则返回 ``None``。"""
        try:
            row = self._connection.execute(sql, tuple(params)).fetchone()
            return dict(row) if row is not None else None
        except sqlite3.Error as exc:
            raise DatabaseError(f"查询失败：{exc}\nSQL: {sql.strip()[:200]}") from exc

    def scalar(self, sql: str, params: Sequence[Any] = ()) -> Any:
        """取单个值（第一行第一列）。"""
        row = self.query_one(sql, params)
        if row is None:
            return None
        return next(iter(row.values()), None)

    # -- 事务 ------------------------------------------------------------ #
    @contextmanager
    def transaction(self) -> Iterator[sqlite3.Connection]:
        """事务上下文。**可重入**：嵌套调用共用最外层的事务。

        BEGIN IMMEDIATE 会立刻取写锁，避免在 WAL 模式下"读到一半才发现写不了"
        而中途失败。对本项目的写入量来说，这个开销可以忽略。
        """
        conn = self._connection
        depth = getattr(self._local, "depth", 0)

        if depth > 0:                       # 嵌套：交给最外层提交
            self._local.depth = depth + 1
            try:
                yield conn
            finally:
                self._local.depth -= 1
            return

        self._local.depth = 1
        conn.execute("BEGIN IMMEDIATE")
        try:
            yield conn
        except BaseException:
            try:
                conn.execute("ROLLBACK")
            except sqlite3.Error:
                pass                        # 语句本身可能已经触发回滚
            raise
        else:
            conn.execute("COMMIT")
        finally:
            self._local.depth = 0

    # -- 元信息 ---------------------------------------------------------- #
    def table_exists(self, name: str) -> bool:
        row = self.query_one(
            "SELECT 1 AS present FROM sqlite_master WHERE type = 'table' AND name = ?",
            (name,),
        )
        return row is not None

    def column_names(self, table: str) -> list[str]:
        """列出表的列名。

        ⚠️ 这里用了 PRAGMA，属于 SQLite 专有 —— 它被允许出现在本文件，
           但**调用方不应该依赖它做业务判断**，仅供迁移与自检使用。
        """
        rows = self.query(f"PRAGMA table_info({table})")
        return [r["name"] for r in rows]

    # -- 备份 ------------------------------------------------------------ #
    def backup_to(self, destination: str | Path) -> Path:
        """一致性热备份。

        ⚠️ 不能靠"直接复制 .db 文件" —— 服务正在写入时复制可能拿到不一致的快照。
          这里用 sqlite3 自带的在线备份 API，不阻塞读。
        """
        destination = Path(destination)
        destination.parent.mkdir(parents=True, exist_ok=True)
        try:
            target = sqlite3.connect(str(destination))
            try:
                with target:
                    self._connection.backup(target)
            finally:
                target.close()
        except sqlite3.Error as exc:
            raise DatabaseError(f"备份失败：{exc}") from exc
        return destination

    # -- 关闭 ------------------------------------------------------------ #
    def close(self) -> None:
        """关闭当前线程的连接。"""
        conn = getattr(self._local, "conn", None)
        if conn is not None:
            with self._registry_lock:
                if conn in self._all_connections:
                    self._all_connections.remove(conn)
            conn.close()
            self._local.conn = None

    def close_all(self) -> None:
        """关闭所有线程的连接（服务停机时调用）。"""
        with self._registry_lock:
            connections, self._all_connections = self._all_connections, []
        for conn in connections:
            try:
                conn.close()
            except sqlite3.Error:
                pass
        self._local.conn = None

    def __repr__(self) -> str:  # pragma: no cover
        return f"<SQLiteDatabase path={self.path}>"


# --------------------------------------------------------------------------- #
# 工厂
# --------------------------------------------------------------------------- #
#: 当前选定的数据库类型。等设计评审确定"是否分离部署"后，这里改成 'postgres'
#: 并补上 PostgresDatabase 实现即可，业务代码不动。
BACKEND = os.environ.get("BALANCE_DB_BACKEND", "sqlite")

_db: SQLiteDatabase | None = None
_db_lock = threading.Lock()


def connect(path: str | Path | None = None, *, backend: str | None = None) -> SQLiteDatabase:
    """新建一个数据库对象（不放进全局单例，便于测试）。"""
    chosen = (backend or BACKEND).lower()
    if chosen != "sqlite":
        raise DatabaseError(
            f"暂不支持的数据库类型：{chosen}。"
            "目前只实现了 sqlite；等设计评审确定是否分离部署后再补 PostgresDatabase。"
        )
    return SQLiteDatabase(path)


def get_db() -> SQLiteDatabase:
    """取全局数据库对象（服务端用）。"""
    global _db
    with _db_lock:
        if _db is None:
            _db = connect()
        return _db


def set_db(database: SQLiteDatabase | None) -> None:
    """替换全局数据库对象（测试用）。"""
    global _db
    with _db_lock:
        _db = database
