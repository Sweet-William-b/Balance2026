-- 人员编号 + 视频人员核验。
-- 1) 校验人员增加人员编号（JY001/JY002），用于视频开头 OCR 比对。
-- 2) 任务冻结期望编号，并记录核验结果。
-- 3) 记录保存“已核验/未核验”和视频识别到的编号；不一致时不生成记录。

ALTER TABLE user_account ADD COLUMN employee_no VARCHAR(32) NULL;

CREATE UNIQUE INDEX ux_user_account_employee_no
    ON user_account (employee_no)
    WHERE employee_no IS NOT NULL;

ALTER TABLE recognition_task ADD COLUMN expected_employee_no VARCHAR(32) NULL;
ALTER TABLE recognition_task ADD COLUMN operator_identity_status VARCHAR(16) NULL;

ALTER TABLE verification ADD COLUMN operator_identity_status VARCHAR(16) NULL;
ALTER TABLE verification ADD COLUMN video_operator_no VARCHAR(32) NULL;
