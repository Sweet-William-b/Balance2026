-- 验收修复：冻结凭证信息、原识别证据、人工核对、可还原正式版本及 PDF 关联。
ALTER TABLE verification ADD COLUMN frozen_context TEXT NULL;
ALTER TABLE verification ADD COLUMN visual_candidates TEXT NULL;
ALTER TABLE verification_measurement ADD COLUMN original_json TEXT NULL;
ALTER TABLE verification_measurement ADD COLUMN reviewed_by VARCHAR(36) NULL;
ALTER TABLE verification_measurement ADD COLUMN reviewed_at VARCHAR(32) NULL;
ALTER TABLE file_object ADD COLUMN version_no INTEGER NULL;
CREATE TABLE record_revision (
    verification_id VARCHAR(36) NOT NULL,
    version_no INTEGER NOT NULL,
    payload TEXT NOT NULL,
    created_at VARCHAR(32) NOT NULL,
    PRIMARY KEY (verification_id, version_no),
    FOREIGN KEY (verification_id) REFERENCES verification (id)
);
