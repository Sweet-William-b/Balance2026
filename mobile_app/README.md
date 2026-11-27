# 天平校验手机 App

Flutter Android 视频采集与核对端，当前版本 **1.4.0+10**。使用 `phone` 分支同一版本的电脑服务。电脑负责 CPU 识别和判定，校验人员可在手机或网页核对并送审，复核人员在网页确认。

## 工作人员操作

1. 电脑运行 `Start-LAN.cmd`，在网页打开“手机连接”。
2. 手机与电脑连接同一 Wi-Fi，在登录页“配置连接”里扫一扫。App 验证服务后自动保存地址并返回登录页。下次使用会沿用此地址。也可手动填写 `http://电脑局域网IP:8770`。
3. 使用校验人员账号登录，选好天平，核对带出的砝码套装、标称值及有效期。固定手机并拍清编号卡、显示屏和秤盘，全程连续录制，也可选择已有完整视频。
4. 核对部门和精确到秒的实际拍摄开始时间，然后上传。视频自带时间可作为填写参考，仍需工作人员确认。
5. 查看上传与电脑处理进度，从任务结果或“我的记录”进入详情，逐次回看视频、确认读数或填写修正原因。完成使用前检查和所需的人员核验后提交。待复核记录修正后回到草稿，需要重新提交。

同一账号和电脑可暂存多份视频。首次使用时请联网登录并同步清单。电脑暂时不在线时，可用缓存清单连续采集；核对时间后加入待上传，缺少信息的草稿可从列表继续编辑。App 在前台或重新打开后逐条补传。电脑返回任务编号后才移除本机该队列项，重试复用请求编号。离线拍摄或主动暂存的记录由网页复核人员确认手机时间。

现场拍摄前需确认天平与砝码、两张编号卡、秤盘与显示屏入镜。确认时间随记录上传，网页可回看录像片头。选择已有视频时按原录像核对，现场检查项不会自动补填。

## 安装与运行

本次安装包为 `android/Balance2026-Android-test.apk`，使用开发签名，包含 ARM32、ARM64 和 x86_64。正式分发需要团队的正式签名。APK 通过本地文件交付，Git 保存源码。

```powershell
adb install -r android/Balance2026-Android-test.apk
flutter pub get
flutter run -d emulator-5554
```

模拟器新安装默认连接 `http://10.0.2.2:8770`。已安装旧版会保留原连接地址，升级后在“配置连接”核对实际端口。真机填写电脑局域网 IP。

本机环境为 Flutter `D:\Tools\flutter`、Android SDK `D:\Android\Sdk`、Java `D:\and\jbr`。本机 Flutter 分析工具需使用英文盘符路径，示例将项目父目录映射到 N 盘。

```powershell
subst N: "C:\Users\zzz\OneDrive\桌面\软件项目管理"
Set-Location N:\mobile_app
flutter analyze --no-pub
flutter test --no-pub
flutter build apk --debug --no-pub
```

本机可选 Flutter Maven 缓存由未提交的 `android/local.properties` 中 `flutter.localMaven` 指定，其他开发机可使用自己的正常依赖源。

## 接口与验证

接口采用 `/api/v1`、Bearer 登录和 multipart 视频上传。手机任务与网页共用数据库及队列。记录详情读取嵌套设备信息、版本、使用前条件、复核意见以及后端格式化的测量值。原始 g/mg 示值按原文展示，缺失读数显示缺失及待核对状态。手机保存核对和提交时携带记录版本，遇到并发修改会保留表单并提示对照电脑最新记录。旧电脑服务仍支持查看结果。

详见 [接口字段](docs/API.md)、[真实后端接入说明](docs/BACKEND_INTEGRATION.md) 和 [测试记录](docs/TEST_RESULTS.md)。

使用隔离测试库和 `BALANCE_TASK_WORKER=0` 启动真实后端后，可运行实际 HTTP 接口测试。测试要求该隔离库已用 `python -m db.seed_demo --with-records` 写入合成演示数据，测试会上传样例文件并创建任务。

```powershell
flutter test --no-pub test/backend_contract_test.dart --dart-define=WEB_TEST_URL=http://127.0.0.1:8770
```

模拟器流程测试使用 `integration_test/web_app_test.dart`，测试视频由单独的本机文件服务提供，文件选择器使用测试替身。后端、登录、视频元数据读取和上传为真实实现。具体运行方式与验证边界见测试记录。

## 旧模拟服务

`tools/mock_server.py` 只用于手机独立调试，使用 8000 端口，生成明确标记的合成数据。连接它时显式配置地址或传入 `--dart-define=API_BASE_URL=http://10.0.2.2:8000`。测试账号及旧版验证记录只适用于该模拟服务。
