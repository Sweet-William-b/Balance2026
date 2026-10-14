# recognition-api —— 识别引擎的本地封装

把天平校验识别引擎（`main.py` + `src/`）封装成一个可复用的 Python 模块，
供后续客户端界面调用。**不需要安装任何第三方包**，只用 Python 标准库。

---

## 为什么这么封装

| 决策 | 理由 |
|---|---|
| **用子进程调用，不在当前进程 import** | ASR 的 CTranslate2 与 Paddle 的原生库在同一进程会冲突（项目自己的 `src/asr.py` 也是为此才起子进程）；`main.py` 本身按脚本写（argv + 模块级副作用）；子进程还能天然隔离崩溃 |
| **不安装任何依赖** | 只用 `subprocess` / `threading` / `dataclasses` / `pathlib` 等标准库 |
| **解释器自动探测并实际试跑** | 随包的 `.venv` 常常因为 `pyvenv.cfg` 的 `home` 指向别人电脑的基础 Python 而不可用，直接调用会报 `No Python at 'C:\Users\xxx\...'` |
| **所有缓存重定向到本目录** | 保证运行时不往 C 盘写文件（见下节） |
| **只读结果、不定义业务** | `result.json` 的字段原样保留在 `result.raw`，属性只是语法糖 |

---

## 目录结构

```text
recognition-api/                     ← 本封装（放在 E 盘）
├── README.md                        ← 本文件
├── example.py                       ← 用法示例 + 命令行入口
├── .cache/                          ← 运行时自动创建：临时文件与"主目录"
│   ├── home/
│   ├── tmp/
│   └── pycache/
├── outputs/                         ← 默认结果目录（可用 --output 改）
└── recognition_api/
    ├── __init__.py                  ← 对外导出
    ├── models.py                     ← ProgressEvent / Measurement / RecognitionResult / EnvironmentReport
    └── recognizer.py                 ← Recognizer 主类 + 探测/估算工具
```

**注意**：本封装与识别引擎是**分离**的，引擎目录通过参数指定，互不侵入。
封装自己不 import 引擎的任何代码。

---

## 不往 C 盘写文件——具体做法

运行时会产生写入的有四处，全部被重定向：

| 谁想写 | 默认位置（C 盘） | 本封装的处理 |
|---|---|---|
| **Paddle 的 `DATA_HOME`** | `C:\Users\<你>\.cache\paddle` | 设 `USERPROFILE` / `HOME` → `.cache/home`。⚠️ Windows 上 Python 的 `ntpath.expanduser('~')` **只认 `USERPROFILE`，不看 `HOME`**，两个都设才保险 |
| **Python 的临时目录** | `C:\Users\<你>\AppData\Local\Temp` | 设 `TMPDIR` / `TEMP` / `TMP` → `.cache/tmp`（`tempfile` 依次看这三个） |
| **Python 的字节码缓存** | 源码目录旁的 `__pycache__` | 设 `PYTHONPYCACHEPREFIX` → `.cache/pycache` |
| **PaddleX / HuggingFace / ModelScope 模型缓存** | 视环境变量而定 | 引擎的 `main.py` 已用 `os.environ.setdefault` 指向**引擎自己的** `.cache`；本封装默认**不覆盖**它（指到别处会导致重新下载模型）。如需强制，用 `model_cache_root=` 参数 |

`check_environment()` 会在最后报告实际使用的临时目录；如果引擎本身位于 C 盘，也会给出提示。

**关于 `.cache/pycache`**：`PYTHONPYCACHEPREFIX` 会让 Python 把**所有**模块的字节码
（含 `site-packages` 里几千个包）镜像到这个目录。实测首次运行后约 **2736 个文件 /
31.5 MB**。这是为了确保字节码不落到源码目录、也不落到 C 盘付出的代价。

- 它只是缓存，**随时可以整个删掉**（`.cache/` 目录），下次运行会按需重建；
- 如果你不接受这个体积，可以把 `recognizer.py` 里 `_build_env()` 中的
  `PYTHONPYCACHEPREFIX` 一行去掉——代价是字节码会写到各源码目录旁（本项目的
  venv 和引擎都在 E 盘，所以仍然不会写 C 盘；但如果引擎被放到 C 盘就会）。

---

## 快速开始（零安装）

在项目里已经有一个可用的解释器（`E:\2026-project-balance\.venv`），直接用它运行：

```powershell
cd E:\2026-project-balance\recognition-api

# ① 环境自检（几秒钟，不跑识别）
& E:\2026-project-balance\.venv\Scripts\python.exe example.py --check

# ② 15 秒视觉诊断（约 20 秒，最快的一次端到端验证）
& E:\2026-project-balance\.venv\Scripts\python.exe example.py `
    --video "E:\balancejiasu\balance-baseline\video\13d9ccc8268f3f6c7d1dfd33e9716159.mp4" `
    --max-seconds 15 --skip-asr

# ③ 完整识别（含语音）
& E:\2026-project-balance\.venv\Scripts\python.exe example.py `
    --video "E:\balancejiasu\balance-baseline\video\13d9ccc8268f3f6c7d1dfd33e9716159.mp4"
```

---

## API 参考

### 构造

```python
from recognition_api import Recognizer

rec = Recognizer(
    engine_root=r"E:\balancejiasu",   # 引擎项目根（含 balance-baseline/main.py）
    device="cpu",                      # 或 "cuda"
    # python_exe=None,                 # 不指定就自动探测
    # ffmpeg_dir=None,                 # 不指定就自动探测
    # scratch_root=None,               # 默认本封装目录下的 .cache
    # model_cache_root=None,           # 默认沿用引擎自己的 .cache
    # timeout=None,                    # 默认超时秒数
)
```

`engine_root` 传 `None` 会用 `find_engine()` 在几个常见路径里探测。

### 环境自检

```python
report = rec.check_environment()
print(report)              # 人看的文本
report.ok                  # bool
report.problems            # ["缺少 OCR 模型：...", ...]
report.python_exe          # 实际选中的解释器
report.ffmpeg, report.ffprobe
report.asr_model           # bool
report.ocr_models          # {"PP-OCRv5_mobile_det": True, ...}
```

客户端首启动的"环境检查"页直接用这个。

### 识别

```python
result = rec.recognize(
    video=r"...\13d9....mp4",
    output=r"...\outputs\run_001",
    on_progress=lambda e: ...,       # 可选
    max_seconds=None,                # 只处理前 N 秒
    skip_asr=False,                  # 跳过语音（仅画面诊断）
    config=None,                     # 自定义 YAML
    timeout=1800,                    # 超时会杀掉整个进程树
)
```

超时抛 `RecognitionTimeout`，其它失败抛 `RecognitionError`（消息里带最后几行引擎输出）。

### 进度

```python
def on_progress(event):
    event.stage              # 1..5，None 表示非进度行
    event.label              # "OCR" / "ASR" / ""
    event.percent            # 该阶段内部的百分比
    event.video_percent      # ★ 按视频位置算的整体百分比，进度条用这个
    event.elapsed            # 已用秒数
    event.raw                # 原始输出行
```

> ⚠️ `event.percent` 只是**当前阶段**内部的百分比（画面阶段或语音阶段各自的进度），
> 画总体进度条请用 `event.video_percent`。

### 结果

```python
result.balance_id, result.operator_id
result.warnings                  # ["recording_clock_missing", ...]
result.metrics                   # metrics.json 的内容
result.time_origin               # time_origin.json 的内容
result.summary                   # 给界面顶部用的概要 dict
result.table()                   # 给表格控件用的行列表
result.groups()                  # 按标准重量分组 {100.0: [...], 20.0: [...]}
result.raw                       # 完整 result.json

for m in result.measurements:
    m.index, m.standard_value_g
    m.display_value, m.display_unit      # 展示用（保留末尾零）
    m.measured_value                     # 计算用（统一 g）
    m.status, m.match_relation, m.reason
    m.deviation_mg()                     # 实测 − 标准，单位 mg
```

> ⚠️ **`deviation_mg()` 只是描述性统计，不是合格判定。** 本系统没有误差限规格，
> 也没有合格/不合格逻辑。要显示"合格"必须先由业务方给出误差限。

### 耗时估算（给界面显示 ETA）

```python
from recognition_api import per_call_seconds, estimate_seconds

per_call = per_call_seconds(result)      # 这台机器单次 OCR 平均耗时（秒）
eta = estimate_seconds(video_seconds=393.6, per_call=per_call)
```

原理：OCR 调用次数只由配置决定，与机器无关——

```
调用次数 ≈ 视频秒数 × 4.5          # sample_fps 3 + global_fps 1 + 灰度回退约 0.5
处理耗时 ≈ 调用次数 × 单次 OCR 耗时
```

实测验证：13d9 = 1777 / 393.6 = **4.52**；295e = 1247 / 272.4 = **4.58**。
所以只要在目标机器上测出"单次 OCR 耗时"这一个数，就能预测任意视频的耗时。

> ⚠️ **校准时不要用 15 秒的短跑。** 同一台机器的实测对比：
>
> | 样本 | 调用次数 | 画面耗时 | 算出 `per_call` |
> |---|---:|---:|---:|
> | 15 秒片段 | 33 | 10.9 s | **332 ms** ← 高估 39% |
> | 完整视频 | 1777 | 424.0 s | **238.6 ms** ← 准 |
>
> 原因是 `visual_seconds` 里含约 **3 秒**的一次性预热开销（首次推理、oneDNN 算子
> 编译等），样本太少摊不薄。**请用 ≥60 秒的片段校准**——60 秒约 271 次调用，
> 高估只剩约 5%，足够界面显示 ETA 用。

---

## 已知限制

1. **只支持 Windows 本地 CLI 路径**。引擎的 `service.py` / `src/tasks.py` 依赖
   `fcntl` 和 `os.killpg`，原生 Windows 跑不了，所以本封装直接调 `main.py`。
2. **耗时不可控**。同一段视频在不同机器上实测 216 s / 424 s / 1311 s（6.1 倍）。
   界面必须显示进度与 ETA，否则用户会以为卡死。
3. **一次只能跑一个**。`recognize()` 是同步阻塞的。需要并发就自己起线程/进程，
   注意模型内存占用。
4. **不做合格判定**。只输出数据与证据。
5. **引擎版本可换，结果口径不可混**。引擎目录（严格稳定 vs 宽松稳定）不同，
   `display_value` 与匹配结果会不同，不可直接跨版本比较。

---

## 后续接客户端

这个封装就是客户端的"后端"。两种接法：

| 接法 | 做法 |
|---|---|
| **进程内**（简单） | 客户端直接 `import recognition_api`，在后台线程里调 `recognize()`，通过 `on_progress` 更新界面 |
| **本地 HTTP**（推荐，界面与逻辑解耦） | 写一个 ~80 行的 `http.server`，把 `recognize()` 包成 `/api/run` + `/api/status`，浏览器/WebView 做界面。这样界面部分以后可以原样换成 Tauri/Electron |

无论哪种，`on_progress` 回调、`result.table()`、`result.groups()` 都可以直接复用，
不用改。
