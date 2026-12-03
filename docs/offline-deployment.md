# 完整离线包：安装、启动与发布

## 使用者：解压后启动

适用目标：Windows 10/11 x64，电脑 CPU 识别。请先把发布 ZIP 完整解压到 Windows 能正常打开的本地目录，保留外层文件。下载、桌面、带中文和空格的目录均可使用。

1. 双击 `启动.cmd`（等同于 `Start-Web.cmd`）。需要手机访问时，双击 `Start-LAN.cmd`。
2. 首次启动自动校验并解开随包提供的 `app.zip`，通常把内置 Python、依赖和模型安装到 `%LOCALAPPDATA%\B26` 下的版本目录。程序再启动网页并打开 `http://127.0.0.1:8770/`。外层解压目录只存放启动脚本、安装资源和安卓 APK。
3. 全新数据库首次启动时自动创建四个内置账户、默认「单日天平校验记录表」、三台初始天平 F001/F002/F003 和整盒砝码 FM-5。初始台账供上手和核对，正式使用前请核实设备、砝码与检定信息，并修改公开初始口令。重新启动和恢复已有库时沿用现场数据。包内没有预制数据库、录像或演示校验记录。
4. 保持命令行窗口运行；停止时回到该窗口按 Ctrl+C，等待程序退出。

运行目录根据 Windows 当前账户选择。特殊环境可预设 `BALANCE_INSTALL_ROOT`，指定一个较短、可写的本地目录。若运行目录含中文，启动器还会为 Paddle 自动准备英文模型缓存。首次启动请为运行环境预留约 3 GB 本地空间。

目标电脑不需要安装 Git、Python、pip、Flutter 或 Android Studio；启动过程不安装依赖、不下载模型，也不修改系统 PATH。

手机联调时，电脑双击 `Start-LAN.cmd`，手机与电脑连接同一局域网。安卓手机安装 `android/Balance2026-Android-test.apk`，在网页打开“手机连接”，用 App 的“扫一扫”读取对应网卡的二维码。验证通过后 App 会自动保存地址并返回登录页，下次继续使用该地址。也可手动填 `http://电脑局域网IP:8770`。该 APK 沿用当前内部测试签名；正式分发需团队签名。iOS 尚未实现。若 Windows 询问网络访问权限，按所在受控局域网的实际需要由使用者配置。

手机 1.4.0 的核对功能需与本包电脑服务配套。电脑识别完成后，校验人员可从任务结果或“我的记录”打开校验核对，回看原视频、修正并送审。复核人员在网页确认。

电脑模式和局域网模式使用同一个默认端口。切换模式时在原窗口按 Ctrl+C，退出后启动所需模式。若同一端口已被占用，新窗口会显示错误；浏览器只在服务启动成功后打开。需要使用其他端口时，可以执行 `Start-LAN.cmd --port 8780`，并使用新页面生成的二维码。使用 `Start-Web.cmd --check` 只检查环境，`Start-Web.cmd --check --verify` 逐文件校验 SHA-256。

数据库、视频及 PDF 默认在 `%LOCALAPPDATA%\B26\data`，启动窗口也会显示实际数据库地址。同一 Windows 用户使用新版外层 ZIP 继续更新时沿用该目录。由旧式便携包升级时，请先用系统备份数据库和附件，再恢复到新数据目录；部署人员也可指定 `--data-dir` 指向已有数据目录。识别过程输出在内置环境的 `app-ui/runs`。

## 模型在什么时候下载

完整离线包已经包含模型。模型缺失时启动会拒绝运行并列出缺失文件，不会改为联网临时下载。请重新完整解压或由维护者补齐同版本资源。

下载发生在联网制作电脑上，或者从已验证的历史 Release 复用资源。只复用以下模型及工具目录，不用旧 Release 的业务代码覆盖 main：

- `tools/ffmpeg/ffmpeg.exe`、`ffprobe.exe`。
- `engine/.cache/paddlex/official_models` 下的 `PP-OCRv5_mobile_det`、`PP-OCRv5_mobile_rec`、`en_PP-OCRv3_mobile_rec` 三个完整目录。
- `engine/balance-baseline/models/faster-whisper-small` 完整目录，包括权重、配置、词表及 tokenizer。

制作电脑首次缺少模型时，先在 Python 3.10 项目环境安装 `engine/balance-baseline/requirements-cpu.lock.txt`，设置 `PADDLE_PDX_CACHE_HOME` 为项目 `engine/.cache/paddlex`，通过 PaddleX 的 `official_models` 下载三套模型；语音模型使用已有 `engine/balance-baseline/scripts/download_asr.py`。这些是联网准备步骤，完成后再运行打包脚本。

在项目根目录联网执行：

```powershell
$env:PADDLE_PDX_CACHE_HOME = Join-Path (Get-Location) 'engine\.cache\paddlex'
.\.venv\Scripts\python.exe -X utf8 -c "from paddlex.inference.utils.official_models import official_models; [print(official_models[n]) for n in ('PP-OCRv5_mobile_det','PP-OCRv5_mobile_rec','en_PP-OCRv3_mobile_rec')]"
.\.venv\Scripts\python.exe -X utf8 engine\balance-baseline\scripts\download_asr.py
```

## 维护者：什么时候生成发布包

普通业务 PR 继续由原业务分支提到 main，无需切换到 `JH/release-packaging`。该分支只用于完善发布脚本与说明，验证后也通过 PR 合入 main。需要交付一个版本时，再选定已审核提交运行构建；不是空白机启动时构建，也不要求每个 PR 都生成 ZIP。

构建时使用含项目依赖、Tk 的 CPython 3.10 x64 环境。脚本复制 CPython 标准库、DLL、Tk 与所选环境的依赖，生成仅使用包内相对路径的 `python310._pth`；不复制 `.venv` 目录或开发机的 `pyvenv.cfg`。VC++ 本地运行库来自 `--crt-dir` 指定的匹配 x64 redistributable 目录；应保留相应第三方许可，参考 Microsoft 官方应用目录部署说明。

示例（路径按制作电脑修改）：

```powershell
.\.venv\Scripts\python.exe -X utf8 tools\build_offline_release.py `
  --output D:\Releases\Balance2026-offline-win-x64-VERSION `
  --assets-root D:\PreparedAssets\Balance2026 `
  --apk D:\PreparedAssets\Balance2026-Android-test.apk `
  --apk-source-ref PHONE_SOURCE_COMMIT
```

`--output` 必须是全新目录；脚本不覆盖旧目录，不拷贝开发机数据库、备份、录像、日志、缓存或虚拟环境。APK 来源提交的 `mobile_app` 目录树必须匹配待发布代码。开发中的本地验证构建会在清单中标明工作区有修改，不能冒充干净 main 的正式发布。

产物包含源码、便携 Python、依赖、三套 OCR 和 Whisper 模型、ffmpeg、Android 测试 APK、启动脚本、部署说明、`release-manifest.json` 以及 ZIP 的 `.sha256` 文件。清单记录源码提交/分支、依赖版本、APK 来源目录树、各文件大小及 SHA-256。

可以先添加 `--no-zip` 组装目录并执行隔离验证；验证后运行 `tools/build_offline_release.py --archive-only <目录>` 生成 ZIP。归档前检查清单，并拒绝包含已使用数据库或识别输出的目录。完整包由 Release 附件交付，二进制资源不提交 Git。

发布前应在换目录、去除开发机 Python/工具 PATH 的环境中检查运行时、文件选择器依赖、空库启动、鉴权、真实 CPU OCR/ASR、视频与 PDF 处理；最后仍需在真实干净目标电脑复验。当前版本既有的识别精度、无语音关联和手机界面缺陷不会因打包而自动修复。
