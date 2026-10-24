# 天平校验手机 App

Android / Flutter 实现。电脑负责识别、判定与保存；手机负责登录、视频采集上传、进度与只读查询。

当前源码版本 **1.0.4+5**，手机端按简洁的现场采集界面实现。此目录上传至仓库的 `phone` 分支，仓库原有网页、后端和识别引擎保持原有目录结构。

**对接状态：当前手机使用本目录的模拟服务与 `/api/v1` 接口草案，尚未对接仓库现有的 `8770` 后端。** 现有后端使用 `/api/login`、Cookie 和 `/api/run`，还需补手机视频接收接口及客户端映射。详见 [实际后端对接说明](docs/BACKEND_INTEGRATION.md)；[原接口草案](docs/API.md) 供联调参考，不代表现有后端已实现。

本次源码不包含 APK、构建缓存、个人配置、运行数据库、登录凭证或上传的视频。历史安装包需另行传递；1.0.4 的静态检查和 5 项测试已通过，本机最近一次 APK 构建受到 Gradle 本地转换缓存异常影响，不能将旧 APK 标为 1.0.4。

## 已实现

- 配置电脑地址并测试连接；账号登录、加密保存凭证、到期重新登录、退出注销。
- 系统相机拍摄 / 系统选择器选择视频；天平、砝码组、部门、视频开始时间及确认。
- 从电脑读取上传格式、大小、时长规则；检查视频有效时长；显示实际发送进度与等待确认状态。
- 取消、失败重试、保留待上传文件和信息；请求编号支持服务端幂等，避免未知结果时重复创建任务。
- 前台任务详情每 3 秒查询电脑进度；后台暂停；网络异常与处理失败分别提示。
- 授权任务列表、记录分页、状态与日期筛选、手动刷新最新状态。
- 原始数值和单位、换算读数、上下限、九次测量、逐次判定、证据秒数、异常、汇总、放行和版本状态只读展示。
- 手机没有识别模型、测量编辑、提交复核或复核确认入口。

## 运行

### 直接安装测试包

将 `deliverables/balance-mobile-1.0.3-test.apk` 传到安卓手机后安装，或运行 `adb install -r <APK完整路径>`。最低 Android 7.0（API 24）。首次联调先在电脑启动下文模拟服务，再填写电脑地址。测试账号 `operator` / `demo123456` 只适用于模拟服务。

1.0.3 面向工作人员精简界面：浅色页头、蓝色主按钮、统一圆角及间距；首页优先拍摄，只有确有本机待上传视频时才显示“继续上次采集”。采集页缩短说明，文件名单行显示，“暂存 / 上传到电脑”固定在底部。重新拍摄或选择视频前确认替换，取消时保留原视频；无法读取的新视频不会替换旧视频。说明书没有专门的手机 UI 图，手机布局按现场采集流程独立设计。

1.0.2 按用户确认将手机定位为视频与基础信息采集端：登录后首页主入口为“拍摄校验视频”，直接调用系统相机；可选择已有视频，核对天平、砝码套装、部门和实际开始时间。视频及信息可保留为本机的一份待上传采集，从“继续采集 / 上传”恢复。上传至同一局域网电脑后，由电脑完成识别和判定。

已有待上传采集时，可在首页“继续上次采集”恢复；点击拍摄或选择新视频时，先确认是否替换，取消不会清除原视频。当前每个账号和电脑地址只保留一份待上传采集，上传失败不会清除它。首次登录和天平/砝码目录核对需要连接电脑服务；支持会话内暂时断开连接时保留视频，不承诺完整离线登录与多份采集管理。

1.0.1 前端参照需求规格说明书第 3.4～3.7 节及图 3-2、3-3、3-4、4-1，采用深蓝标题、蓝色按钮、白色面板，补充工作台概览、最近记录、分步上传、处理步骤及按砝码分组的只读明细。详见 [界面对应说明](docs/UI_REFERENCE.md)。

### 源码运行

本机已发现 Flutter `D:\Tools\flutter`、Android SDK `D:\Android\Sdk` 和 Android Studio Java `D:\and\jbr`。

```powershell
flutter pub get
flutter run -d emulator-5554
flutter build apk --debug
```

默认地址 `http://10.0.2.2:8000` 是安卓模拟器访问宿主电脑的地址。真机在登录页“配置连接”填写电脑局域网 IPv4 地址，例如 `http://192.168.1.100:8000`。手机和电脑使用同一局域网，后端监听局域网网卡并开放实际端口；地址不包含 `/api/v1`。

当前 Flutter 分析工具在中文路径会发生内部协议错误，可映射项目父目录后运行：

```powershell
subst N: "C:\Users\zzz\OneDrive\桌面\软件项目管理"
Set-Location N:\mobile_app
flutter analyze
flutter test
```

盘符已被占用时换成其他空闲盘符。编译时不要来回切换路径。Java 下载依赖如需代理，应按本机实际代理设置 Java 系统属性；不将个人代理写入项目。Android 明文 HTTP 已开启，用于约定的本地局域网服务。

本机首次下载后的 Flutter Android 运行库缓存位于 `D:\Android\flutter-maven`，通过不提交源码的 `android/local.properties` 中 `flutter.localMaven` 配置启用；也支持环境变量 `LOCAL_FLUTTER_MAVEN`。其他电脑未配置时自动使用 Flutter 官方仓库。Gradle 已限制构建内存及并行数，关闭 Kotlin 跨盘增量缓存，以适应本机项目与 Pub 缓存位于不同盘符的情况。

## 独立联调（模拟服务）

```powershell
python tools/mock_server.py
```

仅监听本机，供模拟器连接。若需要真机联调，显式加 `--host 0.0.0.0`。默认端口 8000；使用真实后端时停止该服务，避免端口冲突。

测试账号：`operator` / `demo123456`；只读测试账号：`viewer` / `demo123456`。

该服务不运行识别模型。上传文件会原样保存在 `tools/mock_data`，并生成明确标注的合成九次读数。App 顶部会显示“联调测试服务 · 结果为模拟数据”。正式后端不应返回 `health.mode=test`。测试账号仅对本地模拟服务有效。

## 验证

```powershell
flutter analyze
flutter test
python tools/test_contract.py
flutter test integration_test/app_test.dart -d emulator-5554
```

接口测试要求模拟服务运行，使用 `tools/fixtures/sample.mp4` 合成测试视频。模拟器集成测试的文件选择器使用测试替身，视频元数据解析、表单、实际网络上传、进度、结果与退出使用真实实现；系统相机与系统选择器需另外人工验证。具体执行结果见 [测试记录](docs/TEST_RESULTS.md)。

本机可用内存紧张时，先关闭本项目模拟器编译测试包，再停止 Gradle、启动模拟器并运行预编译测试，避免边编译边模拟：

```powershell
flutter build apk --debug --target integration_test/app_test.dart --target-platform android-x64 --no-pub
Copy-Item build/app/outputs/flutter-apk/app-debug.apk build/integration-test.apk
# 设置 JAVA_HOME 为 Android Studio JBR 后执行；随后启动 Balance_API35 模拟器。
./android/gradlew.bat --stop
# 等待模拟器开机完成；清除旧运行的 VM 服务日志，避免驱动连接到旧端口。
adb logcat -c
flutter drive --driver test_driver/integration_test.dart --target integration_test/app_test.dart --use-application-binary build/integration-test.apk -d emulator-5554 --no-pub
```

测试包会自动执行测试，不作为日常安装包交付。重新运行 `flutter build apk --debug` 可生成正常 App。

APK 为开发测试版本。当前 release 模板使用开发签名，正式分发前应由团队配置正式签名；不将私钥提交源码。未接入队友真实后端和识别模块之前，不能将模拟联调视为真实识别或最终验收通过。

## 交给队友对接

将 `docs/API.md` 发给后端负责人。电脑后端实现同一套身份、目录、上传、任务和记录接口；网页和手机共享后端数据。先对齐字段与权限，再用一份真实完整校验视频联调。电脑仅断开外网时，局域网连接仍需保留。

真机验收时核对：安装与相机录像、系统选择完整视频、局域网上传、断网重试、账号权限、九次读数和网页状态一致。App 的测试包无需安装 Flutter 环境；电脑服务需保持运行。
