# 与 Balance2026 现有后端的对接状态

当前手机端为 Flutter Android 视频采集端，承担登录、拍摄或选择完整视频、核对基础信息、暂存、上传与只读查询。电脑完成识别与判定，网页端完成核对和复核。

## 已核实的差异

| 项目 | 手机当前联调实现 | 仓库现有后端 |
|---|---|---|
| 地址 | 模拟器通过 `10.0.2.2:8000` 访问本目录模拟服务 | `app-ui/server.py` 默认 `127.0.0.1:8770` |
| 接口前缀 | `/api/v1` | `/api` |
| 登录 | username/password，Bearer，access_token | `/api/login`，loginName/password，Cookie 会话，token/expiresAt |
| 受控目录 | `/balances`、`/weight-sets` | `/api/catalog` |
| 视频来源 | multipart 上传手机视频文件 | `/api/pick` 弹电脑文件对话框，`/api/run` 读取电脑本地视频路径 |
| 任务 | `/tasks` 与 task_id | `/api/run`、`/api/poll`、`/api/result`，runId 与 recordId |
| 记录 | snake_case 字段与独立状态映射 | `/api/records`，包含 recordNo、balanceId、videoStartedAt、measurements 等结构 |

依据为本次读取的主分支 `app-ui/server.py`、`app-ui/api/routes.py`、`auth_api.py`、`recognition_api.py`、`services/recognition.py` 和 `services/records.py`。仅完成代码阅读，未声称两端联调成功。

## 后续接入步骤

1. 后端增加经过身份校验的视频接收接口，完整保存手机视频，校验类型、大小、完整性和幂等编号，再关联现有记录及识别流程。
2. 手机端适配现有会话、权限、目录、任务和记录结构，保持同一账号与网页数据一致。不要用电脑文件选择接口代替手机上传。
3. 电脑服务按实验室网络约定监听局域网地址；真机配置电脑 IP。用真实完整视频验证上传、任务归属、进度、九次结果与记录状态。

当前 `tools/mock_server.py` 只供手机端独立联调，不调用识别模型，生成的数据明确标记为模拟数据。
