-- v2: recoverable runs, editable evidence-backed drafts and versioned catalogues.
ALTER TABLE user_account ADD COLUMN employee_code VARCHAR(64) NULL;
ALTER TABLE user_account ADD COLUMN department VARCHAR(64) NULL;
CREATE UNIQUE INDEX uq_user_employee_code ON user_account(employee_code);
ALTER TABLE balance ADD COLUMN effective_at VARCHAR(32) NULL;
ALTER TABLE balance ADD COLUMN config_version INTEGER NOT NULL DEFAULT 1;
ALTER TABLE balance ADD COLUMN internal_calib_method VARCHAR(32) NULL;
ALTER TABLE weight_set ADD COLUMN effective_at VARCHAR(32) NULL;
ALTER TABLE weight_set ADD COLUMN config_version INTEGER NOT NULL DEFAULT 1;
ALTER TABLE verification ADD COLUMN template_version VARCHAR(32) NOT NULL DEFAULT 'SRS-1.0';
ALTER TABLE verification ADD COLUMN config_snapshot_id VARCHAR(36) NULL;
ALTER TABLE verification ADD COLUMN recognized_operator_code VARCHAR(64) NULL;
ALTER TABLE verification ADD COLUMN identity_note TEXT NULL;
ALTER TABLE verification ADD COLUMN video_start_confirmed SMALLINT NOT NULL DEFAULT 0;
ALTER TABLE verification ADD COLUMN updated_at VARCHAR(32) NULL;
ALTER TABLE verification ADD COLUMN latest_run_id VARCHAR(36) NULL;
CREATE TABLE verification_measurement_v2 (
    id                    VARCHAR(36)   NOT NULL,
    verification_id       VARCHAR(36)   NOT NULL,
    seq                   INTEGER       NOT NULL,
    group_index           INTEGER       NOT NULL,
    repeat_index          INTEGER       NOT NULL,
    nominal_g             NUMERIC(18,6) NULL,
    raw_display_value     VARCHAR(64)   NULL,
    raw_display_unit      VARCHAR(8)    NULL,
    decimal_places        INTEGER       NULL,
    normalized_g          NUMERIC(18,6) NULL,
    lower_limit_g         NUMERIC(18,6) NULL,
    upper_limit_g         NUMERIC(18,6) NULL,
    judgement             VARCHAR(16)   NULL,
    measured_at           VARCHAR(32)   NULL,
    video_offset_sec      NUMERIC(12,3) NULL,
    confidence            NUMERIC(9,6)  NULL,
    needs_review          SMALLINT      NOT NULL DEFAULT 0,
    review_note           VARCHAR(255)  NULL,
    is_corrected          SMALLINT      NOT NULL DEFAULT 0,
    original_raw_value    VARCHAR(64)   NULL,
    original_normalized_g NUMERIC(18,6) NULL,
    corrected_at          VARCHAR(32)   NULL,
    corrected_by          VARCHAR(36)   NULL,
    corrected_reason      TEXT          NULL,
    CONSTRAINT pk_verification_measurement PRIMARY KEY (id),
    CONSTRAINT uq_verification_measurement_seq UNIQUE (verification_id, seq),
    CONSTRAINT ck_measurement_seq     CHECK (seq >= 1),
    CONSTRAINT ck_measurement_unit    CHECK (raw_display_unit IN ('g', 'mg')),
    CONSTRAINT ck_measurement_judge   CHECK (
        judgement IS NULL OR judgement IN ('pass', 'fail', 'undetermined')
    ),
    CONSTRAINT ck_measurement_flags   CHECK (needs_review IN (0, 1) AND is_corrected IN (0, 1)),
    CONSTRAINT fk_measurement_verification FOREIGN KEY (verification_id) REFERENCES verification (id),
    CONSTRAINT fk_measurement_corrected_by FOREIGN KEY (corrected_by)    REFERENCES user_account (id)
);
INSERT INTO verification_measurement_v2 (id,verification_id,seq,group_index,repeat_index,nominal_g,raw_display_value,raw_display_unit,decimal_places,normalized_g,lower_limit_g,upper_limit_g,judgement,measured_at,video_offset_sec,confidence,needs_review,review_note,is_corrected,original_raw_value,original_normalized_g,corrected_at,corrected_by,corrected_reason) SELECT id,verification_id,seq,group_index,repeat_index,nominal_g,raw_display_value,raw_display_unit,decimal_places,normalized_g,lower_limit_g,upper_limit_g,judgement,measured_at,video_offset_sec,confidence,needs_review,review_note,is_corrected,original_raw_value,original_normalized_g,corrected_at,corrected_by,corrected_reason FROM verification_measurement;
DROP TABLE verification_measurement;
ALTER TABLE verification_measurement_v2 RENAME TO verification_measurement;

CREATE INDEX ix_measurement_verification ON verification_measurement(verification_id,seq);
CREATE INDEX ix_measurement_nominal ON verification_measurement(nominal_g);
ALTER TABLE verification_measurement ADD COLUMN range_id VARCHAR(36) NULL;
ALTER TABLE verification_measurement ADD COLUMN candidate_id VARCHAR(64) NULL;
ALTER TABLE verification_measurement ADD COLUMN evidence_json TEXT NULL;
ALTER TABLE verification_measurement ADD COLUMN original_raw_unit VARCHAR(8) NULL;
ALTER TABLE verification_measurement ADD COLUMN display_timestamp NUMERIC(12,6) NULL;
ALTER TABLE verification_measurement ADD COLUMN reviewed SMALLINT NOT NULL DEFAULT 0;
ALTER TABLE verification_measurement ADD COLUMN time_source VARCHAR(32) NULL;
CREATE TABLE config_snapshot_v2 (
    id                 VARCHAR(36)   NOT NULL,
    verification_id    VARCHAR(36)   NOT NULL,
    version_no         INTEGER NOT NULL DEFAULT 1,
    balance_serial_no  VARCHAR(64)   NOT NULL,
    balance_model      VARCHAR(64)   NULL,
    range_index        INTEGER       NULL,
    max_value_g        NUMERIC(18,6) NULL,
    division_mg        NUMERIC(18,6) NULL,
    tolerance_pct      NUMERIC(9,6)  NULL,
    rule_version       VARCHAR(32)   NULL,
    weight_set_no      VARCHAR(64)   NULL,
    captured_at        VARCHAR(32)   NOT NULL,
    CONSTRAINT pk_config_snapshot PRIMARY KEY (id),
    CONSTRAINT uq_config_snapshot_verification UNIQUE (verification_id, version_no),
    CONSTRAINT fk_config_snapshot_verification FOREIGN KEY (verification_id) REFERENCES verification (id)
);
INSERT INTO config_snapshot_v2 (id,verification_id,balance_serial_no,balance_model,range_index,max_value_g,division_mg,tolerance_pct,rule_version,weight_set_no,captured_at) SELECT id,verification_id,balance_serial_no,balance_model,range_index,max_value_g,division_mg,tolerance_pct,rule_version,weight_set_no,captured_at FROM config_snapshot;
CREATE TABLE config_snapshot_weight_v2 (
    id             VARCHAR(36)   NOT NULL,
    snapshot_id    VARCHAR(36)   NOT NULL,
    nominal_g      NUMERIC(18,6) NOT NULL,
    lower_limit_g  NUMERIC(18,6) NOT NULL,
    upper_limit_g  NUMERIC(18,6) NOT NULL,
    repeat_count   INTEGER       NOT NULL,
    CONSTRAINT pk_config_snapshot_weight PRIMARY KEY (id),
    CONSTRAINT uq_snapshot_weight_nominal UNIQUE (snapshot_id, nominal_g),
    CONSTRAINT ck_snapshot_weight_repeat CHECK (repeat_count >= 1),
    CONSTRAINT fk_snapshot_weight_snapshot FOREIGN KEY (snapshot_id)
        REFERENCES config_snapshot_v2 (id)
);
INSERT INTO config_snapshot_weight_v2 (id,snapshot_id,nominal_g,lower_limit_g,upper_limit_g,repeat_count) SELECT id,snapshot_id,nominal_g,lower_limit_g,upper_limit_g,repeat_count FROM config_snapshot_weight;
DROP TABLE config_snapshot_weight;
DROP TABLE config_snapshot;
ALTER TABLE config_snapshot_v2 RENAME TO config_snapshot;
ALTER TABLE config_snapshot_weight_v2 RENAME TO config_snapshot_weight;

ALTER TABLE config_snapshot_weight ADD COLUMN range_id VARCHAR(36) NULL;
ALTER TABLE config_snapshot ADD COLUMN balance_config_version INTEGER NULL;
ALTER TABLE config_snapshot ADD COLUMN weight_set_config_version INTEGER NULL;
ALTER TABLE config_snapshot ADD COLUMN balance_effective_at VARCHAR(32) NULL;
ALTER TABLE config_snapshot ADD COLUMN weight_set_effective_at VARCHAR(32) NULL;
ALTER TABLE config_snapshot ADD COLUMN catalog_json TEXT NULL;
UPDATE verification SET config_snapshot_id=(SELECT id FROM config_snapshot WHERE verification_id=verification.id);
CREATE TABLE config_snapshot_range (
 id VARCHAR(36) PRIMARY KEY, snapshot_id VARCHAR(36) NOT NULL,
 source_range_id VARCHAR(36) NOT NULL, range_index INTEGER NOT NULL,
 max_value_g NUMERIC(18,6) NOT NULL, division_mg NUMERIC(18,6) NOT NULL,
 tolerance_pct NUMERIC(9,6) NOT NULL,
 FOREIGN KEY(snapshot_id) REFERENCES config_snapshot(id)
);
CREATE TABLE balance_weight (
 id VARCHAR(36) PRIMARY KEY, balance_id VARCHAR(36) NOT NULL,
 range_id VARCHAR(36) NULL, nominal_g NUMERIC(18,6) NOT NULL,
 lower_limit_g NUMERIC(18,6) NOT NULL, upper_limit_g NUMERIC(18,6) NOT NULL,
 repeat_count INTEGER NOT NULL DEFAULT 3 CHECK(repeat_count=3),
 UNIQUE(balance_id,nominal_g), FOREIGN KEY(balance_id) REFERENCES balance(id),
 FOREIGN KEY(range_id) REFERENCES balance_range(id)
);
CREATE TABLE catalog_revision (
 id VARCHAR(36) PRIMARY KEY, object_type VARCHAR(24) NOT NULL,
 object_id VARCHAR(36) NOT NULL, version_no INTEGER NOT NULL,
 effective_at VARCHAR(32) NOT NULL, captured_at VARCHAR(32) NOT NULL,
 actor_id VARCHAR(36) NULL, detail TEXT NOT NULL,
 UNIQUE(object_type,object_id,version_no)
);
CREATE TABLE recognition_run (
 id VARCHAR(36) PRIMARY KEY, verification_id VARCHAR(36) NOT NULL,
 owner_id VARCHAR(36) NOT NULL, status VARCHAR(16) NOT NULL,
 video_path TEXT NOT NULL, output_dir TEXT NOT NULL,
 video_info TEXT NOT NULL, error TEXT NULL,
 created_at VARCHAR(32) NOT NULL, finished_at VARCHAR(32) NULL,
 FOREIGN KEY(verification_id) REFERENCES verification(id),
 FOREIGN KEY(owner_id) REFERENCES user_account(id),
 CHECK(status IN ('running','done','failed','stopped','interrupted'))
);
CREATE INDEX ix_run_owner_created ON recognition_run(owner_id,created_at);
