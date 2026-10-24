# 手机与本地电脑接口约定 V1.0

本文是手机端已采用的接口草案，供本地后端与网页端共同对接。真实后端如字段不同，集中修改客户端映射并同步本文，不能只改网页或手机一侧。

## 通用约定

- 手机和网页访问同一个电脑后端与数据库，不直接互相连接。电脑执行识别和权限检查。
- 基础地址示例 `http://192.168.1.100:8000`；统一前缀 `/api/v1`。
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

- `GET /tasks`：分页任务列表，项至少包含 task_id、filename、status、created_at、record_id。
- `GET /tasks/{task_id}`：下述任务详情；必须检查任务归属。

```json
{
  "task_id":"t1","status":"processing","stage":"recognizing",
  "progress_percent":35,"message":"正在识别稳定读数",
  "record_id":null,"error":null,"updated_at":"2026-10-24T10:00:05+08:00"
}
```

status：queued / processing / completed / failed。stage：queued / preprocessing / recognizing / evaluating / saving / completed / failed。progress_percent 为 0～100 或 null，未知时手机显示阶段和不确定进度，不能伪造百分比。error 为 `{code,message,retryable}` 或 null。completed 后提供 record_id；任务详情前台每 3 秒查询一次，终态、离开页面或进入后台时停止轮询。

## 只读记录

`GET /records` 支持 page、page_size、balance_id、date_from、date_to、record_status、overall_result。日期为 YYYY-MM-DD，起止均包含，日期语义以校验开始时间的业务时区为准。响应项包括 id、balance_name、record_status、overall_result、created_at、updated_at。

`GET /records/{id}` 详情：

```json
{
  "id":"r1","balance_id":"b1","balance_name":"实验室天平",
  "weight_set_id":"w1","weight_set_name":"标准砝码组",
  "department":"实验室","video_start_time":"2026-10-24T09:30:00+08:00",
  "record_status":"draft","version":1,
  "overall_result":null,"daily_release_status":null,
  "cleaning":null,"level":null,"internal_calibration":null,"external_calibration":null,
  "measurements":[{
    "measurement_seq":1,"nominal_value_g":"20",
    "raw_value":"20.0000","raw_unit":"g","normalized_value_g":"20.0000",
    "measurement_time":"2026-10-24T09:30:12+08:00","measurement_video_offset_s":12,
    "lower_limit_g":"19.9900","upper_limit_g":"20.0100",
    "item_result":"pass","needs_review":false,"anomalies":[]
  }],
  "remark":null,"updated_at":"2026-10-24T09:31:00+08:00"
}
```

完整正常结果为三组各三次共九次。上例只展示一项字段结构。measurement_seq=1～9；raw_unit 为 g/mg；原始字符串保留精度，mg /1000 换算由电脑执行。缺失结果对应字段使用 null 并标 needs_review / anomalies，不以零填补。

record_status：draft / pending_review / returned / confirmed；item_result、overall_result：pass / fail / null；daily_release_status：usable / unusable / null。清洁、水平、内外校字段约定布尔值或 null（是/否/未核对），如真实后端采用更细状态，需要同步客户端。九次全部合格与当日允许使用是两个结论。±0.05% 含边界、复核锁定、版本更正与权限均由电脑执行。

手机无测量修改、提交复核、复核确认 API 调用。已确认记录只读，受控更正由网页与后端保留原版本、修改人、时间及原因。上传自手机和网页的视频应进入同一任务、记录及审计体系。
