本地 CPU 环境安装记录（2026-10-15）

**已完成安装并通过一次 60 秒视频端到端验证。** 本地服务已使用项目 `.venv` 重新启动，地址为 http://127.0.0.1:8770/。当前基础功能与识别能够运行；正式记录保存、合格判定和复核等业务功能仍以项目实际实现为准。

**以后启动。** 双击项目根目录的 `启动.cmd`，或在项目目录运行 `app-ui\start-server.cmd`。已有服务时启动脚本会打开现有服务，无需重复启动。初始账号为 `operator`，初始密码为 `Balance2026`；已修改密码时使用修改后的密码。

**Python 环境。** 基于本机 `D:\Program Files\Python310\python.exe`（64 位 Python 3.10.2）创建项目 `.venv`，pip 升级至 26.2.1。`requirements-cpu.lock.txt` 的 72 项版本全部匹配；同时安装 Windows 需要的 colorama、pyreadline3。包括 pip 和 setuptools，环境中共 76 个包。没有安装 GPU Paddle 或 CUDA。

| 主要依赖 | 安装版本 | 用途 |
|---|---|---|
| paddlepaddle | 3.2.2，CPU | OCR 推理运行时 |
| paddleocr / paddlex | 3.3.2 / 3.3.10 | 文字检测、识别与流水线 |
| faster-whisper / ctranslate2 | 1.2.1 / 4.8.2 | 本地语音识别 |
| opencv-contrib-python | 4.10.0.84 | 视频解码与图像处理 |
| numpy / pandas | 2.2.6 / 2.3.3 | 数值与表格处理 |
| PyYAML / tzdata | 6.0.2 / 2026.5 | 配置与时区 |

**视频工具。** FFmpeg 9.0.2 essentials 的 `ffmpeg.exe` 和 `ffprobe.exe` 放在 `tools\ffmpeg`。来源为 [Gyan Windows 构建](https://www.gyan.dev/ffmpeg/builds/)，下载 ZIP 的 SHA-256 与发布值一致：`60f467265b1e312373dbcd92200c2618a74850f98d3d078e94296bb3fa2047ba`。许可证与构建 README 一并保留。

**模型。** 三个 OCR 模型 PP-OCRv5_mobile_det、PP-OCRv5_mobile_rec、en_PP-OCRv3_mobile_rec 位于 `engine\.cache\paddlex\official_models`，来源为 PaddleX 3.3.10 下载器所列的 Paddle 官方 BOS 地址。faster-whisper-small 位于 `engine\balance-baseline\models\faster-whisper-small`，来源为项目原下载脚本指定的 ModelScope 仓库 `pengzhendong/faster-whisper-small`，各模型文件与仓库发布的 SHA-256 一致。

**中文路径兼容。** 本机 Paddle 的 Windows 原生模型接口无法直接打开项目中文路径中的模型文件。`app-ui\start-server.ps1` 已增加模型缓存的英文目录联接，并设置该启动进程的 `PADDLE_PDX_CACHE_HOME`。本机入口为 `C:\Users\ju_20\.cache\balance2026-paddlex-822b0a64694b`，指向项目中原有的 PaddleX 缓存；模型没有搬迁。路径哈希用于区分不同项目目录。建议通过上述启动脚本运行，直接执行 `python app-ui/server.py` 不会自动设置此入口。

**验证。** pip check 没有依赖冲突；Paddle CPU 运算检查通过；Whisper 本地模型加载通过；三套 OCR 模型实际加载并运行成功；FFprobe 能读取仓库视频。截取处理 `13d9...mp4` 的前 60 秒，完整执行 OCR、ASR、事件匹配与结果写入：180 个采样帧，2 个稳定区间，1 个语音事件、1 个匹配，编号 F002/JY001。引擎 total_seconds 约 49.7 秒，封装调用耗时约 54.1 秒。这是安装可用性检查，不是整段视频准确率或受控性能基准。原视频缺完整钟表时间，结果保留日期状态与时间来源警告。

**验证文件。** 完整环境快照与下载记录位于 `.cache\local-setup`：`environment.json`、`installed_versions.json`、`requirements-installed.txt`、`ocr_download.json`、`asr_download.json`、`smoke_summary.json`。成功运行输出位于 `.cache\local-setup\smoke-60s-20261015-022543`。首次中文路径加载失败的输出也保留，方便追溯。

**跨机器使用。** 当前 `.venv` 依赖本机基础 Python，不能只复制 `.venv` 就视为可移植运行时。换机器需要重建环境；模型与工具可按各自许可证及交付约定准备。本次没有修改识别算法或数据库结构。
