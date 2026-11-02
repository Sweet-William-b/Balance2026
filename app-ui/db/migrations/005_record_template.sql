-- 记录模板 + 天平模板绑定 + 按量程砝码套装/固定三砝码。
-- 记录保存模板快照，历史记录不随模板修改而改变。

CREATE TABLE record_template (
    id              VARCHAR(36) NOT NULL,
    code            VARCHAR(64) NOT NULL,
    name            VARCHAR(64) NOT NULL,
    status          VARCHAR(16) NOT NULL,
    current_version INTEGER     NOT NULL DEFAULT 1,
    created_at      VARCHAR(32) NOT NULL,
    created_by      VARCHAR(36) NULL,
    updated_at      VARCHAR(32) NULL,
    updated_by      VARCHAR(36) NULL,
    CONSTRAINT pk_record_template PRIMARY KEY (id),
    CONSTRAINT uq_record_template_code UNIQUE (code),
    CONSTRAINT ck_record_template_status CHECK (status IN ('active', 'disabled'))
);

CREATE TABLE record_template_version (
    id           VARCHAR(36) NOT NULL,
    template_id  VARCHAR(36) NOT NULL,
    version_no   INTEGER     NOT NULL,
    schema_json  TEXT        NOT NULL,
    published_at VARCHAR(32) NOT NULL,
    published_by VARCHAR(36) NULL,
    CONSTRAINT pk_record_template_version PRIMARY KEY (id),
    CONSTRAINT uq_record_template_version UNIQUE (template_id, version_no),
    CONSTRAINT fk_record_template_version_template
        FOREIGN KEY (template_id) REFERENCES record_template (id)
);

CREATE INDEX ix_record_template_version_template
    ON record_template_version (template_id, version_no);

ALTER TABLE balance ADD COLUMN template_id VARCHAR(36) NULL;

ALTER TABLE balance_range ADD COLUMN weight_set_id VARCHAR(36) NULL;

CREATE TABLE balance_range_used_weight (
    range_id      VARCHAR(36) NOT NULL,
    position      INTEGER     NOT NULL,
    weight_item_id VARCHAR(36) NOT NULL,
    CONSTRAINT pk_balance_range_used_weight PRIMARY KEY (range_id, position),
    CONSTRAINT uq_balance_range_used_weight_item UNIQUE (range_id, weight_item_id),
    CONSTRAINT ck_balance_range_used_weight_pos CHECK (position IN (1, 2, 3)),
    CONSTRAINT fk_balance_range_used_weight_range
        FOREIGN KEY (range_id) REFERENCES balance_range (id) ON DELETE CASCADE,
    CONSTRAINT fk_balance_range_used_weight_item
        FOREIGN KEY (weight_item_id) REFERENCES weight_item (id)
);

CREATE INDEX ix_balance_range_used_weight_range
    ON balance_range_used_weight (range_id, position);

ALTER TABLE verification ADD COLUMN template_id VARCHAR(36) NULL;
ALTER TABLE verification ADD COLUMN template_version INTEGER NULL;
ALTER TABLE verification ADD COLUMN template_snapshot TEXT NULL;
