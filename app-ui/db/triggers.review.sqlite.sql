CREATE TRIGGER IF NOT EXISTS trg_confirmed_header_no_update
BEFORE UPDATE ON verification WHEN OLD.status='confirmed'
BEGIN SELECT RAISE(ABORT, '已确认记录已锁定，请通过受控更正生成关联版本'); END;
CREATE TRIGGER IF NOT EXISTS trg_confirmed_measurement_no_update
BEFORE UPDATE ON verification_measurement
WHEN EXISTS(SELECT 1 FROM verification WHERE id=OLD.verification_id AND status='confirmed')
  OR EXISTS(SELECT 1 FROM verification WHERE id=NEW.verification_id AND status='confirmed')
BEGIN SELECT RAISE(ABORT, '已确认测量已锁定'); END;
CREATE TRIGGER IF NOT EXISTS trg_confirmed_measurement_no_insert
BEFORE INSERT ON verification_measurement
WHEN EXISTS(SELECT 1 FROM verification WHERE id=NEW.verification_id AND status='confirmed')
BEGIN SELECT RAISE(ABORT, '已确认测量已锁定'); END;
CREATE TRIGGER IF NOT EXISTS trg_confirmed_measurement_no_delete
BEFORE DELETE ON verification_measurement
WHEN EXISTS(SELECT 1 FROM verification WHERE id=OLD.verification_id AND status='confirmed')
BEGIN SELECT RAISE(ABORT, '已确认测量已锁定'); END;
CREATE TRIGGER IF NOT EXISTS trg_confirmed_extra_no_update
BEFORE UPDATE ON verification_extra
WHEN EXISTS(SELECT 1 FROM verification WHERE id=OLD.verification_id AND status='confirmed')
  OR EXISTS(SELECT 1 FROM verification WHERE id=NEW.verification_id AND status='confirmed')
BEGIN SELECT RAISE(ABORT, '已确认现场状态已锁定'); END;
CREATE TRIGGER IF NOT EXISTS trg_confirmed_extra_no_delete
BEFORE DELETE ON verification_extra
WHEN EXISTS(SELECT 1 FROM verification WHERE id=OLD.verification_id AND status='confirmed')
BEGIN SELECT RAISE(ABORT, '已确认现场状态已锁定'); END;
CREATE TRIGGER IF NOT EXISTS trg_confirmed_extra_no_insert
BEFORE INSERT ON verification_extra
WHEN EXISTS(SELECT 1 FROM verification WHERE id=NEW.verification_id AND status='confirmed')
BEGIN SELECT RAISE(ABORT, '已确认现场状态已锁定'); END;
