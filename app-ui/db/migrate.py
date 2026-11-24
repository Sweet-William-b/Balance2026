"""数据库迁移器。

职责
----
1. 按版本号顺序应用结构变更，版本记录在 ``schema_version`` 表里
2. 每个迁移在**一个事务里**完成（建表 + 写版本号，要么全成要么全不成）
3. 升级前自动做一次一致性备份
4. 每次启动确保加固触发器就位（幂等）

用法
----
    from db.migrate import bootstrap
    bootstrap()                      # 服务启动时调用：建库 + 升级 + 触发器

命令行::

    python -m db                    # 建库 / 升级
    python -m db --status           # 只看当前版本与待应用项
    python -m db --backup           # 只做一次备份
    python -m db --db <路径>        # 指定库文件

（入口在 ``db/__main__.py``。**不要**用 ``python -m db.migrate``：
 ``db/__init__.py`` 已经导入了本模块，那样会让它被加载两次并产生 RuntimeWarning。）

为什么要把建表脚本拆成单句
--------------------------
sqlite3 的 ``executescript`` 会**先隐式提交当前事务**，所以它没法放进事务里。
要让"建表 + 记版本号"原子化，只能把脚本拆成单条语句逐句执行。
见 :func:`split_statements`。
"""

from __future__ import annotations

import argparse
import re
import sys
from dataclasses import dataclass
from pathlib import Path

from .connection import DatabaseError, SQLiteDatabase, connect, default_db_path, get_db
from .util import now_iso

#: 本文件所在目录（schema.sql / triggers.*.sql 都在这里）
DB_DIR = Path(__file__).resolve().parent


# --------------------------------------------------------------------------- #
# 迁移清单
# --------------------------------------------------------------------------- #
@dataclass(frozen=True)
class Migration:
    version: int
    description: str
    script: str            # 相对 DB_DIR 的文件名


#: ★ 只允许**追加**，不允许修改已发布的条目。
#:   已经上线过的版本改内容，会导致不同客户的库结构不一致。
MIGRATIONS: tuple[Migration, ...] = (
    Migration(
        version=1,
        description="初始结构：账户与权限 / 审计 / 基础台账 / 校验记录 / 文件索引",
        script="schema.sql",
    ),
    Migration(
        version=2,
        description="手机端识别任务表 + 记录更新时间",
        script="migrations/002_task.sql",
    ),
    Migration(
        version=3,
        description="天平台账对齐：设备唯一号、内部校正方式、默认砝码套装、固定使用三砝码",
        script="migrations/003_balance_identity.sql",
    ),
    Migration(
        version=4,
        description="人员编号与视频人员核验",
        script="migrations/004_employee_identity.sql",
    ),
    Migration(
        version=5,
        description="记录模板、天平模板绑定、按量程砝码",
        script="migrations/005_record_template.sql",
    ),
    Migration(6, "验收修复：凭证快照、核对证据、正式版本及 PDF", "migrations/006_acceptance.sql"),
    Migration(7, "砝码校准有效期与设备稳定标志", "migrations/007_field_checks.sql"),
    Migration(8, "手机采集检查项与离线时间来源", "migrations/008_collection.sql"),
)


# --------------------------------------------------------------------------- #
# 语句拆分
# --------------------------------------------------------------------------- #
def split_statements(script: str) -> list[str]:
    """把多语句脚本拆成单句，用于在事务里逐句执行。

    处理规则：
      - ``--`` 行注释被剥掉
      - 单引号字符串内部的 ``;`` **不**作为分隔符
      - 连续两个单引号（``''``）视为字符串内的转义单引号

    限制：不支持 ``BEGIN ... END`` 块（SQLite 的触发器就是那种写法）。
    因此**这个函数只能用于建表脚本**；触发器脚本必须用 ``executescript``，
    而触发器脚本是幂等的（``IF NOT EXISTS``），可以安全地重复执行。
    """
    statements: list[str] = []
    buffer: list[str] = []
    in_string = False
    index = 0
    length = len(script)

    while index < length:
        char = script[index]

        if in_string:
            buffer.append(char)
            if char == "'":
                if index + 1 < length and script[index + 1] == "'":
                    buffer.append("'")
                    index += 2
                    continue
                in_string = False
            index += 1
            continue

        if char == "'":
            in_string = True
            buffer.append(char)
            index += 1
            continue

        if char == "-" and index + 1 < length and script[index + 1] == "-":
            while index < length and script[index] != "\n":
                index += 1
            continue

        if char == ";":
            text = "".join(buffer).strip()
            if text:
                statements.append(text)
            buffer = []
            index += 1
            continue

        buffer.append(char)
        index += 1

    tail = "".join(buffer).strip()
    if tail:
        statements.append(tail)
    return statements


# --------------------------------------------------------------------------- #
# 版本查询
# --------------------------------------------------------------------------- #
def current_version(db: SQLiteDatabase) -> int:
    """当前库的结构版本。库不存在或还没建表时返回 0。"""
    if not db.table_exists("schema_version"):
        return 0
    value = db.scalar("SELECT MAX(version) AS version FROM schema_version")
    return int(value) if value is not None else 0


def pending_from(version: int) -> list[Migration]:
    """给定一个版本号，返回它之后还没应用的迁移。**不碰数据库。**"""
    return [m for m in MIGRATIONS if m.version > version]


def pending(db: SQLiteDatabase) -> list[Migration]:
    """还没应用的迁移。"""
    return pending_from(current_version(db))


# --------------------------------------------------------------------------- #
# 备份
# --------------------------------------------------------------------------- #
def backup_dir_for(db: SQLiteDatabase) -> Path:
    return db.path.parent / "backups"


def backup(db: SQLiteDatabase, *, tag: str = "manual") -> Path:
    """做一次一致性备份，返回备份文件路径。"""
    stamp = now_iso().replace(":", "").replace("-", "").replace("+", "_")
    destination = backup_dir_for(db) / f"{db.path.stem}.{tag}.{stamp}.db"
    return db.backup_to(destination)


# --------------------------------------------------------------------------- #
# 迁移
# --------------------------------------------------------------------------- #
def _apply(db: SQLiteDatabase, migration: Migration) -> None:
    """应用单个迁移。建表与写版本号在同一个事务里。"""
    script_path = DB_DIR / migration.script
    if not script_path.is_file():
        raise DatabaseError(f"找不到迁移脚本：{script_path}")

    statements = split_statements(script_path.read_text(encoding="utf-8"))
    if not statements:
        raise DatabaseError(f"迁移脚本里没有可执行语句：{script_path}")

    with db.transaction():
        for statement in statements:
            if migration.version == 1:
                db.execute(statement)
            else:
                _compatible_statement(db, statement)
        db.execute(
            "INSERT INTO schema_version (version, applied_at, description) "
            "VALUES (?, ?, ?)",
            (migration.version, now_iso(), migration.description),
        )


def _compatible_statement(db, statement):
    """重叠分支的既有列保留；未知同名表结构明确拒绝，不做猜测转换。"""
    alter = re.match(r"ALTER TABLE (\w+) ADD COLUMN (\w+)", statement, re.I)
    create = re.match(r"CREATE TABLE (\w+)", statement, re.I)
    if alter and alter[2] in db.column_names(alter[1]):
        return
    if create and db.table_exists(create[1]):
        expected = set(re.findall(r"^\s*(\w+)\s+(?:VARCHAR|NUMERIC|INTEGER|SMALLINT|BIGINT|TEXT)\b", statement, re.I | re.M))
        missing = expected - set(db.column_names(create[1]))
        if missing:
            raise DatabaseError(f"未知旧表结构 {create[1]}，缺少列：{', '.join(sorted(missing))}；请使用受控转换")
        return
    statement = re.sub(r"^(CREATE (?:UNIQUE )?INDEX) ", r"\1 IF NOT EXISTS ", statement, count=1, flags=re.I)
    db.execute(statement)


def ensure_triggers(db: SQLiteDatabase) -> bool:
    """确保加固触发器就位。

    触发器脚本按数据库分文件（``triggers.sqlite.sql``），并且是**幂等**的
    （全部 ``CREATE TRIGGER IF NOT EXISTS``），所以每次启动都跑一遍即可 ——
    以后新增触发器不需要写迁移。
    """
    script_path = DB_DIR / f"triggers.{db.backend}.sql"
    if not script_path.is_file():
        return False
    db.executescript(script_path.read_text(encoding="utf-8"))
    if db.table_exists("record_revision"):
        db.executescript((DB_DIR / "triggers.acceptance.sqlite.sql").read_text(encoding="utf-8"))
    return True


def migrate(db: SQLiteDatabase, *, do_backup: bool = True) -> list[Migration]:
    """应用所有待执行的迁移，返回本次应用的列表。

    只有在**升级已有数据库**时才自动备份；全新建库不需要备份。
    """
    version = current_version(db)
    if version > MIGRATIONS[-1].version:
        raise DatabaseError("数据库版本高于当前程序，拒绝降级打开")
    todo = pending(db)
    if not todo:
        return []

    if do_backup and current_version(db) > 0 and db.path.exists():
        destination = backup(db, tag="before-migrate")
        print(f"升级前已备份：{destination}")

    # 旧分支曾复用版本号。先按实际结构补齐其声称已执行的迁移，
    # 不重写历史版本行；整个升级失败时回滚所有结构变更。
    with db.transaction():
        if version:
            for table in ("user_account", "verification", "balance", "file_object"):
                if not db.table_exists(table):
                    raise DatabaseError(f"未知旧库结构，缺少 {table}；请使用受控转换")
            for migration in MIGRATIONS[1:version]:
                script = (DB_DIR / migration.script).read_text(encoding="utf-8")
                for statement in split_statements(script):
                    _compatible_statement(db, statement)
        for migration in todo:
            _apply(db, migration)
    return todo


def bootstrap(db: SQLiteDatabase | None = None, *, do_backup: bool = True) -> dict:
    """服务启动时调用：建库 + 升级 + 触发器。返回一份状态摘要。"""
    database = db or get_db()
    applied = migrate(database, do_backup=do_backup)
    ensure_triggers(database)
    return {
        "path": str(database.path),
        "backend": database.backend,
        "version": current_version(database),
        "applied": [m.version for m in applied],
    }


# --------------------------------------------------------------------------- #
# 命令行
# --------------------------------------------------------------------------- #
def _describe(db: SQLiteDatabase) -> None:
    """打印状态。**绝不打开连接** —— 否则会在磁盘上凭空建出一个空库，

    那就违背了 ``--status`` 的承诺（"只显示状态，不做任何改动"）。
    """
    latest = MIGRATIONS[-1].version if MIGRATIONS else 0
    exists = db.path.exists()

    print(f"数据库文件 : {db.path}")
    print(f"最新版本   : {latest}")

    if not exists:
        print("是否存在   : 否（首次运行时会自动创建）")
        print("当前版本   : 0")
        print("待应用     :")
        for m in pending_from(0):
            print(f"    v{m.version}  {m.description}")
        return

    version = current_version(db)
    print("是否存在   : 是")
    print(f"当前版本   : {version}")

    todo = pending_from(version)
    if todo:
        print("待应用     :")
        for m in todo:
            print(f"    v{m.version}  {m.description}")
    else:
        print("待应用     : 无（已是最新）")

    if db.table_exists("schema_version"):
        rows = db.query("SELECT version, applied_at, description FROM schema_version "
                        "ORDER BY version")
        print("已应用记录 :")
        for r in rows:
            print(f"    v{r['version']:<3} {r['applied_at']}  {r['description']}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="数据库迁移与维护",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--db", type=Path, default=None,
                        help=f"数据库文件路径（默认 {default_db_path()}）")
    parser.add_argument("--status", action="store_true", help="只显示状态，不做任何改动")
    parser.add_argument("--backup", action="store_true", help="只做一次备份")
    parser.add_argument("--no-backup", action="store_true", help="迁移前不自动备份")
    args = parser.parse_args(argv)

    db = connect(args.db)

    if args.status:
        _describe(db)
        return 0

    if args.backup:
        if not db.path.exists():
            print(f"数据库还不存在，无需备份：{db.path}", file=sys.stderr)
            return 1
        destination = backup(db, tag="manual")
        print(f"已备份到：{destination}")
        return 0

    try:
        result = bootstrap(db, do_backup=not args.no_backup)
    except DatabaseError as exc:
        print(f"迁移失败：{exc}", file=sys.stderr)
        return 2

    if result["applied"]:
        print(f"数据库：{result['path']}")
        print(f"已应用迁移：{', '.join('v' + str(v) for v in result['applied'])}")
    else:
        print(f"数据库已是最新（版本 {result['version']}），无需迁移。")
    print(f"当前版本：{result['version']}")
    return 0
