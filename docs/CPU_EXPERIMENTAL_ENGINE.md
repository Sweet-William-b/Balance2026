# 实验性方案 · CPU 屏幕跟踪

实验代码位于独立工作树 `Balance2026-experimental-engine`，分支 `lzx-experimental-engine`。环境、模型和输入录像按路径复用。参考输出仍在 `Balance2026-v21-integration`。

## 从 GitHub 试跑

在 Windows x64 上先准备 Python 3.10、Git LFS 和 FFmpeg/FFprobe。通过 Git LFS 取回本分支的三套 PaddleOCR 权重与 faster-whisper-small 权重，模型配置随 Git 源码提供。

```powershell
git clone --branch new-method --single-branch https://github.com/Sweet-William-b/Balance2026.git
Set-Location Balance2026
git lfs pull
py -3.10 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r engine/balance-baseline/requirements-cpu.lock.txt
.\.venv\Scripts\python.exe tools/run_new_method.py --video D:\videos\balance.mp4 --output outputs\new-method
```

如果 FFmpeg 和 FFprobe 尚未安装，可在 Windows 使用 `winget install --id Gyan.FFmpeg --exact`，然后重新打开终端再跑。也可以将已有的工具放在 `tools/ffmpeg/`。运行脚本显式启用两个实验开关，并通过原识别 CLI 生成 `result.json`。常规调用仍可使用原命令。工作台使用默认配置，需从工作台试跑时可在本地将下面两个开关设为 `true`，原 API 路由和入参照常使用。

权重来自 [PP-OCRv5_mobile_det](https://huggingface.co/PaddlePaddle/PP-OCRv5_mobile_det)、[PP-OCRv5_mobile_rec](https://huggingface.co/PaddlePaddle/PP-OCRv5_mobile_rec)、[en_PP-OCRv3_mobile_rec](https://huggingface.co/PaddlePaddle/en_PP-OCRv3_mobile_rec) 和 [faster-whisper-small](https://huggingface.co/Systran/faster-whisper-small)。该分支提供 CPU 依赖锁文件。首次安装依赖和拉取权重需要联网，尚未验证新电脑上的完整离线工作台部署。

`ocr.experimental_screen_tracking` 默认为 `false`。启用后，CPU 高分辨率路径用当前帧的局部模板匹配验证屏幕位置并补偿平移。保留原局部模型读取数字和单位，纯识别失败时继续调用文字检测。低分辨率输入沿用集成版路径。现阶段的跟踪只估计平移。

速度目标是三段旧有声视频端到端合计不超过 720 秒。逐条对比标准重量、次数、屏显示值和单位，同时记录检测次数与耗时。第一轮的结果目录为 `outputs/experimental-trial-20261123-222533/`。

第一轮仅启用跟屏。端到端耗时分别为 `13d9…` 433.0 秒、`295e…` 227.5 秒、`63bb…` 413.5 秒。后两段的全部称量字段与集成版参考一致。`13d9…` 其中一次 20 g 未匹配，一条 `2000.08 mg` 变为 `2000.0 mg`，该配置未通过结果回归。

独立裁剪试验复用三段视频的 60 个有效采样帧、118 个局部裁剪。逐帧分批两次分别耗时 3.70、3.48 秒，按相邻三帧合批耗时 2.62 秒，按六帧合批耗时 2.61 秒，识别文字逐项一致。此试验只计局部识别器耗时。

另设 `video.experimental_audio_windows` 试验开关。预读出现完整三组次数时，语音事件前 8 秒至后 12 秒保持密集采样，其他时间间歇读取。三组次数缺失时运行全片路径。实验输出保留所有原采样时刻，未读帧显式记录为 `experimental_sparse_interval`。

## 有声组合方案

| 录像 | 集成参考端到端 | 实验端到端 | 称量逐条对照 | OCR 调用 |
|---|---:|---:|---:|---:|
| `13d9…` | 544.57 秒 | 331.63 秒 | 9/9 | 1821 → 1142 |
| `295e…` | 240.26 秒 | 192.30 秒 | 9/9 | 916 → 732 |
| `63bb…` | 564.28 秒 | 379.78 秒 | 9/9 | 1762 → 1117 |

端到端平均为 301.23 秒，参考为 449.70 秒。完整运行结果位于 `outputs/experimental-audio-windows-20261123/`。有声窗口和跟踪组合在这组三段中保住 27 条标准重量、次数、屏显示值和单位。稳定片段的开始、结束或代表帧时间可能变化，来源核对以实际逐帧输出为准。

稳定性改动扩展了短句复听的触发条件。唯一视觉量级和语音标准重量明显冲突时，即使初次被匹配，也独立复听原短句。采纳时须维持该次唯一视觉来源并保存初次语音。另对有声窗口路径的未匹配零点漂移做纯后处理。只有同轨迹、同单位且漂移前后有明确零值才隐藏微小候选，已匹配读数受保护。原始时间线及稳定区间继续保存。回放只去掉了 `295e…` 的 `-0.0003 g` 卸载段，27 个匹配来源均保留。

针对 `63bb…` 的两次历史失败，重新解码原录音片段并使用当时的视觉证据核对。误作 200 g 的第二次 100 g 称量在单片段复读后恢复，局部回放耗时 2.99 秒。最后三次 2 g 的三个片段局部回放耗时 18.22 秒。只有第一次窄窗解码完全没提取出称量事件时，才在同一模型上换一条提示复读一次，其余片段沿用原解码。

三段无声片按完整视觉路径全片复跑，耗时 74.10、331.60、468.69 秒，稳定候选仍为 2、7、9。候选代表时间、区间、读数、单位和片尾未确认结果与参考一致，来源审计通过。

加固后全片复跑 `63bb…` 和 `295e…`，分别为 382.99、195.94 秒，逐条 9/9，视觉候选各 9 个，来源审计通过。两段比各自加固前的实验多 3.21、3.64 秒。

实测示值、小数位和单位取自稳定画面。遇到唯一视觉证据与语音标准重量仍冲突时，`screen_review` 保存读数、单位、原始 OCR 和代表帧时间，正式称量保留待核对状态。使用两份旧冲突记录回放了证据保存，也回放了已正确关联的记录，保持 9/9。结果见 `screen-source-replay.json`。
