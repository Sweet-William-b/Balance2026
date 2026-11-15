-- ===========================================================================
-- 迁移 2：手机端任务 + 记录更新时间
-- ===========================================================================
-- 版本      : 2
-- 背景      : 《天平六组接口协议》要求手机与网页上传进入同一套任务流程，
--             任务要能落库、分页重查、幂等重试，因此新增任务表。
--
-- ★ 只追加，不修改迁移 1。
-- ★ 任务表使用应用层 UUID 与 ISO 时间，保持数据库无关写法。
-- ===========================================================================

-- 记录最后更新时间（协议 GET /records/{id} 要求返回 last_updated）
ALTER TABLE verification ADD COLUMN updated_at VARCHAR(32) NULL;


-- 识别任务：手机上传与网页本地文件共用
CREATE TABLE recognition_task (
    id                 VARCHAR(36)  NOT NULL,
    client_request_id  VARCHAR(64)  NOT NULL,
    user_id            VARCHAR(36)  NOT NULL,
    source             VARCHAR(16)  NOT NULL,
    balance_id         VARCHAR(36)  NOT NULL,
    weight_set_id      VARCHAR(36)  NOT NULL,
    department         VARCHAR(64)  NOT NULL,
    video_file_id      VARCHAR(36)  NULL,
    video_start_time   VARCHAR(32)  NOT NULL,
    status             VARCHAR(16)  NOT NULL,
    stage              VARCHAR(24)  NOT NULL,
    progress_percent   NUMERIC(5,2) NULL,
    message            TEXT         NULL,
    error_code         VARCHAR(64)  NULL,
    error_message      TEXT         NULL,
    record_id          VARCHAR(36)  NULL,
    created_at         VARCHAR(32)  NOT NULL,
    started_at         VARCHAR(32)  NULL,
    finished_at        VARCHAR(32)  NULL,
    updated_at         VARCHAR(32)  NOT NULL,
    CONSTRAINT pk_recognition_task PRIMARY KEY (id),
    CONSTRAINT uq_recognition_task_client UNIQUE (user_id, client_request_id),
    CONSTRAINT ck_recognition_task_source CHECK (source IN ('mobile', 'web')),
    CONSTRAINT ck_recognition_task_status CHECK (
        status IN ('queued', 'processing', 'completed', 'failed')
    ),
    CONSTRAINT ck_recognition_task_stage CHECK (
        stage IN ('queued', 'preprocessing', 'recognizing', 'evaluating',
                  'saving', 'completed', 'failed')
    ),
    CONSTRAINT ck_recognition_task_progress CHECK (
        progress_percent IS NULL OR (progress_percent >= 0 AND progress_percent <= 100)
    ),
    CONSTRAINT fk_recognition_task_user FOREIGN KEY (user_id) REFERENCES user_account (id),
    CONSTRAINT fk_recognition_task_balance FOREIGN KEY (balance_id) REFERENCES balance (id),
    CONSTRAINT fk_recognition_task_weight_set FOREIGN KEY (weight_set_id) REFERENCES weight_set (id),
    CONSTRAINT fk_recognition_task_video FOREIGN KEY (video_file_id) REFERENCES file_object (id),
    CONSTRAINT fk_recognition_task_record FOREIGN KEY (record_id) REFERENCES verification (id)
);

CREATE INDEX ix_recognition_task_user ON recognition_task (user_id, created_at);
CREATE INDEX ix_recognition_task_status ON recognition_task (status, created_at);
