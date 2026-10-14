-- ===========================================================================
-- 电子天平日常校验视频分析系统 —— 数据库结构
-- ===========================================================================
-- 版本      : 1
-- 制定日期  : 2026-10-12
-- 依据      : SRS-EBVA-001 V1.0
--
-- ★ 本文件是「数据库无关」的标准 SQL ★
--   因为「数据库是否分离部署」尚未在设计评审中确定，本文件必须同时能在
--   SQLite 与 PostgreSQL 上建立。因此：
--
--   【禁用清单】
--     ✗ AUTOINCREMENT / SERIAL      → 主键一律用应用层生成的 UUID（VARCHAR(36)）
--     ✗ datetime('now') / NOW()     → 时间一律由应用层生成后作为参数传入
--     ✗ 数据库特有的 UPSERT 语法     → 先查后写，或标准 UPDATE
--     ✗ PRAGMA / SET 语句            → 只在 db/connection.py 里出现
--     ✗ CREATE TRIGGER ... RAISE     → 触发器语法不通用，见 triggers.sqlite.sql
--     ✗ 数据库特有的 JSON 函数        → 结构化数据用子表，不用 JSON 字段
--
--   【时间格式】
--     所有时间列均为 VARCHAR(32)，内容为 ISO 8601 带时区偏移，
--     例如 '2026-10-12T17:40:13+08:00'。ISO 8601 的字典序与时间序一致，
--     因此范围查询可以直接用字符串比较，无需数据库的日期函数。
--
--   【布尔】
--     用 SMALLINT + CHECK (col IN (0,1))，不用 BOOLEAN（SQLite 没有该类型）。
--
--   【枚举】
--     用 VARCHAR + CHECK (col IN (...))，不用数据库特有的 ENUM 类型。
--
--   【数值】
--     原始示值必须存字符串（见 verification_measurement.raw_display_value），
--     因为 SRS 5.1 要求「不得四舍五入、截断或以换算值代替原始示值」——
--     存成数值会丢掉末尾的零，而末尾的零是精度证据。
--     规范化值与限值用 NUMERIC(18,6)；判定一律在应用层做。
-- ===========================================================================


-- ===========================================================================
-- 一、账户与权限
-- ===========================================================================

-- 用户账户（SRS 4.6.1）
-- ★ 账户只停用、不删除 —— FR-PER-01 要求「停用后历史记录中的人员信息仍可追溯」。
--   因此没有任何 DELETE 路径，只有 status 从 active 变为 disabled。
CREATE TABLE user_account (
    id                VARCHAR(36)  NOT NULL,
    login_name        VARCHAR(64)  NOT NULL,
    display_name      VARCHAR(64)  NOT NULL,
    role              VARCHAR(16)  NOT NULL,
    status            VARCHAR(16)  NOT NULL,
    password_hash     VARCHAR(255) NOT NULL,
    password_salt     VARCHAR(64)  NOT NULL,
    password_algo     VARCHAR(32)  NOT NULL,
    password_iter     INTEGER      NOT NULL,
    must_change_pwd   SMALLINT     NOT NULL DEFAULT 0,
    created_at        VARCHAR(32)  NOT NULL,
    created_by        VARCHAR(36)  NULL,
    updated_at        VARCHAR(32)  NULL,
    updated_by        VARCHAR(36)  NULL,
    disabled_at       VARCHAR(32)  NULL,
    disabled_by       VARCHAR(36)  NULL,
    last_login_at     VARCHAR(32)  NULL,
    failed_login_cnt  INTEGER      NOT NULL DEFAULT 0,
    CONSTRAINT pk_user_account        PRIMARY KEY (id),
    CONSTRAINT uq_user_account_login  UNIQUE (login_name),
    CONSTRAINT ck_user_account_role   CHECK (role IN ('admin', 'operator', 'reviewer')),
    CONSTRAINT ck_user_account_status CHECK (status IN ('active', 'disabled')),
    CONSTRAINT ck_user_account_pwdflag CHECK (must_change_pwd IN (0, 1)),
    CONSTRAINT fk_user_account_created_by FOREIGN KEY (created_by) REFERENCES user_account (id),
    CONSTRAINT fk_user_account_disabled_by FOREIGN KEY (disabled_by) REFERENCES user_account (id)
);

CREATE INDEX ix_user_account_role   ON user_account (role);
CREATE INDEX ix_user_account_status ON user_account (status);


-- 会话
CREATE TABLE session (
    token         VARCHAR(128) NOT NULL,
    user_id       VARCHAR(36)  NOT NULL,
    issued_at     VARCHAR(32)  NOT NULL,
    expires_at    VARCHAR(32)  NOT NULL,
    last_seen_at  VARCHAR(32)  NULL,
    revoked_at    VARCHAR(32)  NULL,
    client_ip     VARCHAR(64)  NULL,
    user_agent    VARCHAR(255) NULL,
    CONSTRAINT pk_session PRIMARY KEY (token),
    CONSTRAINT fk_session_user FOREIGN KEY (user_id) REFERENCES user_account (id)
);

CREATE INDEX ix_session_user    ON session (user_id);
CREATE INDEX ix_session_expires ON session (expires_at);


-- ===========================================================================
-- 二、审计日志
-- ===========================================================================

-- 审计日志（FR-AUD-01）
-- ★ 只追加，永不修改或删除。
--   应用层不提供任何 UPDATE/DELETE 路径；
--   数据库层再上一道锁 —— 见 triggers.sqlite.sql。
--
-- ★ actor_login / actor_role 是冗余保存的：
--   即使账户改名或角色变更，历史日志仍然显示"当时是谁、以什么身份"操作的。
CREATE TABLE audit_log (
    id            VARCHAR(36)  NOT NULL,
    occurred_at   VARCHAR(32)  NOT NULL,
    actor_id      VARCHAR(36)  NULL,
    actor_login   VARCHAR(64)  NULL,
    actor_role    VARCHAR(16)  NULL,
    action        VARCHAR(32)  NOT NULL,
    target_type   VARCHAR(32)  NULL,
    target_id     VARCHAR(64)  NULL,
    before_value  TEXT         NULL,
    after_value   TEXT         NULL,
    result        VARCHAR(16)  NOT NULL,
    detail        TEXT         NULL,
    client_ip     VARCHAR(64)  NULL,
    CONSTRAINT pk_audit_log PRIMARY KEY (id),
    CONSTRAINT ck_audit_log_action CHECK (action IN (
        'login',                  -- 登录
        'import',                 -- 导入视频
        'correct',                -- 识别修正
        'submit',                 -- 提交复核
        'review',                 -- 复核（确认 / 退回）
        'config_change',          -- 配置变更（账户 / 天平 / 砝码套装）
        'export',                 -- 导出 PDF
        'controlled_correction',  -- 受控更正
        -- FR-AUD-01 列举了八类"关键行为"，但 FR-AUTH-02 的验收要点另外要求
        -- 「越权操作被拒绝并记录」，所以这里多一个动作类型。
        'access_denied'           -- 越权被拒
    )),
    CONSTRAINT ck_audit_log_result CHECK (result IN ('success', 'denied', 'failed'))
);

CREATE INDEX ix_audit_log_time   ON audit_log (occurred_at);
CREATE INDEX ix_audit_log_actor  ON audit_log (actor_id, occurred_at);
CREATE INDEX ix_audit_log_target ON audit_log (target_type, target_id);


-- ===========================================================================
-- 三、基础台账
-- ===========================================================================

-- 天平清单（FR-CFG-01）
-- ★ 停用不删除：SRS 4.6.3(4) 要求「历史记录不得因天平清单后续变更而改变」。
CREATE TABLE balance (
    id            VARCHAR(36) NOT NULL,
    serial_no     VARCHAR(64) NOT NULL,
    model         VARCHAR(64) NULL,
    department    VARCHAR(64) NULL,
    range_type    VARCHAR(16) NOT NULL,
    status        VARCHAR(16) NOT NULL,
    rule_version  VARCHAR(32) NOT NULL,
    note          TEXT        NULL,
    created_at    VARCHAR(32) NOT NULL,
    created_by    VARCHAR(36) NULL,
    updated_at    VARCHAR(32) NULL,
    updated_by    VARCHAR(36) NULL,
    disabled_at   VARCHAR(32) NULL,
    disabled_by   VARCHAR(36) NULL,
    CONSTRAINT pk_balance            PRIMARY KEY (id),
    CONSTRAINT uq_balance_serial     UNIQUE (serial_no),
    CONSTRAINT ck_balance_rangetype  CHECK (range_type IN ('single', 'dual')),
    CONSTRAINT ck_balance_status     CHECK (status IN ('active', 'disabled'))
);

CREATE INDEX ix_balance_status ON balance (status);


-- 天平量程（单量程 1 条，双量程 2 条 —— BR-07）
CREATE TABLE balance_range (
    id             VARCHAR(36)   NOT NULL,
    balance_id     VARCHAR(36)   NOT NULL,
    range_index    INTEGER       NOT NULL,
    max_value_g    NUMERIC(18,6) NOT NULL,
    division_mg    NUMERIC(18,6) NOT NULL,
    tolerance_pct  NUMERIC(9,6)  NOT NULL,
    created_at     VARCHAR(32)   NOT NULL,
    updated_at     VARCHAR(32)   NULL,
    CONSTRAINT pk_balance_range       PRIMARY KEY (id),
    CONSTRAINT uq_balance_range_index UNIQUE (balance_id, range_index),
    CONSTRAINT ck_balance_range_index CHECK (range_index >= 1),
    CONSTRAINT ck_balance_range_max   CHECK (max_value_g > 0),
    CONSTRAINT ck_balance_range_div   CHECK (division_mg > 0),
    CONSTRAINT fk_balance_range_balance FOREIGN KEY (balance_id) REFERENCES balance (id)
);


-- 砝码套装（BR-05：唯一号标识一整盒足够完成校验的砝码）
CREATE TABLE weight_set (
    id           VARCHAR(36) NOT NULL,
    set_no       VARCHAR(64) NOT NULL,
    status       VARCHAR(16) NOT NULL,
    note         TEXT        NULL,
    created_at   VARCHAR(32) NOT NULL,
    created_by   VARCHAR(36) NULL,
    updated_at   VARCHAR(32) NULL,
    updated_by   VARCHAR(36) NULL,
    disabled_at  VARCHAR(32) NULL,
    disabled_by  VARCHAR(36) NULL,
    CONSTRAINT pk_weight_set        PRIMARY KEY (id),
    CONSTRAINT uq_weight_set_no     UNIQUE (set_no),
    CONSTRAINT ck_weight_set_status CHECK (status IN ('active', 'disabled'))
);


-- 套装内的单个砝码
CREATE TABLE weight_item (
    id              VARCHAR(36)   NOT NULL,
    weight_set_id   VARCHAR(36)   NOT NULL,
    item_no         VARCHAR(64)   NULL,
    nominal_g       NUMERIC(18,6) NOT NULL,
    created_at      VARCHAR(32)   NOT NULL,
    CONSTRAINT pk_weight_item        PRIMARY KEY (id),
    CONSTRAINT uq_weight_item_nominal UNIQUE (weight_set_id, nominal_g),
    CONSTRAINT ck_weight_item_nominal CHECK (nominal_g > 0),
    CONSTRAINT fk_weight_item_set FOREIGN KEY (weight_set_id) REFERENCES weight_set (id)
);


-- ===========================================================================
-- 四、校验记录
-- ===========================================================================

-- 校验记录主表（FR-REC-01）
-- ★ status 状态机（SRS 4.6.2）：draft → pending_review → confirmed / rejected
-- ★ corrects_id：受控更正产生的「更正版本」指向被更正的原记录；
--   原记录保持 confirmed 不变，从而满足「受控更正不得覆盖原记录」。
CREATE TABLE verification (
    id                  VARCHAR(36)  NOT NULL,
    record_no           VARCHAR(64)  NOT NULL,
    status              VARCHAR(24)  NOT NULL,
    version_no          INTEGER      NOT NULL DEFAULT 1,
    balance_id          VARCHAR(36)  NULL,
    weight_set_id       VARCHAR(36)  NULL,
    department          VARCHAR(64)  NULL,
    operator_id         VARCHAR(36)  NULL,
    reviewer_id         VARCHAR(36)  NULL,
    video_file_id       VARCHAR(36)  NULL,
    video_started_at    VARCHAR(32)  NULL,
    verified_on         VARCHAR(10)  NULL,
    time_status         VARCHAR(24)  NULL,
    overall_result      VARCHAR(16)  NULL,
    release_status      VARCHAR(24)  NULL,
    remark              VARCHAR(255) NOT NULL DEFAULT '无',
    operator_signed_at  VARCHAR(32)  NULL,
    reviewer_signed_at  VARCHAR(32)  NULL,
    created_at          VARCHAR(32)  NOT NULL,
    created_by          VARCHAR(36)  NULL,
    submitted_at        VARCHAR(32)  NULL,
    submitted_by        VARCHAR(36)  NULL,
    reviewed_at         VARCHAR(32)  NULL,
    reviewed_by         VARCHAR(36)  NULL,
    reject_reason       TEXT         NULL,
    locked_at           VARCHAR(32)  NULL,
    corrects_id         VARCHAR(36)  NULL,
    CONSTRAINT pk_verification          PRIMARY KEY (id),
    CONSTRAINT uq_verification_recordno UNIQUE (record_no),
    CONSTRAINT ck_verification_status CHECK (status IN (
        'draft', 'pending_review', 'confirmed', 'rejected'
    )),
    CONSTRAINT ck_verification_result CHECK (
        overall_result IS NULL OR overall_result IN ('pass', 'fail', 'undetermined')
    ),
    CONSTRAINT ck_verification_release CHECK (
        release_status IS NULL OR release_status IN ('usable', 'unusable', 'undetermined')
    ),
    CONSTRAINT ck_verification_timestatus CHECK (
        time_status IS NULL OR time_status IN ('complete', 'date_only', 'missing', 'conflict')
    ),
    CONSTRAINT fk_verification_balance   FOREIGN KEY (balance_id)    REFERENCES balance (id),
    CONSTRAINT fk_verification_weightset FOREIGN KEY (weight_set_id) REFERENCES weight_set (id),
    CONSTRAINT fk_verification_operator  FOREIGN KEY (operator_id)   REFERENCES user_account (id),
    CONSTRAINT fk_verification_reviewer  FOREIGN KEY (reviewer_id)   REFERENCES user_account (id),
    CONSTRAINT fk_verification_corrects  FOREIGN KEY (corrects_id)   REFERENCES verification (id)
);

CREATE INDEX ix_verification_status   ON verification (status, submitted_at);
CREATE INDEX ix_verification_operator ON verification (operator_id, created_at);
CREATE INDEX ix_verification_balance  ON verification (balance_id, verified_on);
CREATE INDEX ix_verification_reviewer ON verification (reviewer_id, reviewed_at);


-- 九次测量明细（FR-REC-01 / BR-01 / BR-03 / SRS 5.1）
-- ★ raw_display_value 是字符串 —— 这是硬要求，见文件头的「数值」说明。
-- ★ 原始值与规范化值同时保留（SRS 4.6.3(2)）。
-- ★ measured_at 允许为空：实测视频无录制钟表标签，绝对测量时间可能拿不到；
--   此时以 video_offset_sec（视频时间轴位置）为准。
CREATE TABLE verification_measurement (
    id                    VARCHAR(36)   NOT NULL,
    verification_id       VARCHAR(36)   NOT NULL,
    seq                   INTEGER       NOT NULL,
    group_index           INTEGER       NOT NULL,
    repeat_index          INTEGER       NOT NULL,
    nominal_g             NUMERIC(18,6) NOT NULL,
    raw_display_value     VARCHAR(64)   NOT NULL,
    raw_display_unit      VARCHAR(8)    NOT NULL,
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

CREATE INDEX ix_measurement_verification ON verification_measurement (verification_id, seq);
CREATE INDEX ix_measurement_nominal      ON verification_measurement (nominal_g);


-- 记录表附加状态（FR-REC-05 / BR-08 / BR-09）
CREATE TABLE verification_extra (
    verification_id      VARCHAR(36) NOT NULL,
    inner_calib_method   VARCHAR(64) NULL,
    inner_calib_status   VARCHAR(24) NULL,
    inner_calib_result   VARCHAR(24) NULL,
    outer_calib_result   VARCHAR(24) NULL,
    cleanliness          VARCHAR(24) NULL,
    level_status         VARCHAR(24) NULL,
    abnormal_note        TEXT        NULL,
    updated_at           VARCHAR(32) NULL,
    updated_by           VARCHAR(36) NULL,
    CONSTRAINT pk_verification_extra PRIMARY KEY (verification_id),
    CONSTRAINT ck_extra_inner_result CHECK (
        inner_calib_result IS NULL OR inner_calib_result IN ('pass', 'fail', 'na')
    ),
    CONSTRAINT ck_extra_outer_result CHECK (
        outer_calib_result IS NULL OR outer_calib_result IN ('pass', 'fail', 'na')
    ),
    CONSTRAINT ck_extra_cleanliness CHECK (
        cleanliness IS NULL OR cleanliness IN ('ok', 'abnormal')
    ),
    CONSTRAINT ck_extra_level CHECK (
        level_status IS NULL OR level_status IN ('ok', 'abnormal')
    ),
    CONSTRAINT fk_extra_verification FOREIGN KEY (verification_id) REFERENCES verification (id)
);


-- 版本痕迹（FR-REV-02 / FR-REC-04 / SRS 4.6.2）
-- 退回、重新提交、待复核期间修改、受控更正 —— 每一次变更都留一条。
CREATE TABLE verification_version (
    id               VARCHAR(36) NOT NULL,
    verification_id  VARCHAR(36) NOT NULL,
    version_no       INTEGER     NOT NULL,
    change_type      VARCHAR(24) NOT NULL,
    changed_at       VARCHAR(32) NOT NULL,
    changed_by       VARCHAR(36) NULL,
    reason           TEXT        NULL,
    before_value     TEXT        NULL,
    after_value      TEXT        NULL,
    CONSTRAINT pk_verification_version PRIMARY KEY (id),
    CONSTRAINT ck_version_change_type CHECK (change_type IN (
        'create',       -- 建立草稿
        'edit',         -- 草稿或待复核期间编辑
        'submit',       -- 提交复核
        'reject',       -- 退回
        'resubmit',     -- 退回后再次提交
        'confirm',      -- 复核确认
        'correct'       -- 受控更正
    )),
    CONSTRAINT fk_version_verification FOREIGN KEY (verification_id) REFERENCES verification (id),
    CONSTRAINT fk_version_changed_by   FOREIGN KEY (changed_by)      REFERENCES user_account (id)
);

CREATE INDEX ix_version_verification ON verification_version (verification_id, changed_at);


-- 受控更正申请（FR-REV-03 / SRS 4.6.2）
-- ★ 双人流程：校验人员发起 → 复核确认人员批准 → 生成更正版本。
--   记录本身在被更正期间保持 confirmed，不改变状态。
CREATE TABLE verification_correction (
    id                VARCHAR(36) NOT NULL,
    verification_id   VARCHAR(36) NOT NULL,
    requested_by      VARCHAR(36) NOT NULL,
    requested_at      VARCHAR(32) NOT NULL,
    reason            TEXT        NOT NULL,
    proposed_changes  TEXT        NULL,
    status            VARCHAR(16) NOT NULL,
    decided_by        VARCHAR(36) NULL,
    decided_at        VARCHAR(32) NULL,
    decision_note     TEXT        NULL,
    resulting_id      VARCHAR(36) NULL,
    CONSTRAINT pk_verification_correction PRIMARY KEY (id),
    CONSTRAINT ck_correction_status CHECK (status IN ('pending', 'approved', 'rejected')),
    CONSTRAINT fk_correction_verification FOREIGN KEY (verification_id) REFERENCES verification (id),
    CONSTRAINT fk_correction_requested_by FOREIGN KEY (requested_by)    REFERENCES user_account (id),
    CONSTRAINT fk_correction_decided_by   FOREIGN KEY (decided_by)      REFERENCES user_account (id),
    CONSTRAINT fk_correction_resulting    FOREIGN KEY (resulting_id)    REFERENCES verification (id)
);

CREATE INDEX ix_correction_status ON verification_correction (status, requested_at);


-- 配置快照（★ SRS 4.6.3(4)：历史记录不得因天平清单或模板后续变更而改变）
-- 记录必须冻结"当时"的天平参数与限值，查询时不能实时 join 天平清单。
CREATE TABLE config_snapshot (
    id                 VARCHAR(36)   NOT NULL,
    verification_id    VARCHAR(36)   NOT NULL,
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
    CONSTRAINT uq_config_snapshot_verification UNIQUE (verification_id),
    CONSTRAINT fk_config_snapshot_verification FOREIGN KEY (verification_id) REFERENCES verification (id)
);


-- 快照里的每个标准砝码及其限值（FR-RULE-01 / FR-QRY-02）
CREATE TABLE config_snapshot_weight (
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
        REFERENCES config_snapshot (id)
);


-- ===========================================================================
-- 五、文件索引
-- ===========================================================================
-- ★ 数据库只存路径，不存二进制。视频、PDF、关键帧在文件系统里。
CREATE TABLE file_object (
    id               VARCHAR(36)  NOT NULL,
    kind             VARCHAR(24)  NOT NULL,
    abs_path         VARCHAR(512) NOT NULL,
    rel_path         VARCHAR(512) NULL,
    size_bytes       BIGINT       NULL,
    sha256           VARCHAR(64)  NULL,
    mime             VARCHAR(64)  NULL,
    verification_id  VARCHAR(36)  NULL,
    created_at       VARCHAR(32)  NOT NULL,
    notes            TEXT         NULL,
    CONSTRAINT pk_file_object PRIMARY KEY (id),
    CONSTRAINT ck_file_object_kind CHECK (kind IN (
        'video', 'pdf', 'keyframe', 'run_output'
    )),
    CONSTRAINT fk_file_object_verification FOREIGN KEY (verification_id)
        REFERENCES verification (id)
);

CREATE INDEX ix_file_object_verification ON file_object (verification_id, kind);


-- ===========================================================================
-- 六、系统
-- ===========================================================================

-- schema 版本（迁移用）
CREATE TABLE schema_version (
    version      INTEGER      NOT NULL,
    applied_at   VARCHAR(32)  NOT NULL,
    description  VARCHAR(255) NULL,
    CONSTRAINT pk_schema_version PRIMARY KEY (version)
);


-- 系统参数（时区、保留期限、初始化标记等）
CREATE TABLE system_setting (
    setting_key    VARCHAR(64) NOT NULL,
    setting_value  TEXT        NULL,
    updated_at     VARCHAR(32) NOT NULL,
    updated_by     VARCHAR(36) NULL,
    CONSTRAINT pk_system_setting PRIMARY KEY (setting_key)
);
