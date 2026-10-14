-- ===========================================================================
-- 数据库加固触发器 —— SQLite 专用
-- ===========================================================================
-- 版本      : 1
-- 制定日期  : 2026-10-12
--
-- ★ 为什么单独一个文件 ★
--   CREATE TRIGGER 的语法不通用：
--     SQLite     : CREATE TRIGGER ... BEGIN SELECT RAISE(ABORT, '...'); END;
--     PostgreSQL : 需要先 CREATE FUNCTION 再 CREATE TRIGGER
--   所以 schema.sql 保持纯通用，加固语句按数据库分文件。
--   将来若改用 PostgreSQL，另写一份 triggers.postgres.sql 即可，
--   schema.sql 一行都不用改。
--
-- ★ 这是第二道防线 ★
--   第一道在应用层：models/ 里根本不提供 audit_log 的 UPDATE / DELETE 方法。
--   这一层只是为了"即使有人直接连库也改不动"。
--
-- 执行方式：在建完 schema.sql 之后执行本文件。
-- 两个文件都是幂等的（IF NOT EXISTS），可以重复执行。
-- ===========================================================================


-- ---------------------------------------------------------------------------
-- 审计日志：只允许追加
-- ---------------------------------------------------------------------------
-- FR-AUD-01：「普通用户不可篡改」

CREATE TRIGGER IF NOT EXISTS trg_audit_log_no_update
BEFORE UPDATE ON audit_log
BEGIN
    SELECT RAISE(ABORT, '审计日志只允许追加，不允许修改');
END;

CREATE TRIGGER IF NOT EXISTS trg_audit_log_no_delete
BEFORE DELETE ON audit_log
BEGIN
    SELECT RAISE(ABORT, '审计日志只允许追加，不允许删除');
END;


-- ---------------------------------------------------------------------------
-- 版本痕迹：只允许追加
-- ---------------------------------------------------------------------------
-- SRS 4.6.2：「受控更正不得覆盖原记录，应形成更正版本和关联关系」
-- 版本历史如果能被改写，那"保留上一版本"就没有意义了。

CREATE TRIGGER IF NOT EXISTS trg_verification_version_no_update
BEFORE UPDATE ON verification_version
BEGIN
    SELECT RAISE(ABORT, '版本痕迹只允许追加，不允许修改');
END;

CREATE TRIGGER IF NOT EXISTS trg_verification_version_no_delete
BEFORE DELETE ON verification_version
BEGIN
    SELECT RAISE(ABORT, '版本痕迹只允许追加，不允许删除');
END;


-- ---------------------------------------------------------------------------
-- 已确认记录：不可删除
-- ---------------------------------------------------------------------------
-- FR-REV-03：「复核确认后的记录应锁定，普通用户不得直接修改」
--
-- 注意：这里只挡"已确认"的记录。
--   草稿（draft）允许删除 —— 用户放弃一次没做完的校验是合理的。
--   已退回（rejected）也允许删除 —— 它没有进入正式记录。

CREATE TRIGGER IF NOT EXISTS trg_verification_no_delete_confirmed
BEFORE DELETE ON verification
WHEN OLD.status = 'confirmed'
BEGIN
    SELECT RAISE(ABORT, '已确认记录不可删除；如需更正请走受控更正流程');
END;


-- ---------------------------------------------------------------------------
-- 配置快照：不可修改
-- ---------------------------------------------------------------------------
-- SRS 4.6.3(4)：历史记录不得因天平清单后续变更而改变。
-- 快照一旦写入就是历史事实，改它就等于篡改历史判定依据。

CREATE TRIGGER IF NOT EXISTS trg_config_snapshot_no_update
BEFORE UPDATE ON config_snapshot
BEGIN
    SELECT RAISE(ABORT, '配置快照是历史事实，不允许修改');
END;

CREATE TRIGGER IF NOT EXISTS trg_config_snapshot_weight_no_update
BEFORE UPDATE ON config_snapshot_weight
BEGIN
    SELECT RAISE(ABORT, '配置快照是历史事实，不允许修改');
END;

CREATE TRIGGER IF NOT EXISTS trg_config_snapshot_weight_no_delete
BEFORE DELETE ON config_snapshot_weight
BEGIN
    SELECT RAISE(ABORT, '配置快照是历史事实，不允许删除');
END;
