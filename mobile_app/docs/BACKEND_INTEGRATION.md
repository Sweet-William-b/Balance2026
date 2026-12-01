# 与真实后端的接入状态

核对日期为 2026-11-12。手机版本为 1.1.0+6，后端对应 `web` 分支 `968dab78cd07e18cfb088831b3f53d1cb469bb69`。安装与测试结果见 [测试记录](TEST_RESULTS.md)。

## 已对齐的行为

| 项目 | 实际实现 |
|---|---|
| 连接 | 电脑局域网 IP 与 8770 端口，统一 `/api/v1` |
| 登录 | username/password，access_token，Bearer，使用网页同一账号及会话 |
| 可选目录 | `/balances`、`/weight-sets`、`/upload-policy` |
| 视频上传 | `/tasks` 接收 multipart，source 固定 mobile，完整视频及基础信息共同提交 |
| 上传重试 | 保留 client_request_id，内容不变时返回已有任务，冲突返回 409 |
| 任务查询 | `/tasks` 和 `/tasks/{id}`，读取真实阶段及进度，前台每 3 秒查询 |
| 网页任务 | needs_start_time=true 时提示在网页补时间 |
| 记录 | `/records` 与详情，支持草稿、待复核、退回和已确认状态 |
| 详情映射 | balance、weight_set、operator 嵌套对象，record_no、version_no、last_updated、video_started_at |
| 测量显示 | 原始字符串与单位，优先 normalized_value_g_display，逐次时间、限值、异常与证据秒数 |
| 使用前条件 | cleaning_status、level_status、internal_calibration_result、external_calibration_result 的状态文字 |
| 复核信息 | reviewer、reviewed_at、review_comment，以及异常说明 |
| 权限 | 采集入口按 task:create 控制，授权范围与后端一致，后台逐次校验 |

上传请求关闭连接复用，兼容后端在读取 multipart 请求体前拒绝权限的行为。网络失败和电脑处理失败分别提示，未拿到任务编号时保留本机视频。

视频时间优先读取容器元数据作为建议值，不以打开相机时刻替代实际拍摄开始时间。填写支持秒，用户确认后以带时区 ISO 8601 提交。选择天平时优先带出对应部门，允许工作人员核对。

## 电脑启动

在最新 `web` 分支的 `app-ui` 目录中，使用已有识别依赖环境运行以下命令。

```powershell
python -X utf8 server.py --host 0.0.0.0 --port 8770
```

电脑需允许局域网访问该端口。手机填写电脑的局域网 IP，模拟器通过 `10.0.2.2` 访问宿主电脑。测试已安装旧版时需在配置页核对保存的 8000 端口。

## 交付边界

手机负责视频和基础信息采集、上传，并支持校验人员对本人的记录回看原视频、核对或修正测量、填写使用前检查、核验人员和提交复核。CPU 识别、九次匹配、判定及存档仍在电脑服务完成，复核确认和受控更正在网页办理。手机的核对功能需要配套更新电脑服务。

本次真实后端接入测试使用独立测试库及合成记录，识别工作线程关闭。本机 Python 环境缺少 PaddleOCR、Paddle 和 faster-whisper，本次无法据此确认真实天平视频的完整 CPU 识别结果。团队目标电脑仍需完成完整视频识别、实体手机录像与选择器、实际局域网网络及断网恢复的联合验收。
