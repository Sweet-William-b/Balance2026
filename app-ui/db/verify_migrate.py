"""数据层（P0）的回归验证。

用法（在 app-ui 目录下）：

    ..\\.venv\\Scripts\\python.exe -X utf8 db\\verify_migrate.py

会在一处临时目录里**真的建库、迁移、备份**，跑完自动清理。
不触碰 data/ 下的真实数据库。
"""

from __future__ import annotations

import shutil
import sys
import threading
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from db import (  # noqa: E402
    DatabaseError,
    backup,
    connect,
    current_version,
    get_db,
    new_id,
    now_iso,
    set_db,
)
from db.migrate import MIGRATIONS, bootstrap, pending, split_statements  # noqa: E402

TEMP = Path(__file__).resolve().parent.parent / ".cache" / "dbtest"
DB_PATH = TEMP / "balance.db"

passed = 0
failed = 0


def check(label: str, ok: bool, detail: str = "") -> None:
    global passed, failed
    if ok:
        passed += 1
        print(f"  ✅ {label}" + (f"  —— {detail}" if detail else ""))
    else:
        failed += 1
        print(f"  ❌ {label}" + (f"  —— {detail}" if detail else ""))


def section(title: str) -> None:
    print("\n" + "=" * 76)
    print(title)
    print("=" * 76)


# --------------------------------------------------------------------------- #
if TEMP.exists():
    shutil.rmtree(TEMP)
TEMP.mkdir(parents=True)

section("① 语句拆分 split_statements")
sql = """
-- 这是一行注释，里面有分号 ; 不该被当分隔符
CREATE TABLE a (
    id VARCHAR(36) NOT NULL,   -- 行内注释；也含分号
    note VARCHAR(64) DEFAULT '无',
    CONSTRAINT pk_a PRIMARY KEY (id)
);
INSERT INTO a (id, note) VALUES ('x', 'a;b');
"""
stmts = split_statements(sql)
check("拆出 2 条语句", len(stmts) == 2, f"实得 {len(stmts)}")
check("注释被剥掉", "注释" not in "".join(stmts))
check("字符串里的分号没被切开", stmts[1].endswith("'a;b')"), stmts[1][-20:] if len(stmts) > 1 else "")

section("② 首次建库 bootstrap()")
db = connect(DB_PATH)
result = bootstrap(db)
check("数据库文件已创建", DB_PATH.is_file(), str(DB_PATH))
check("版本为最新", result["version"] == MIGRATIONS[-1].version,
      f"version={result['version']}")
check("应用了全部迁移", result["applied"] == [m.version for m in MIGRATIONS],
      str(result["applied"]))
tables = [r["name"] for r in db.query(
    "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")]
check("建出 23 张表", len(tables) == 23, f"实得 {len(tables)}")

section("③ 加固触发器就位")
triggers = [r["name"] for r in db.query("SELECT name FROM sqlite_master WHERE type='trigger'")]
check("触发器 12 个", len(triggers) == 12, f"实得 {len(triggers)}")
for name in ("trg_audit_log_no_update", "trg_verification_no_delete_confirmed"):
    check(f"  含 {name}", name in triggers)

section("④ 外键与约束在真实连接上生效")
check("foreign_keys 已打开",
      db.scalar("PRAGMA foreign_keys") == 1)
account_sql = ("INSERT INTO user_account (id,login_name,display_name,role,status,"
               "password_hash,password_salt,password_algo,password_iter,created_at) "
               "VALUES (?,?,?,?,?,?,?,?,?,?)")
db.execute(account_sql, (new_id(), "admin", "张管理", "admin", "active", "h", "s", "pbkdf2", 1, now_iso()))
try:
    db.execute(account_sql, (new_id(), "admin", "重名", "admin", "active", "h", "s", "p", 1, now_iso()))
    check("登录名重复被拦", False, "竟然插进去了")
except DatabaseError:
    check("登录名重复被拦", True)

section("⑤ 事务：异常必须整体回滚")
try:
    with db.transaction():
        db.execute("CREATE TABLE t_partial (a INTEGER)")
        db.execute("INSERT INTO t_partial (a) VALUES (1)")
        raise RuntimeError("故意失败")
except RuntimeError:
    pass
check("回滚后临时表不存在", not db.table_exists("t_partial"))

with db.transaction():
    db.execute("CREATE TABLE t_ok (a INTEGER)")
    db.execute("INSERT INTO t_ok (a) VALUES (7)")
check("正常提交后表存在", db.table_exists("t_ok"))
check("数据写进去了", db.scalar("SELECT a FROM t_ok") == 7)

section("⑥ 事务可重入（嵌套共用最外层）")
with db.transaction():
    db.execute("INSERT INTO t_ok (a) VALUES (1)")
    with db.transaction():          # 嵌套
        db.execute("INSERT INTO t_ok (a) VALUES (2)")
    db.execute("INSERT INTO t_ok (a) VALUES (3)")
check("三次写入都成功", db.scalar("SELECT COUNT(*) AS c FROM t_ok") == 4)

try:
    with db.transaction():
        db.execute("INSERT INTO t_ok (a) VALUES (9)")
        with db.transaction():
            db.execute("INSERT INTO t_ok (a) VALUES (10)")
            raise RuntimeError("内层失败")
except RuntimeError:
    pass
check("内层失败导致整体回滚", db.scalar("SELECT COUNT(*) AS c FROM t_ok") == 4,
      f"当前 {db.scalar('SELECT COUNT(*) AS c FROM t_ok')} 行")

section("⑦ 重复 bootstrap 应当幂等")
before = current_version(db)
result2 = bootstrap(db)
check("版本不变", result2["version"] == before, f"version={result2['version']}")
check("无待应用迁移", result2["applied"] == [], str(result2["applied"]))
check("pending() 为空", pending(db) == [])
triggers2 = [r["name"] for r in db.query("SELECT name FROM sqlite_master WHERE type='trigger'")]
check("触发器没有重复创建", len(triggers2) == 12, f"实得 {len(triggers2)}")

section("⑧ 备份")
destination = backup(db, tag="test")
check("备份文件已生成", destination.is_file(), destination.name)
check("备份文件非空", destination.stat().st_size > 0,
      f"{destination.stat().st_size} 字节")
backup_db = connect(destination)
check("备份库可打开且结构完整",
      backup_db.table_exists("verification") and backup_db.table_exists("audit_log"))
check("备份库版本一致", current_version(backup_db) == current_version(db))
backup_db.close()

section("⑨ 数据确实落盘（换一个连接能看到）")
db2 = connect(DB_PATH)
check("新连接读到 1 个账户",
      db2.scalar("SELECT COUNT(*) AS c FROM user_account") == 1)
check("新连接读到 t_ok 的 4 行",
      db2.scalar("SELECT COUNT(*) AS c FROM t_ok") == 4)
db2.close()

section("⑩ 线程模型：每个线程各自一个连接")
seen: dict[int, int] = {}
errors: list[str] = []


def worker(index: int) -> None:
    try:
        local_db = connect(DB_PATH)
        count = local_db.scalar("SELECT COUNT(*) AS c FROM user_account")
        seen[index] = int(count)
    except Exception as exc:                       # noqa: BLE001
        errors.append(f"{type(exc).__name__}: {exc}")


threads = [threading.Thread(target=worker, args=(i,)) for i in range(4)]
for t in threads:
    t.start()
for t in threads:
    t.join()
check("4 个线程都没报错", not errors, "; ".join(errors))
check("每个线程都读到了数据", seen == {0: 1, 1: 1, 2: 1, 3: 1}, str(seen))

section("⑪ 不支持的数据库类型应当明确报错")
try:
    connect(DB_PATH, backend="postgres")
    check("postgres 后端被明确拒绝", False, "竟然返回了对象")
except DatabaseError as exc:
    check("postgres 后端被明确拒绝", "暂不支持" in str(exc), str(exc)[:60])

section("⑫ get_db / set_db 全局对象")
check("get_db 返回同一个实例", get_db() is get_db())
set_db(None)
check("set_db(None) 后可重建", get_db() is not None)

# --------------------------------------------------------------------------- #
db.close()
shutil.rmtree(TEMP, ignore_errors=True)
set_db(None)

print("\n" + "=" * 76)
print(f"通过 {passed} 项，失败 {failed} 项")
print("=" * 76)
if TEMP.exists():
    print("⚠️ 临时目录没清理干净：", TEMP)
else:
    print("临时目录已清理。")
raise SystemExit(1 if failed else 0)
