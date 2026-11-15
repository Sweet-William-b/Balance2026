# db —— 数据层

> 依据：SRS-EBVA-001 V1.0
> 制定日期：2026-10-12
> 配套文档：[../数据库方案.md](../数据库方案.md)（数据设计）、[../后端开发计划.md](../后端开发计划.md)（开发排期）

---

## 文件

| 文件 | 说明 |
|---|---|
| `schema.sql` | **建表**：17 张基础表、17 个索引、全部约束。**数据库无关的标准 SQL** |
| `migrations/002_task.sql` | **迁移 2**：手机/网页共用的 `recognition_task` 表 + `verification.updated_at` |
| `migrations/003_balance_identity.sql` | **迁移 3**：天平设备唯一号、内部校正方式、默认套装、固定使用三砝码 |
| `migrations/004_employee_identity.sql` | **迁移 4**：人员编号、任务/记录的视频人员核验状态 |
| `migrations/005_record_template.sql` | **迁移 5**：记录模板/版本、天平绑定、按量程砝码与记录模板快照 |
| `triggers.sqlite.sql` | **加固触发器**：审计/版本/快照只追加、已确认记录不可删。**SQLite 专用** |
| `connection.py` | **连接层**。★ 全项目**唯一**允许出现数据库专有语句（`PRAGMA`）的地方 |
| `migrate.py` | **迁移器**：版本管理、事务化建表、升级前自动备份 |
| `util.py` | 时间与主键工具。时间一律应用层生成，主键一律 UUID |
| `__init__.py` | 对外只暴露数据库无关的接口 |
| `__main__.py` | 命令行入口（`python -m db`） |
| `verify_schema.py` | **回归验证**：真的建库，验证约束与触发器 |
| `verify_migrate.py` | **回归验证**：真的建库、迁移、备份，验证事务与线程模型 |

```powershell
cd app-ui

# 两个回归测试（都用临时库，不碰真实数据）
..\.venv\Scripts\python.exe -X utf8 db\verify_schema.py
..\.venv\Scripts\python.exe -X utf8 db\verify_migrate.py

# 建库 / 升级
..\.venv\Scripts\python.exe -X utf8 -m db

# 只看状态（保证不创建任何文件）
..\.venv\Scripts\python.exe -X utf8 -m db --status

# 手工备份
..\.venv\Scripts\python.exe -X utf8 -m db --backup
```

> ⚠️ **不要用 `python -m db.migrate`**。
> `db/__init__.py` 已经导入了 `.migrate`，那样会让它被加载两次并抛出
> `RuntimeWarning`。入口在 `db/__main__.py`。

**每次改 `schema.sql` / `triggers.*.sql` / `migrate.py` 之后都要跑那两个测试。**

---

## 数据层用法

```python
from db import bootstrap, get_db, new_id, now_iso

bootstrap()                        # 服务启动时：建库 + 升级 + 触发器
db = get_db()

# 查询返回 list[dict]，换 PostgreSQL 也是这个形状
rows = db.query("SELECT id, record_no FROM verification WHERE status = ?", ("draft",))
one  = db.query_one("SELECT * FROM user_account WHERE login_name = ?", ("admin",))

# 事务：可重入，嵌套时共用最外层
with db.transaction():
    db.execute("INSERT INTO audit_log (id, occurred_at, action, result) VALUES (?,?,?,?)",
               (new_id(), now_iso(), "login", "success"))
    # 抛异常则整体回滚（建表语句也会回滚 —— SQLite 的 DDL 是事务性的）
```

### 连接层暴露的方法

| 方法 | 说明 |
|---|---|
| `execute(sql, params) -> int` | 写操作，返回受影响行数 |
| `execute_many(sql, rows) -> int` | 批量写 |
| `query(sql, params) -> list[dict]` | 查多行 |
| `query_one(sql, params) -> dict \| None` | 查单行 |
| `scalar(sql, params)` | 取单个值 |
| `transaction()` | 事务上下文（**可重入**） |
| `table_exists(name) -> bool` | 表是否存在 |
| `backup_to(path) -> Path` | 一致性热备份 |
| `close()` / `close_all()` | 关闭连接 |

**业务代码只用这套方法，不直接 `import sqlite3`。**

---

## 迁移

- 版本记录在 `schema_version` 表
- **每个迁移在同一个事务里完成**（建表 + 写版本号，要么全成要么全不成）
- **升级已有数据库前会自动备份**到 `data/backups/`
- 已有迁移**只允许追加，不允许修改**——改已发布的版本会让不同客户的库结构不一致

新增一个迁移：

```python
# db/migrate.py
MIGRATIONS = (
    Migration(1, "初始结构…", "schema.sql"),
    Migration(2, "新增 xxx 字段", "migrations/002_xxx.sql"),   # ← 追加
)
```

> 建表脚本会被 `split_statements()` 拆成单句逐条执行——
> 因为 `executescript` 会**隐式提交**当前事务，那样就没有原子性了。
> 该函数**不支持 `BEGIN ... END` 块**，所以触发器脚本走另一条路
> （`ensure_triggers()`，幂等，每次启动都跑）。

---

## 为什么触发器单独一个文件

`CREATE TRIGGER` 的**语法不通用**：

| 数据库 | 写法 |
|---|---|
| SQLite | `CREATE TRIGGER ... BEGIN SELECT RAISE(ABORT, '...'); END;` |
| PostgreSQL | 需要先 `CREATE FUNCTION` 再 `CREATE TRIGGER` |

所以 `schema.sql` 保持纯通用，加固语句按数据库分文件。
**将来若改用 PostgreSQL，只需另写一份 `triggers.postgres.sql`，`schema.sql` 一行都不用改。**

---

## ★ 数据库无关性检查清单

因为「数据库是否分离部署」尚未在设计评审中确定，**`schema.sql` 必须同时能在 SQLite 与 PostgreSQL 上建立**。
以下规则**每期开发都要过一遍**：

### 禁用清单

| ✗ 禁用 | ✓ 改成 | 原因 |
|---|---|---|
| `AUTOINCREMENT` / `SERIAL` | 应用层生成 UUID（`VARCHAR(36)`） | SQLite 无 SERIAL，PostgreSQL 无 AUTOINCREMENT |
| `datetime('now')` / `NOW()` | **时间由应用层生成后传参** | 函数名与语义都不同 |
| 数据库特有 UPSERT 语法 | 先查后写，或标准 `UPDATE` | SQLite 3.24+ 与 PostgreSQL 语法不同 |
| `PRAGMA` / `SET` | **只在 `db/connection.py` 里出现** | SQLite 专有 |
| `CREATE TRIGGER ... RAISE` | 分数据库文件 | 见上 |
| JSON 函数（`json_extract` 等） | **结构化数据用子表** | 两家支持程度不同 |
| 数据库特有 ENUM 类型 | `VARCHAR` + `CHECK (col IN (...))` | SQLite 无 ENUM |
| `BOOLEAN` | `SMALLINT` + `CHECK (col IN (0,1))` | SQLite 无 BOOLEAN |
| `CREATE TABLE IF NOT EXISTS` | 普通 `CREATE TABLE` | 建表由迁移器按版本控制，重复执行应当**报错而不是静默通过** |

`verify_schema.py` 的第 ⑦ 项会**自动扫描**上述禁用语法（扫描前先剥掉注释）。

### 约定

| 约定 | 说明 |
|---|---|
| **时间格式** | 所有时间列为 `VARCHAR(32)`，ISO 8601 带偏移，如 `2026-10-12T17:40:13+08:00`。**字典序即时间序**，范围查询直接字符串比较，不需要数据库日期函数 |
| **数值** | 原始示值**必须存字符串**；规范化值与限值用 `NUMERIC(18,6)`；**判定一律在应用层做**，不依赖数据库的浮点比较 |
| **主键** | 一律 `VARCHAR(36)` 的 UUID，由应用层生成 |
| **外键** | SQLite 默认**不启用**外键，连接时必须 `PRAGMA foreign_keys = ON` |

---

## 表结构总览（17 张基础表 + 5 张迁移表 = 22 张）

### 账户与权限
| 表 | 说明 |
|---|---|
| `user_account` | 登录名、姓名、角色、状态、密码哈希。**只停用不删除**（FR-PER-01 要求历史可追溯） |
| `session` | 会话令牌与过期 |

### 审计
| 表 | 说明 |
|---|---|
| `audit_log` | 八类行为、操作者、时间、对象、前后值、结果。**只追加** |

### 基础台账
| 表 | 说明 |
|---|---|
| `balance` | 天平清单。停用不删除 |
| `balance_range` | 量程（单量程 1 条 / 双量程 2 条）、Max、d、容差 |
| `weight_set` | 砝码套装（唯一号标识整盒，BR-05） |
| `weight_item` | 套装内的单个砝码 |

### 校验记录
| 表 | 说明 |
|---|---|
| `verification` | 主记录：身份、状态机、版本号、时间戳、总体结论、放行状态 |
| `verification_measurement` | **九次明细**。原始示值存字符串，原始值与规范化值并存 |
| `verification_extra` | 记录表附加状态（清洁、水平、内外校、异常说明） |
| `verification_version` | 版本痕迹。**只追加** |
| `verification_correction` | **受控更正申请**（校验人员发起 → 复核人员批准） |
| `config_snapshot` | **配置冻结**（SRS 4.6.3(4)：历史不因清单变更而改变） |
| `config_snapshot_weight` | 快照里每个砝码的标称值与上下限 |

### 文件与系统
| 表 | 说明 |
|---|---|
| `file_object` | 文件索引。**库里只存路径，不存二进制** |
| `recognition_task` | **迁移 2**：手机上传/网页本地文件的识别任务（状态、阶段、进度、错误、关联记录） |
| `balance_used_weight` | **迁移 3**：每台天平固定使用的三个 `weight_item`；整盒套装本身仍可多于三个 |
| `schema_version` | 迁移版本 |
| `system_setting` | 系统参数 |

---

## 三个关键设计，改动时不要破坏

### ① 原始示值必须存字符串

```sql
raw_display_value  VARCHAR(64) NOT NULL   -- 例如 '200.0009'
raw_display_unit   VARCHAR(8)  NOT NULL   -- 'g' / 'mg'
normalized_g       NUMERIC(18,6) NULL     -- 换算结果
```

SRS 5.1 明确「**不得四舍五入、截断或以换算值代替原始示值**」。
存成数值会丢掉末尾的零，而**末尾的零是精度证据**。
`verify_schema.py` 第 ⑥ 项专门验证这一点。

### ② 配置快照是硬要求

天平清单一改，如果记录靠实时 `join` 取参数，**所有历史记录的判定结果都会跟着变** ——
这直接违反 SRS 4.6.3(4)，而且是**事后无法补救的数据正确性问题**。

所以 `config_snapshot` / `config_snapshot_weight` 冻结了当时的 Max、d、容差、规则版本、
以及每个砝码的上下限，并加触发器防止被改。

### ③ `verification_measurement.measured_at` 允许为空

实测的三个视频**容器里没有录制钟表标签**，开头语音只念到年月日，
所以**绝对测量时间目前拿不到**。

设计上：`measured_at` 可空 + `time_status` 标记 + `video_offset_sec` 记录视频时间轴位置。

> ⚠️ **这是未解决的风险**：SRS BR-04 / 5.1 要求记录并显示逐次测量时间（至少到秒）。
> 需要在设计评审时跟需求方确认「视频时间轴位置 + 秒级相对时间」是否满足要求。
> 见 [后端开发计划.md](../后端开发计划.md) 第七节第 8 条。

---

## 加固触发器清单（8 个）

| 触发器 | 挡什么 | 依据 |
|---|---|---|
| `trg_audit_log_no_update` / `_no_delete` | 改 / 删审计日志 | FR-AUD-01「普通用户不可篡改」 |
| `trg_verification_version_no_update` / `_no_delete` | 改 / 删版本痕迹 | SRS 4.6.2「不得覆盖原记录」 |
| `trg_verification_no_delete_confirmed` | 删已确认记录 | FR-REV-03「确认后锁定」 |
| `trg_config_snapshot_no_update` | 改配置快照 | SRS 4.6.3(4) |
| `trg_config_snapshot_weight_no_update` / `_no_delete` | 改 / 删快照限值 | 同上 |

**注意这是第二道防线。**
第一道在应用层：`models/` 里**根本不存在** `audit_log` 的 UPDATE / DELETE 方法。
触发器只是为了「即使有人直接连库也改不动」。

**草稿（`draft`）允许删除** —— 用户放弃一次没做完的校验是合理的。
