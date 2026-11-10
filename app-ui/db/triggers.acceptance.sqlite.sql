CREATE TRIGGER IF NOT EXISTS trg_revision_no_update
BEFORE UPDATE ON record_revision
BEGIN
    SELECT RAISE(ABORT, '正式版本只允许追加');
END;
CREATE TRIGGER IF NOT EXISTS trg_revision_no_delete
BEFORE DELETE ON record_revision
BEGIN
    SELECT RAISE(ABORT, '正式版本不允许删除');
END;
CREATE TRIGGER IF NOT EXISTS trg_measurement_original_no_update
BEFORE UPDATE OF original_json ON verification_measurement
WHEN OLD.original_json IS NOT NULL AND NEW.original_json IS NOT OLD.original_json
BEGIN
    SELECT RAISE(ABORT, '原识别证据不允许覆盖');
END;
CREATE TRIGGER IF NOT EXISTS trg_context_no_update
BEFORE UPDATE OF frozen_context ON verification
WHEN OLD.frozen_context IS NOT NULL AND NEW.frozen_context IS NOT OLD.frozen_context
BEGIN
    SELECT RAISE(ABORT, '凭证快照不允许覆盖');
END;
