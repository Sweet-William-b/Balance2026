CREATE TRIGGER IF NOT EXISTS trg_snapshot_range_no_update
BEFORE UPDATE ON config_snapshot_range BEGIN SELECT RAISE(ABORT, '配置量程快照不允许修改'); END;
CREATE TRIGGER IF NOT EXISTS trg_snapshot_range_no_delete
BEFORE DELETE ON config_snapshot_range BEGIN SELECT RAISE(ABORT, '配置量程快照不允许删除'); END;
CREATE TRIGGER IF NOT EXISTS trg_snapshot_no_delete
BEFORE DELETE ON config_snapshot BEGIN SELECT RAISE(ABORT, '配置快照不允许删除'); END;
CREATE TRIGGER IF NOT EXISTS trg_catalog_revision_no_update
BEFORE UPDATE ON catalog_revision BEGIN SELECT RAISE(ABORT, '配置版本只允许追加'); END;
CREATE TRIGGER IF NOT EXISTS trg_catalog_revision_no_delete
BEFORE DELETE ON catalog_revision BEGIN SELECT RAISE(ABORT, '配置版本只允许追加'); END;
