# 手机 App 测试记录

## 1.1.0 真实后端接入验证

日期为 2026-11-12，版本为 1.1.0+6。后端对应 `web` 分支 `968dab78cd07e18cfb088831b3f53d1cb469bb69`。以下检查使用独立测试数据库，未使用现用业务数据。后文保留的 1.0.x 结果属于旧版模拟服务验证。

| 检查 | 本次结果 |
|---|---|
| 静态检查 | `flutter analyze --no-pub` 通过，无问题 |
| 基础、布局及真实 HTTP 测试 | `flutter test --no-pub --dart-define=WEB_TEST_URL=http://127.0.0.1:8770`，6 项通过 |
| 记录详情映射 | 验证嵌套天平及套装、记录号、版本、使用前条件，后端格式化精度优先显示；窄屏布局无异常 |
| 实际文件上传 | 真实后端以 ffprobe 验证视频，multipart 上传成功、返回任务；落盘文件与样例源文件 SHA256 一致 |
| 幂等与权限 | 重试复用任务编号，内容冲突返回 409；未登录返回 401，复核账号上传返回 403，退出后凭证失效 |
| 网页与手机共用数据 | 使用网页 Cookie 查询到手机上传任务；同一记录的记录号、版本与状态一致 |
| 模拟器完整流程 | Android API 35 x86_64、Asia/Shanghai 时区，真实后端登录、正常记录列表入口、九次明细、视频选择、读取实际时长、目录、秒级时间、上传、排队进度及退出全部通过。日志为 `tools/web-emulator-test.log` |
| 普通安装包 | `balance-mobile-1.1.0-test.apk` 构建、安装及正常登录页启动成功，versionCode 6、最低 API 24，包含 ARM32、ARM64、x86_64，核验 Flutter 运行资源完整 |

### 复现模拟器检查

隔离后端以 `BALANCE_TASK_WORKER=0` 启动，测试库使用 `python -m db.seed_demo --with-records`。样例视频由独立的本机文件服务提供。手机文件选择器使用测试替身，后端、HTTP 登录、Android 视频元数据读取、表单、上传及安全存储使用实际实现。

```powershell
python -m http.server 8803 --bind 127.0.0.1 --directory tools/fixtures
# 在另一个终端中运行
adb shell cmd alarm set-timezone Asia/Shanghai
flutter build apk --debug --target integration_test/web_app_test.dart --target-platform android-x64 --no-pub
Copy-Item build/app/outputs/flutter-apk/app-debug.apk build/web-integration-test.apk
flutter drive --driver test_driver/integration_test.dart --target integration_test/web_app_test.dart --use-application-binary build/web-integration-test.apk -d emulator-5554 --no-pub
```

测试包会自动运行测试。日常试用安装 `deliverables/balance-mobile-1.1.0-test.apk`，该包使用正常 `lib/main.dart` 入口。

### 验证边界与本机环境

测试上传使用 3 秒合成 MP4，记录详情来自后端种子数据。本次未运行真实识别工作线程，测试所用 Python 环境缺少 Paddle、PaddleOCR 和 faster-whisper。完整真实天平录像的 CPU 识别、实体手机摄像头与系统选择器、实际局域网中断恢复仍需在团队目标环境联合验收。

本次恢复本机缺失的 Flutter 引擎缓存，隔离旧的 Gradle/Flutter 构建缓存并重新生成运行资源。C 盘空间不足时，将本项目 `build` 迁至 `D:\Cache\Balance2026-mobile-build-20261112`，原 `mobile_app/build` 保留目录联接。相关旧缓存也保留在 D 盘的本次任务专用缓存目录中。

安装包 SHA256 为 `56dea73ce06803ca4a84395874b6386a7f74cc64be785605d71a36c95637801c`。使用开发签名，正式分发由团队配置正式签名。

## 历史验证

以下为 2026-10-24 的 1.0.x Android 开发测试记录。

## 1.0.3 工作人员界面调整验证

首页精简为主拍摄入口、按本机实际文件显示的待上传采集、简洁进度及最近记录。采集页将暂存和上传操作固定在底部；视频文件名单行省略显示，视频要求默认收起，替换已有视频需要确认。角色用中文显示，日期时间转换为可读的本地时间格式。

`flutter test --no-pub` 5 项通过，`flutter analyze --no-pub` 无问题。新增检查使用真实临时文件与已有采集数据，验证取消替换时不调用相机、不改变已保存的视频路径；同时验证窄屏下上传按钮位于可见区域。预览图片由 Flutter 实际组件渲染，仍使用样例数据。此版未重复实体摄像头及真实识别验收，之前 1.0.2 的模拟器录像实测记录保留在下文。

交付定位为工作人员试用版。真实用户验收需在约定实体手机上完成一次完整校验视频采集，观察是否需要指导才能完成拍摄、核对、暂存恢复及上传，并核对电脑收到的视频与基础信息；真实后端与 CPU 识别联调仍由团队联合完成。

## 1.0.2 采集端调整验证

首页调整为拍摄、选择已有视频和继续待上传采集。采集页保留天平、砝码套装、部门、开始时间及核对确认，可显式保存到本机。修正目录暂时不可用时恢复已有采集的下拉框异常。

`flutter analyze --no-pub` 无问题；`flutter test --no-pub` 4 项通过。界面检查额外验证点击首页拍摄入口会请求相机来源一次，自动进入采集页。此检查使用视频选择器测试替身，不等于真实相机录像测试；采集页预览位于 `docs/screenshots/collection-form.png`。

随后使用正常入口的 1.0.2 APK 在 Android API 35 模拟器手动验证：安装成功；登录后点击“拍摄校验视频”直接进入系统 `com.android.camera2` 录像界面；完成约 9.6 秒测试录像，返回后显示约 0.9 MB 与有效时长，本机生成 MP4 文件。选择天平及砝码套装，填写部门 `Lab`，确认时间并保存到手机；强制关闭 App、重新启动后，从“继续采集 / 上传”恢复相同视频、天平、砝码套装、部门及时间确认状态。最后上传该视频，电脑模拟服务返回 201 并创建任务，App 开始轮询处理进度。

证据图片：`collection-emulator.png`（模拟器采集首页）、`collection-camera.png`（系统录像界面）、`collection-recorded.png`（录像返回及文件信息）、`collection-restored-fields.png`（重启恢复的基础信息）。录像画面来自模拟器虚拟摄像头，不是真实天平校验；识别结果仍由模拟服务合成。实体手机摄像头与真实完整校验录像仍须最终验收。

## 1.0.1 前端调整验证

按需求说明书第 3.4～3.7 节调整界面，具体对应见 [UI_REFERENCE.md](UI_REFERENCE.md)。`flutter analyze --no-pub` 无问题；基础测试与新增的窄屏界面检查合计 4 项通过，已检查实际组件渲染的登录、工作台和分组明细图片。渲染预览使用合成数据，不能替代模拟器、真机或真实后端联调；以下 1.0.0 的端到端验证范围与限制仍保留。

## 环境与范围

- Windows，Flutter 3.44.6 / Dart 3.12.2，Android SDK 36，JBR 21。
- Android API 35 Google APIs x86_64 模拟器，720 × 1280，密度 320。
- 电脑服务：本项目 `tools/mock_server.py`；模拟器通过 `10.0.2.2:8000` 实际 HTTP 通信。
- 视频：`tools/fixtures/sample.mp4`，3 秒合成视频，仅供上传联调，非真实天平识别样本。

## 已执行检查

| 检查 | 结果与证据 |
|---|---|
| 静态检查 | `flutter analyze`：No issues found |
| 基础测试 | `flutter test`：3 项通过；地址校验、十进制和零显示、登录必填 |
| 模拟服务接口测试 | `python tools/test_contract.py`：5 项通过；未登录拒绝、错误密码、只读用户权限、退出凭证撤销、上传与幂等及归属检查 |
| 完整文件上传 | 对上传原始字节进行 SHA-256 比对；相同请求编号重复上传返回同一任务，内容冲突返回 409 |
| 任务与记录 | 实际轮询任务并读取九次合成结果；保留原始 `20.0000` 字符串；模拟结果不作真实放行结论 |
| Android 安装 | 测试 APK 安装成功，应用正常启动，无启动崩溃 |
| 模拟器 UI 流程 | 已实际跑通登录、读取目录、选取测试文件、读取时长、填写表单、上传创建任务、轮询、查看九次结果，滚动到第九次测量 |
| 完整自动测试 | 尚未取得整套通过结果。已执行到退出前；脚本先后遇到返回按钮定位、退出按钮滚动定位及资源紧张下的下拉菜单时序问题，均已修正，最后重跑受模拟器内存不足阻断 |
| 最新交付 APK | 正常入口 `lib/main.dart` 重新构建成功，APK 签名校验通过；最低 API 24，包含 ARMv7、ARM64、x86_64。最后重建后的再次安装检查受模拟器环境阻断 |

模拟服务的权限与幂等测试只验证接口约定和联调实现，正式后端须独立通过相同测试。

## 自动化方式

模拟器测试替换系统视频选择器，提供已知测试文件；其余视频时长读取、表单填写、登录、网络上传、任务轮询和只读结果展示使用实际实现。源文件：`integration_test/app_test.dart`。

本机采用先编译 APK、停止 Gradle、再启动模拟器运行 `flutter drive --use-application-binary` 的方式，避免编译与模拟器同时消耗过多内存。启动前清除旧 logcat，避免测试驱动误连旧 VM 服务端口。

最后一次重跑时，模拟器报 Windows commit charge 不足及内存分配失败，未关闭用户其他应用或修改系统虚拟内存设置。释放资源后可按 README 重跑；系统视频选择器、录像和退出登录的最终 UI 验证仍需补齐。不能将上述部分流程结果表述为完整自动测试通过。

## 仍需团队联合验收

- 约定的实体安卓手机安装、系统录像、完整长视频选择和局域网上传。
- 接入真实后端及 CPU 识别模块，用真实完整校验视频验证任务、九次测量、异常及视频证据。
- 手机与网页使用同一账号核对可见记录、最新复核状态、已确认记录及更正版本的一致性。
- 长视频耗时、断开局域网后的提示与重试、电脑断开外网后的完整运行。

手机没有测量编辑和复核入口。模拟服务生成的数据均为合成数据，不能作为真实识别准确率、真实放行或项目最终验收的证据。
