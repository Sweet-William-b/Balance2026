# 手机与本地电脑接口对接 V1.1

本文记录手机 1.1.0 与 `web` 分支 `968dab7` 的实际对接字段，更新于 2026-11-12。后端详细说明见仓库 `web` 分支的 `docs/手机端接口对照.md`。

## 通用约定

- 手机和网页访问同一个电脑后端与数据库，不直接互相连接。电脑执行识别和权限检查。
- 基础地址示例 `http://192.168.1.100:8770`；统一前缀 `/api/v1`。
- UTF-8 JSON；上传使用 multipart/form-data；授权头 `Authorization: Bearer <access_token>`。
- ID 为字符串；数值精度字段为十进制字符串（如 `"20.0000"`）；日期时间为带时区 ISO 8601；视频偏移为秒。
- 未知值为 `null`；不能编造读数；网络异常不改变任务状态。测量不合格不等于识别任务失败。
- 列表请求 `page` 从 1 开始、`page_size=20`，响应 `{items:[],page:1,page_size:20,total:0}`；按当前用户权限过滤。
- 错误响应示例：`{"error":{"code":"VIDEO_FORMAT_UNSUPPORTED","message":"视频格式不支持","retryable":false},"request_id":"req-1"}`。
- HTTP 状态：400 参数、401 未登录/到期、403 无权、404 无资源/不可见、409 幂等冲突、413 文件过大、415 格式不支持、422 字段校验、500/503 电脑处理或服务异常。

## 连接、身份和目录

| 方法 | 路径（均带统一前缀） | 请求 / 响应 |
|---|---|---|
| GET | /health | 无需登录；`{"status":"ok"}`；模拟服务额外 `"mode":"test"` |
| POST | /auth/login | 请求 username、password；返回 access_token、token_type=`Bearer`、expires_at、user |
| GET | /auth/me | 直接返回当前 user 对象 |
| POST | /auth/logout | 撤销当前 token，成功返回 200 或 204 |
| GET | /balances | `{items:[{id,name,model}]}`，仅返回当前用户可用天平 |
| GET | /weight-sets | `{items:[{id,name}]}`，仅返回可用砝码组 |
| GET | /upload-policy | allowed_extensions 字符串数组、max_file_size_bytes 整数/null、max_duration_seconds 整数/null |

user 对象：`{"id":"u1","name":"程佳伟","roles":["operator"],"permissions":["task:create","task:read","record:read"]}`。手机按权限显示入口，后端仍须逐次授权。密码只用于本次登录，不保存。凭证使用系统安全存储。

## 上传并创建任务

`POST /tasks`，multipart 字段：

| 字段 | 类型 / 含义 |
|---|---|
| file | 原始视频文件 |
| client_request_id | UUID，同一次上传在网络失败重试时复用 |
| balance_id | 目录中的天平 ID |
| weight_set_id | 目录中的砝码组 ID |
| video_start_time | 用户核对的视频开始时间，带时区 |
| department | 使用部门 |
| source | 固定 `mobile` |

电脑完整接收、校验和持久化文件之后创建任务，返回 201：

```json
{"task_id":"t1","status":"queued","record_id":null,"created_at":"2026-10-24T10:00:00+08:00"}
```

同一用户、同一 client_request_id、相同内容重试返回现有 task_id（200/201）；相同编号但内容不同返回 409。幂等信息与任务创建应以事务和唯一约束保证。不能因前端显示 100% 就认定任务创建成功。首版整文件重传，不约定断点续传。

## 任务进度

- `GET /tasks` 返回 task_id、balance_serial、weight_set_no、status、source、created_at、record_id 等字段。
- `GET /tasks/{task_id}`：下述任务详情；必须检查任务归属。

```json
{
  "task_id":"t1","status":"processing","stage":"recognizing",
  "progress_percent":35,"message":"正在识别稳定读数",
  "record_id":null,"error":null,"updated_at":"2026-10-24T10:00:05+08:00"
}
```

status 为 queued / processing / completed / failed。stage 为 queued / preprocessing / recognizing / evaluating / saving / completed / failed。progress_percent 为 0～100 或 null，未知时手机显示阶段和不确定进度。error 为 `{code,message,retryable}` 或 null。手机上传已确认开始时间，完成后可通过 record_id 查询记录。网页来源任务若 needs_start_time=true，手机提示在网页补时间。前台每 3 秒查询，终态或进入后台时停止轮询。

## 记录查询与核对

`GET /records` 支持 page、page_size、balance_id、date_from、date_to、record_status、overall_result。日期为 YYYY-MM-DD。响应项包括 record_id、record_no、balance_name、verified_on、record_status、overall_result、version_no、updated_at，默认包含授权草稿。

`GET /records/{id}` 详情：

```json
{
  "record_id":"r1","record_no":"R-20261112-001",
  "balance":{"id":"b1","name":"实验室天平","model":"FA2204B"},
  "weight_set":{"id":"w1","name":"FM-05"},
  "operator":{"id":"u1","name":"李一"},
  "department":"实验室","verified_on":"2026-11-12",
  "video_started_at":"2026-11-12T09:30:05+08:00",
  "record_status":"draft","version_no":1,
  "overall_result":null,"daily_release_status":null,
  "cleaning_status":null,"level_status":null,
  "internal_calibration_result":null,"external_calibration_result":null,
  "last_updated":"2026-11-12T09:35:05+08:00",
  "measurements":[{
    "measurement_seq":1,"nominal_value_g":"20",
    "raw_value":"20.0000","raw_unit":"g","normalized_value_g":"20.0000",
    "normalized_value_g_display":"20.0000",
    "measurement_time":"2026-10-24T09:30:12+08:00","measurement_video_offset_s":12,
    "lower_limit_g":"19.9900","upper_limit_g":"20.0100",
    "item_result":"pass","needs_review":false,"anomalies":[]
  }],
  "remark":null,"updated_at":"2026-10-24T09:31:00+08:00"
}
```

完整正常结果为三组各三次共九次。上例只展示一项字段结构。measurement_seq=1～9；raw_unit 为 g/mg；原始字符串保留精度，mg /1000 换算由电脑执行。缺失结果对应字段使用 null 并标 needs_review / anomalies，不以零填补。

record_status 为 draft / pending_review / returned / confirmed。item_result、overall_result 为 pass / fail / null。daily_release_status 为 usable / unusable / null。清洁及水平为 ok / abnormal / null，内外校为 pass / fail / na / null。手机优先显示 normalized_value_g_display，保留后端显示精度。复核人员、时间和意见使用 reviewer、reviewed_at、review_comment。判定、复核锁定和版本更正由电脑执行。

详情的 `review_actions` 列出当前用户可用的操作。旧服务缺少此字段，App 仅查询。
`video_url` 指向同一电脑服务的原视频，使用 Bearer 登录凭证，支持 HTTP Range。
校验人员只可核对自己的草稿、退回记录或待复核记录。已确认记录走网页的受控更正。

以下接口均为 JSON 请求，带当前详情的整数 `version_no`，成功返回更新后的完整详情。版本冲突返回 409。

| 接口 | 请求字段 |
|---|---|
| PATCH /records/{id}/measurements | `reason` 和 `measurements` 列表。每条传 `seq`，取 `review_seq` 或缺测槽位的 `measurement_seq`。修改时带 `rawDisplayValue`、`rawDisplayUnit`、`videoOffsetSec`，可选 `candidateId`。有视频起点时传 `measuredAt: null`，由电脑推算时间。 |
| PATCH /records/{id}/conditions | 四项使用前检查，以及异常时必填的 `abnormal_note`。 |
| POST /records/{id}/operator-verification | `operator_id` 和 `reason`。只接受详情返回的本人工号对应账号。 |
| POST /records/{id}/submit | 传当前版本。服务检查九次测量、使用前条件和人员核验，送往网页复核。 |

修改待复核记录会撤回草稿。再次提交后，复核人员按最新版本在网页确认。