# 完整离线包：安装、启动与发布

## 使用者：解压后启动

适用目标：Windows 10/11 x64，电脑 CPU 识别。使用可写的本地磁盘目录，例如 `D:\Balance2026`；请先完整解压，不在压缩包预览窗口内运行。

1. 解压整个发布 ZIP。`python`、`engine`、`tools`、`app-ui` 等目录必须保留相对位置。
2. 双击根目录 `启动.cmd`（等同于 `Start-Web.cmd`）。程序检查内置运行时、依赖、Tk 视频选择器、模型和 ffmpeg，再启动网页、打开 `http://127.0.0.1:8770/`。
3. 全新数据库首次启动时自动创建四个内置账户、默认「单日天平校验记录表」、三台初始天平 F001/F002/F003 和整盒砝码 FM-5。初始台账供上手和核对，正式使用前请核实设备、砝码与检定信息，并修改公开初始口令。重新启动和恢复已有库时沿用现场数据。包内没有预制数据库、录像或演示校验记录。
4. 保持命令行窗口运行；停止时回到该窗口按 Ctrl+C，等待程序退出。

当前 Paddle 原生推理不支持中文模型路径。如果解压路径含中文，启动器会自动把已随包提供的引擎和模型复制到可写英文缓存目录，并按清单逐文件校验；优先使用用户的 LocalAppData，其次 ProgramData 中的独立用户缓存，再其次部署盘根目录。首次约需额外 500 MB 空间，后续同版本直接校验复用。这不是下载，数据库和录像仍保存在部署目录。若自动选择的目录不可写，可使用 `--engine-cache D:\Balance2026-cache` 或直接解压到英文路径。

目标电脑不需要安装 Git、Python、pip、Flutter 或 Android Studio；启动过程不安装依赖、不下载模型，也不修改系统 PATH。

手机联调时，电脑双击 `Start-LAN.cmd`，手机与电脑连接同一局域网。安卓手机安装 `android/Balance2026-Android-test.apk`，在网页打开“手机连接”，用 App 的“扫一扫”读取对应网卡的二维码。验证通过后 App 会自动保存地址并返回登录页，下次继续使用该地址。也可手动填 `http://电脑局域网IP:8770`。该 APK 沿用当前内部测试签名；正式分发需团队签名。iOS 尚未实现。若 Windows 询问网络访问权限，按所在受控局域网的实际需要由使用者配置。

手机 1.4.0 的核对功能需与本包电脑服务配套。电脑识别完成后，校验人员可从任务结果或“我的记录”打开校验核对，回看原视频、修正并送审。复核人员在网页确认。

端口被占用会明确报错，可以执行 `Start-Web.cmd --port 8780`；对应手机地址也使用该端口。正常启动检查全部清单文件大小，并校验关键模型的 SHA-256。使用 `Start-Web.cmd --check` 只检查环境，`Start-Web.cmd --check --verify` 逐文件校验 SHA-256。

数据库、视频及 PDF 默认在 `app-ui/data`，识别过程输出在 `app-ui/runs`。升级前通过系统备份数据库并选择包含附件，恢复遵循 `tools/restore_backup.py` 的受控步骤；新包先解压到新目录，不把旧文件夹直接覆盖成新版本。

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
