# 天平校验视频识别 Baseline

当前说明更新于 **2026-10-08**。整包交接、环境配置、模型位置、完整输出契约与 HTTP 接入见 [根目录 README](../README.md)，开发约束见 [AGENTS.md](../AGENTS.md)。当前采用本目录的 baseline；method-1 已停止采用。`CURRENT_PROGRESS.md` 保留开发历史，旧版严格稳定规则不代表当前默认行为。

## 方法与处理流程

输入有天平画面和称量语音的 MP4，输出天平/人员编号、语音标准重量与次数、稳定示值和事件关联。使用本地预训练模型，不训练新模型、不调用在线大语言模型生成示值、不要求人工框选显示屏；目前没有合格判定、前端页面、数据库入库或实际二维码解码。

1. OpenCV 解码视频，按默认 3 FPS 采样；FFprobe 读取视频元信息，FFmpeg 提取单声道 16 kHz 音频。
2. PaddleOCR/PaddleX 使用 `PP-OCRv5_mobile_det` 检测、`PP-OCRv5_mobile_rec` 全图识别，通过数字、g/mg 单位和多帧位置自动发现显示屏，IoU 关联并跟踪 ROI；编号卡按格式和多帧投票识别。默认不让 ASR 替代视觉身份。
3. 局部图像放大两倍，用 `en_PP-OCRv3_mobile_rec` 识别当前数字和单位，必要时灰度重试。当前像素的边缘几何检查发现疑似漏位时扩框再识别，保存原框、原文和重识别证据；灰度结果不能减少原读数的数字或小数位。
4. `reading_parser.py` 仅做有限字符纠错，保留显示文本、符号、末尾零及小数位，用 Decimal 换算 g/mg，计算值统一为 g。未知单位保留 null；同一 ROI 最近单位文本最多复用 2 秒并标记 `recent_same_roi`，单位区域几何复用时仍重新识别当前像素。
5. 最近 3 秒内允许小幅末位波动，以 Median/MAD 识别离群并检查有效读数范围、有效比例与样本数量。代表读数按这个窗口中每个实际示值累计持续时间选择，最长者胜出，时间相同取最近出现者，每次有效采样更新；不输出计算均值或中位数。
6. faster-whisper/CTranslate2 用本地 Whisper small 转写中文，CPU 使用 int8，保留段和词时间。ASR 在独立子进程运行，隔离与 Paddle 的原生库冲突；规则解析标准重量、单位、第几次称量和事件时间，保留编号/重量边界。
7. 每个语音事件在默认前 15 秒、后 30 秒搜索稳定区间，受相邻事件中点限制；跳过卸载零值、用 50% 粗重量量级差异过滤，再按时间距离关联。歧义候选保持未匹配与 null，保留拒绝证据，不用标准砝码改写测量值。
8. 根据可靠视频元数据或开场语音时间解析绝对时间；只有日期、缺钟表时间或有冲突时保留状态与空值，不用文件修改时间补造测量时刻。

## 当前稳定与代表读数规则

默认配置在 [config/default.yaml](config/default.yaml)：

| 参数 | 默认值 | 含义 |
|---|---|---|
| `require_identical_display` | false | 允许末位细微变化；设 true 才启用完全相同示值模式 |
| `window_seconds` / `stable_seconds` | 3 / 3 | 观察与确认时长；实际窗口取两者最大值 |
| `max_digit_fluctuation` / `threshold_g` | 2 / 0 | 默认容差为两个末位显示单位 |
| `max_outlier_ratio` / `min_valid_ratio` | 0.3 / 0.7 | 离群比例上限 / 有效采样数量比例要求 |
| `max_gap_seconds` | 0.8 | 超过此采样间隔会重新计时 |

例如四位小数的 g 示值允许 `0.0002 g` 范围内的有效读数波动，`100.0003 ↔ 100.0004` 可以合并判稳。单位、ROI 改变或缺测重新计时；超出容差或持续漂移终止原稳定区间。漂移锚点保持固定，代表读数更新不能掩盖整体漂移；首次确认不额外叠加 3 秒等待。

代表读数只统计**最近窗口**，不统计整次称量累计时间：若 `10.003 ↔ 10.004` 波动后 `10.004` 连续保持 3 秒，最终取 `10.004`；若窗口内 `10.003` 占 2 秒、`10.004` 占 1 秒，取 `10.003`。时间由相邻 OCR 采样时间戳估算并裁剪到窗口边界，与异常样本相邻的间隔不投票；不是按采样个数投票，也不是逐视频原始帧测得的精确时长。不新增 OCR/ASR 调用或等待，只增加少量窗口统计，尚未单独测量其性能影响。

最终离线结果保存稳定区间最后有效窗口的代表读数，保留同一真实 OCR 样本的文本、单位、精度、来源时间与原文；示值样本时刻可以晚于语音时刻和匹配时刻。

## Windows 环境与启动

整包包含根目录 `.venv/` 和 `.cache/`，但仍需 64 位 Python 3.10、外部 FFmpeg/FFprobe。随包 `.venv/pyvenv.cfg` 指向原机 Python 路径，不能保证跨机器直接运行；无法复用时按根 README 创建 `.venv-local` 并安装 `requirements-cpu.lock.txt`，模型不必重新下载。同一环境只安装 CPU 或 GPU Paddle 中的一种。

从解压后的项目根目录开始（自行替换路径）：

```powershell
Set-Location 'D:\接收方的路径\2026-project-balance'
$BalancePython = (Resolve-Path '.\.venv\Scripts\python.exe').Path
Set-Location '.\balance-baseline'

# 单视频完整 CPU 识别
& $BalancePython -X utf8 -u main.py --video video/13d9ccc8268f3f6c7d1dfd33e9716159.mp4 --output outputs/handoff_single --device cpu

# video/ 内两个 MP4 顺序完整运行，各跑一次
& $BalancePython -X utf8 -u scripts/run_cases.py --videos video --device cpu --output outputs/handoff_batch
```

重建环境后，改用 `$BalancePython = (Resolve-Path '..\.venv-local\Scripts\python.exe').Path`（此时在应用目录）。无需激活脚本；新终端重新设置变量，重跑使用新输出目录。单视频可用 `--config config/my_config.yaml`，配置不会自动合并默认字段；接收方需要短时视觉诊断时可加 `--max-seconds 15 --skip-asr`，该结果不能评估完整事件匹配。

批处理仅读取指定目录第一层 MP4，按文件名排序；显式指定 `--videos video`，旧默认 `../test_case` 不在当前包中。批处理参数只有 `--videos`、`--output`、`--device`。每个视频进程失败时停止批次并报告退出码、日志路径；已完成结果保留。

OCR 和 ASR 会打印阶段进度、耗时，批处理 15 秒无新输出会显示仍在运行。阶段百分比不等于总体百分比；以进程正常结束和完整 `result.json` 为完成依据。

## 模型和输出位置

必须保持以下关系，完整打包隐藏 `.cache/`：

```text
项目根目录/
├── .venv/                         # 随包 Windows 环境
├── .cache/paddlex/official_models/
│   ├── PP-OCRv5_mobile_det/
│   ├── PP-OCRv5_mobile_rec/
│   └── en_PP-OCRv3_mobile_rec/
└── balance-baseline/
    ├── models/faster-whisper-small/  # 保留 model.bin 等全部文件
    ├── config/default.yaml
    ├── video/                       # 当前两段 MP4
    └── outputs/
```

默认缓存按代码文件位置设置到父目录 `.cache`；外部同名环境变量优先，遇到重复下载检查 `PADDLE_PDX_CACHE_HOME` 等是否指向别处。ASR 配置的相对模型路径按应用目录解析，缺失时由接收方运行 `scripts/download_asr.py`。

单视频输出包含 `result.json`、`config.json`、`metrics.json`、`events.json`、`stable_segments.json`、`timeline.csv`、`time_origin.json`、ASR/身份候选以及 `debug/raw_ocr.jsonl` 和抽样图像。批处理结构如下：

```text
outputs/handoff_batch/
├── cpu/<视频名>/result.json          # 及各视频全部其他产物
├── cpu_<视频名>.log
└── summary_cpu.json                  # 包含未匹配事件及诊断
```

| 字段 | 使用方式 |
|---|---|
| `display_value` / `display_unit` | 按原文本展示，保留尾零和显示单位；不要从浮点数还原 |
| `measured_value` / `measured_unit` | g 单位计算值，来自同一示值样本，不来自语音标准重量 |
| `standard_value_g` / `measurement_index` | 语音标准重量与称量次数 |
| `event_timestamp` / `timestamp` / `display_reading_timestamp` | 语音时刻 / 匹配关联时刻 / 实际 OCR 示值样本时刻 |
| `value_source` | 当前小幅波动模式为 `observed_display_longest_duration_in_window` |
| `display_selection_window_start/end` | 最终代表读数选择窗口的起止秒数，实际键分别以 start 和 end 结尾 |
| `display_duration_seconds` / `display_valid_duration_seconds` | 胜出示值累计时长 / 全部有效投票时长 |
| `status` / `reason` / `reason_message` | 匹配状态和未匹配原因，成功原因 null |
| `unmatched_diagnostics` | 未匹配窗口内的缺单位、疑似漏位、读数区间和重置证据 |
| `measurement_datetime` / `time_status` | 绝对时间与来源解析状态，缺失保持 null |

JSON 使用 UTF-8，CSV 使用 UTF-8 BOM；显示文本应按字符串读取。`timeline.csv` 的逐采样稳定示值反映当时窗口，`stable_segments.json` 保存区间最终示值。`src/json_utils.py` 统一处理 NumPy 标量/数组，避免 `intc` 序列化失败。字段齐全或匹配成功不能作为合格或准确率判定。

## Linux/WSL 服务接入

原生 Windows 使用上述 CLI。`service.py` 和 `src/tasks.py` 依赖 `fcntl` 文件锁和 POSIX 进程组；Linux/WSL 另建 Python 3.10 环境，不能直接使用 Windows `.venv`。在应用目录、已激活 Linux CPU 环境中运行：

```bash
python service.py --host 127.0.0.1 --port 8765 \
  --jobs-dir outputs/handoff_tasks \
  --worker-python "$(command -v python)" --input-root "$(pwd)/video"
```

内部 HTTP API 支持提交视频、查询任务、读取结果和下载允许产物；识别由独立子进程执行。主系统负责权限、业务规则和入库；任务 `succeeded` 与识别 `complete/partial` 是不同状态。接口、请求示例、时间/大小限制和文件生命周期详见根 README 第 7 节。

## CPU 性能排查

默认按跟踪可靠性调度全图复查，可靠时最长 10 秒；局部检测框刷新间隔 2 秒，数字按 3 FPS 识别当前像素，单位几何框另保留 10 秒。异常时恢复完整检测及灰度回退；几何复用不得缓存旧数字。

如需接收方做性能对照，在配置中将 `video.tracked_global_interval_seconds` 和 `ocr.roi_detection_interval_seconds` 设为 0，恢复频繁完整检测；保留采样、稳定和证据规则。阶段耗时与调用数见 `metrics.json`，历史性能分析见 `CURRENT_PROGRESS.md` 和 `outputs/performance_cpu/`，不能把旧耗时当作目标设备性能保证。

## 当前证据与开发交接

已只读核对 [test10-8-baseline-v4 汇总](outputs/test10-8-baseline-v4/summary_cpu.json) 与两个结果/配置：完整 CPU 运行，13d9 匹配 9/9，63bb 匹配 9/9，无未匹配事件，模式和示值来源对应当前小幅波动及窗口持续时间选择规则。已有 `wall_seconds` 约 282.7 / 280.6 秒，仅描述那次运行；两份仍有录制钟表缺失和开场语音时间低置信度警告，不能补造绝对测量时间。

这些匹配数不是逐事件读数、符号、语音或泛化准确率；接收方电脑环境没有验证。本次交接仅修改文档，没有运行测试、编译检查、安装、短视频或完整识别。接收方自行完整运行确认环境及效果；当前用户要求不由助手自动测试，后续自动执行须有明确授权。

修复背景见 [未匹配事件报告](BASELINE_UNMATCHED_REPORT_2026-10-08.md)，历史过程见 [CURRENT_PROGRESS.md](CURRENT_PROGRESS.md)。回归源码位于 `tests/`，接收方可按根 README 第 9 节运行；短跑、mock 和 pip 检查不建立识别准确率。后续修改应保留原始证据、空值语义及当前稳定契约，可调阈值进入 YAML，同步更新输出字段和交接说明。
