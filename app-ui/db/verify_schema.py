"""schema.sql 的回归验证：真的建一个库，验证约束与触发器生效。

用法（在 app-ui 目录下）：

    ..\\.venv\\Scripts\\python.exe -X utf8 db\\verify_schema.py

只依赖标准库 sqlite3，在内存库里跑，**不产生任何文件、不触碰真实数据库**。
每次改动 schema.sql / triggers.sqlite.sql 之后都应该跑一遍。
"""
import re
import sqlite3
import sys
from pathlib import Path

DB_DIR = Path(__file__).resolve().parent
SCHEMA = (DB_DIR / "schema.sql").read_text(encoding="utf-8")
TRIGGERS = (DB_DIR / "triggers.sqlite.sql").read_text(encoding="utf-8")

conn = sqlite3.connect(":memory:")
conn.execute("PRAGMA foreign_keys = ON")          # 默认关闭，必须显式打开

print("=" * 78)
print("① 建表")
print("=" * 78)
try:
    conn.executescript(SCHEMA)
    print("  ✅ schema.sql 执行成功")
except sqlite3.Error as exc:
    print("  ❌ schema.sql 失败:", exc)
    sys.exit(1)

try:
    conn.executescript(TRIGGERS)
    print("  ✅ triggers.sqlite.sql 执行成功")
except sqlite3.Error as exc:
    print("  ❌ triggers 失败:", exc)
    sys.exit(1)

tables = [r[0] for r in conn.execute(
    "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name")]
triggers = [r[0] for r in conn.execute(
    "SELECT name FROM sqlite_master WHERE type='trigger' ORDER BY name")]
indexes = [r[0] for r in conn.execute(
    "SELECT name FROM sqlite_master WHERE type='index' AND name NOT LIKE 'sqlite_%' ORDER BY name")]

print(f"\n  表 {len(tables)} 张：")
for t in tables:
    cols = len(list(conn.execute(f"PRAGMA table_info({t})")))
    fks = len(list(conn.execute(f"PRAGMA foreign_key_list({t})")))
    print(f"    {t:<28} {cols:>2} 列  {fks} 个外键")
print(f"\n  触发器 {len(triggers)} 个：")
for t in triggers:
    print(f"    {t}")
print(f"\n  索引 {len(indexes)} 个")

# ---------------------------------------------------------------- #
NOW = "2026-10-12T17:40:13+08:00"


def seed():
    """插入一套最小可用数据。"""
    conn.execute("INSERT INTO user_account (id,login_name,display_name,role,status,"
                 "password_hash,password_salt,password_algo,password_iter,created_at) "
                 "VALUES ('u-admin','admin','张管理','admin','active','h','s','pbkdf2_sha256',600000,?)",
                 (NOW,))
    conn.execute("INSERT INTO user_account (id,login_name,display_name,role,status,"
                 "password_hash,password_salt,password_algo,password_iter,created_at,created_by) "
                 "VALUES ('u-op','liyi','李一','operator','active','h','s','pbkdf2_sha256',600000,?,'u-admin')",
                 (NOW,))
    conn.execute("INSERT INTO user_account (id,login_name,display_name,role,status,"
                 "password_hash,password_salt,password_algo,password_iter,created_at,created_by) "
                 "VALUES ('u-rv','wang2','王二','reviewer','active','h','s','pbkdf2_sha256',600000,?,'u-admin')",
                 (NOW,))
    conn.execute("INSERT INTO balance (id,serial_no,model,department,range_type,status,"
                 "rule_version,created_at,created_by) "
                 "VALUES ('b1','DZTP170911C','ME204','化学室','single','active','v1',?,'u-admin')", (NOW,))
    conn.execute("INSERT INTO weight_set (id,set_no,status,created_at,created_by) "
                 "VALUES ('w1','FM2512920','active',?,'u-admin')", (NOW,))
    conn.execute("INSERT INTO verification (id,record_no,status,version_no,balance_id,"
                 "weight_set_id,department,operator_id,video_started_at,verified_on,time_status,"
                 "created_at,created_by) VALUES ('v1','R-2026-0001','pending_review',1,'b1','w1',"
                 "'化学室','u-op',NULL,'2026-09-25','date_only',?,'u-op')", (NOW,))


failures = 0

def expect_fail(label, sql, params=()):
    global failures
    try:
        conn.execute(sql, params)
        failures += 1
        print(f"  ❌ {label} —— 竟然成功了（约束没生效）")
        return False
    except sqlite3.Error as exc:
        print(f"  ✅ {label} —— 被拦住：{type(exc).__name__}")
        return True


print("\n" + "=" * 78)
print("② 正常插入一套数据")
print("=" * 78)
try:
    seed()
    print("  ✅ 3 个账户 + 1 台天平 + 1 套砝码 + 1 条记录")
except sqlite3.Error as exc:
    print("  ❌ 插入失败:", exc)
    sys.exit(1)

print("\n" + "=" * 78)
print("③ 约束是否真的生效")
print("=" * 78)
expect_fail("登录名重复（UNIQUE）",
            "INSERT INTO user_account (id,login_name,display_name,role,status,password_hash,"
            "password_salt,password_algo,password_iter,created_at) "
            "VALUES ('x','admin','重名','admin','active','h','s','a',1,?)", (NOW,))
expect_fail("角色不合法（CHECK）",
            "INSERT INTO user_account (id,login_name,display_name,role,status,password_hash,"
            "password_salt,password_algo,password_iter,created_at) "
            "VALUES ('x','u9','某人','superuser','active','h','s','a',1,?)", (NOW,))
expect_fail("状态不合法（CHECK）",
            "INSERT INTO user_account (id,login_name,display_name,role,status,password_hash,"
            "password_salt,password_algo,password_iter,created_at) "
            "VALUES ('x','u8','某人','operator','deleted','h','s','a',1,?)", (NOW,))
expect_fail("外键指向不存在的天平",
            "INSERT INTO verification (id,record_no,status,version_no,balance_id,created_at) "
            "VALUES ('v9','R-X','draft',1,'nope',?)", (NOW,))
expect_fail("单位不是 g/mg（CHECK）",
            "INSERT INTO verification_measurement (id,verification_id,seq,group_index,"
            "repeat_index,nominal_g,raw_display_value,raw_display_unit) "
            "VALUES ('m1','v1',1,1,1,200,'200.0009','kg')")
# 先插一条合法记录，再试序号重复。
# （上一条因为 CHECK 失败，数据库里并没有留下对应行——不能拿它当"已存在"。）
conn.execute("INSERT INTO verification_measurement (id,verification_id,seq,group_index,"
             "repeat_index,nominal_g,raw_display_value,raw_display_unit) "
             "VALUES ('m-base','v1',1,1,1,200,'200.0009','g')")
expect_fail("同一记录的序号重复（UNIQUE）",
            "INSERT INTO verification_measurement (id,verification_id,seq,group_index,"
            "repeat_index,nominal_g,raw_display_value,raw_display_unit) "
            "VALUES ('m2','v1',1,1,1,200,'200.0009','g')")
expect_fail("审计动作不在允许集合内（CHECK）",
            "INSERT INTO audit_log (id,occurred_at,action,result) VALUES ('a1',?,'hack','success')",
            (NOW,))

print("\n" + "=" * 78)
print("④ 触发器是否真的挡住了改删")
print("=" * 78)
conn.execute("INSERT INTO audit_log (id,occurred_at,actor_login,action,target_type,result) "
             "VALUES ('a1',?,'admin','login','session','success')", (NOW,))
conn.execute("INSERT INTO verification_version (id,verification_id,version_no,change_type,"
             "changed_at,changed_by) VALUES ('vv1','v1',1,'create',?,'u-op')", (NOW,))
conn.execute("INSERT INTO config_snapshot (id,verification_id,balance_serial_no,range_index,"
             "max_value_g,division_mg,tolerance_pct,captured_at) "
             "VALUES ('cs1','v1','DZTP170911C',1,220,0.1,0.05,?)", (NOW,))
conn.execute("INSERT INTO config_snapshot_weight (id,snapshot_id,nominal_g,lower_limit_g,"
             "upper_limit_g,repeat_count) VALUES ('cw1','cs1',200,199.9,200.1,3)")
print("  已插入审计日志 1 条、版本痕迹 1 条、配置快照 1 份")

expect_fail("修改审计日志", "UPDATE audit_log SET action='login2' WHERE id='a1'")
expect_fail("删除审计日志", "DELETE FROM audit_log WHERE id='a1'")
expect_fail("修改版本痕迹", "UPDATE verification_version SET reason='改一下' WHERE id='vv1'")
expect_fail("删除版本痕迹", "DELETE FROM verification_version WHERE id='vv1'")
expect_fail("修改配置快照", "UPDATE config_snapshot SET max_value_g=999 WHERE id='cs1'")
expect_fail("修改快照限值", "UPDATE config_snapshot_weight SET upper_limit_g=999 WHERE id='cw1'")

print("\n  —— 已确认记录不可删除，草稿可以 ——")
conn.execute("INSERT INTO verification (id,record_no,status,version_no,created_at) "
             "VALUES ('v-draft','R-DRAFT','draft',1,?)", (NOW,))
conn.execute("INSERT INTO verification (id,record_no,status,version_no,created_at) "
             "VALUES ('v-ok','R-OK','confirmed',1,?)", (NOW,))
expect_fail("删除已确认记录", "DELETE FROM verification WHERE id='v-ok'")
try:
    conn.execute("DELETE FROM verification WHERE id='v-draft'")
    print("  ✅ 删除草稿 —— 允许")
except sqlite3.Error as exc:
    failures += 1
    print("  ❌ 删除草稿被误拦:", exc)

print("\n" + "=" * 78)
print("⑤ 完整九次测量能否写入")
print("=" * 78)
# 用一条独立的记录，避免与前面的单条插入撞 UNIQUE
conn.execute("INSERT INTO verification (id,record_no,status,version_no,created_at) "
             "VALUES ('v2','R-2026-0002','draft',1,?)", (NOW,))
groups = [(1, 200.0), (2, 50.0), (3, 10.0)]
n = 0
for gi, nominal in groups:
    for ri in range(1, 4):
        n += 1
        conn.execute(
            "INSERT INTO verification_measurement (id,verification_id,seq,group_index,"
            "repeat_index,nominal_g,raw_display_value,raw_display_unit,normalized_g,"
            "lower_limit_g,upper_limit_g,judgement,video_offset_sec) "
            "VALUES (?,? ,?,?,?,?,?,?,?,?,?,?,?)",
            (f"m{n}", "v2", n, gi, ri, nominal, "200.0009", "g", nominal,
             nominal * 0.9995, nominal * 1.0005, "pass", n * 30.0))
rows = list(conn.execute(
    "SELECT seq, group_index, repeat_index, nominal_g, raw_display_value, judgement "
    "FROM verification_measurement WHERE verification_id='v2' ORDER BY seq"))
print(f"  写入 {len(rows)} 条，按序号读出：")
for r in rows[:3] + [("...",)] + rows[-1:]:
    if r[0] == "...":
        print("    ...")
    else:
        print(f"    seq={r[0]}  组{r[1]} 第{r[2]}次  {r[3]} g  原文 {r[4]!r}  {r[5]}")

print("\n" + "=" * 78)
print("⑥ 原始示值是否保持字符串、末尾零未丢")
print("=" * 78)
conn.execute("INSERT INTO verification_measurement (id,verification_id,seq,group_index,"
             "repeat_index,nominal_g,raw_display_value,raw_display_unit) "
             "VALUES ('mz','v1',99,1,1,200,'200.0000','g')")
v, t = conn.execute("SELECT raw_display_value, typeof(raw_display_value) "
                    "FROM verification_measurement WHERE id='mz'").fetchone()
print(f"  写入 '200.0000'  →  读出 {v!r}  类型 {t}")
print(f"  {'✅ 末尾零保留' if v == '200.0000' else '❌ 精度丢失'}")

print("\n" + "=" * 78)
print("⑦ 数据库无关性自检（先剥掉注释再扫描）")
print("=" * 78)
# 注意：schema.sql 文件头刻意列出了"禁用清单"以便阅读，
# 所以扫描前必须先剥掉 -- 注释，否则会把说明文字本身当成违规。
SCHEMA_BARE = re.sub(r"--[^\n]*", "", SCHEMA)
forbidden = {
    "AUTOINCREMENT": r"\bAUTOINCREMENT\b",
    "SERIAL": r"\bSERIAL\b",
    "datetime('now')": r"datetime\s*\(\s*'now'",
    "NOW()": r"\bNOW\s*\(\s*\)",
    "PRAGMA": r"\bPRAGMA\b",
    "CREATE TRIGGER": r"\bCREATE\s+TRIGGER\b",
    "ON CONFLICT": r"\bON\s+CONFLICT\b",
    "json_extract": r"\bjson_extract\b",
    "CREATE TABLE IF NOT EXISTS": r"CREATE\s+TABLE\s+IF\s+NOT\s+EXISTS",
}
all_clean = True
for name, pattern in forbidden.items():
    hits = re.findall(pattern, SCHEMA_BARE, re.IGNORECASE)
    ok = not hits
    all_clean = all_clean and ok
    print(f"  {name:<28} {'✅ 未出现' if ok else f'❌ 出现 {len(hits)} 次'}")
print(f"\n  结论：{'✅ schema.sql 是数据库无关的标准 SQL' if all_clean else '❌ 存在不通用语法'}")

conn.close()
print("\n全部检查结束。")

raise SystemExit(1 if failures or not all_clean or v != "200.0000" else 0)
