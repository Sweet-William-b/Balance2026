-- 天平台账字段与 Excel《天平清单》对齐：
--   天平编号仍用 serial_no（F001），新增设备唯一号/内部校正方式/默认砝码套装。
-- 记录的“固定使用的三个砝码”单独存关联表，不能把整盒套装削成三个。

ALTER TABLE balance ADD COLUMN device_serial VARCHAR(64) NULL;
ALTER TABLE balance ADD COLUMN internal_calibration_method VARCHAR(16) NULL;
ALTER TABLE balance ADD COLUMN default_weight_set_id VARCHAR(36) NULL;

CREATE UNIQUE INDEX ux_balance_device_serial
    ON balance (device_serial)
    WHERE device_serial IS NOT NULL;

CREATE TABLE balance_used_weight (
    balance_id      VARCHAR(36) NOT NULL,
    position        INTEGER     NOT NULL,
    weight_item_id  VARCHAR(36) NOT NULL,
    CONSTRAINT pk_balance_used_weight PRIMARY KEY (balance_id, position),
    CONSTRAINT uq_balance_used_weight_item UNIQUE (balance_id, weight_item_id),
    CONSTRAINT ck_balance_used_weight_pos CHECK (position IN (1, 2, 3)),
    CONSTRAINT fk_balance_used_weight_balance
        FOREIGN KEY (balance_id) REFERENCES balance (id),
    CONSTRAINT fk_balance_used_weight_item
        FOREIGN KEY (weight_item_id) REFERENCES weight_item (id)
);

CREATE INDEX ix_balance_used_weight_balance
    ON balance_used_weight (balance_id, position);
