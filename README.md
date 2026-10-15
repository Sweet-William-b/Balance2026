<div align="center">

# 电子天平日常校验 · 视频分析系统

**从校验录像提取九次天平示值，人工核对后逐次判定，经电子确认、复核锁定形成可追溯记录。**

![Python](https://img.shields.io/badge/Python-3.10.8-3776AB)
![PaddleOCR](https://img.shields.io/badge/PaddleOCR-3.3.2-0066CC)
![faster-whisper](https://img.shields.io/badge/faster--whisper-1.2.1-FF6F00)
![SQLite](https://img.shields.io/badge/SQLite-3.37-003B57)
![Platform](https://img.shields.io/badge/Platform-Windows%2010%2F11-0078D4)
![Offline](https://img.shields.io/badge/%E8%BF%90%E8%A1%8C%E6%96%B9%E5%BC%8F-%E5%86%85%E7%BD%91%E7%A6%BB%E7%BA%BF-success)

</div>

---

## 目录

- [一、项目简介](#一项目简介)
- [二、初始账户](#二初始账户)
- [三、界面预览](#三界面预览)
- [四、功能状态](#四功能状态)
- [五、技术栈](#五技术栈)
- [六、系统架构](#六系统架构)
- [七、识别原理](#七识别原理)
- [八、仓库结构](#八仓库结构)
- [九、快速开始](#九快速开始)
- [十、使用说明](#十使用说明)
- [十一、开发指南](#十一开发指南)
- [十二、关键设计决策](#十二关键设计决策)
- [十三、常见问题](#十三常见问题)
- [十四、已知限制](#十四已知限制)
- [十五、路线图](#十五路线图)
- [十六、许可证](#十六许可证)

---

## 一、项目简介

### 要解决的问题

计量实验室里的电子天平需要做**日常校验**：按规程放上标准砝码，读取天平示值，记录数据，判定是否落在允差范围内。

现行做法是**人工看屏、手工记录**，问题在于：

| 问题 | 后果 |
|---|---|
| 手工抄录示值 | 容易抄错、抄漏；抄错了事后查不出来 |
| 录像只是"留个证据" | 要核对某个数，得拖着进度条来回找 |
| 记录表靠人誊写 | 费时，而且和录像对不上 |
| 判定靠人算 | 允差是 0.05% 这种量级，手算容易出错 |

### 这个系统做什么

**把校验过程录下来，让程序自己读。**

一次典型的校验录像长这样：操作员依次放上 200 g × 3 次、50 g × 3 次、10 g × 3 次，共九次称量，每次天平示值稳定几秒。系统输入这段录像，输出：

- **九次示值** —— 每次的原始显示值、单位、换算后的克数
- **测量时间** —— 逐次时间，以及它在视频时间轴上的位置
- **砝码分组** —— 哪三次属于哪个标准砝码
- **判定结果** —— 逐次是否落在允差内

### 技术上的看点

| | |
|---|---|
| **双路 OCR 策略** | 全图 OCR 定位天平屏幕，再对裁剪放大后的 ROI 单独识别一次拿准确数字。既解决"在画面哪里"，也解决"数字读不准" |
| **视觉优先、语音辅助** | 语音**不产生数值**，只用来判断哪个已经算好的稳定区间对应第几次称量。没有语音的视频一样能跑 |
| **像素几何从不决定数值** | 像素只用来决定"看哪里"、"要不要扩大裁剪重识别"。所有数值都来自 OCR —— 这是可追溯性的前提 |
| **无前端构建步骤** | 原生 JS，HTTP 与数据库使用 Python 标准库；正式 PDF 使用本地 ReportLab 和中文字体，可随离线依赖包部署 |

---

## 二、初始账户

> **系统首次启动时会自动创建下面这个账户，不需要手动初始化。**

| 登录名 | 初始口令 | 角色 |
|:---:|:---:|:---:|
| `operator` | `Balance2026` | 校验人员 |

- 登录地址：**http://127.0.0.1:8770/**（启动后浏览器会自动打开）
- 定义位置：[`app-ui/services/security.py`](app-ui/services/security.py) 的 `SEED_ACCOUNTS` 与 `DEFAULT_PASSWORD`

> ### ⚠️ 初始口令是公开的
>
> 它写在本文档里，任何拿到代码或安装包的人都知道。
> **交付或部署后请立刻改掉。**
>
> 系统**不会强制**你改，但只要还在用初始口令，界面顶部就会一直显示橙色提醒
> —— 这是有意设计的：既然不强制，风险就必须一直看得见。

### 为什么只有一个账户

系统按需求书设计了 **系统管理员 / 校验人员 / 复核确认人员** 三类角色，
目前仍只自动创建校验人员账户。人员管理和天平配置页面已恢复：
在服务器本机登录后，点击顶栏「创建首位管理员」，自行设置管理员账户；
再由管理员登录「人员与权限」创建复核确认人员。复核确认人员维护天平和整盒砝码套装。
新版本不会自动添加公开口令的管理员或复核账户。

已有管理员时，顶栏不再显示「创建首位管理员」。请使用已有管理员账户进入「人员与权限」新增人员；无需改种子账户或重建数据库。

### 播种规则

`seed_initial_accounts()` **只在库里一个账户都没有时才动手**：

| 场景 | 行为 |
|---|---|
| 库是空的 | 建内置账户 |
| 已有任何账户 | 什么都不做（幂等，每次启动都会调用） |
| 管理员停用/改名了内置账户 | 重启**不会**还原 |
| 账户被全部删除 | 重启会**自动恢复**出可登录的账户 |

---

## 三、界面预览

> 截图未随仓库分发。界面结构说明如下。

**左侧是固定三组的目录**（校验工作台 / 复核中心 / 系统配置）。
**无权限的条目保留原位并置灰标注「不可用」，不隐藏** —— 这是需求书 FR-AUTH-02 的硬要求。

**右侧按四步向导组织**：

```
① 导入视频  →  ② 核对测量  →  ③ 提交复核  →  ④ 确认归档
```

「新建校验」页是两列卡片：

| 左列：视频文件 | 右列：校验信息 |
|---|---|
| 拖放区、文件名 / 大小 / 时长 / 分辨率 | 天平编号与状态 |
| 进度条、已用与预计剩余时间 | 校验人员、科室 |
| 稳定区间计数 | 砝码套、校验日期、视频拍摄开始时间 |

下方是两块实时面板：

- **识别文字流** —— 程序逐采样帧读到的屏幕数字
- **运行日志** —— 引擎的原始输出，用来确认程序没卡死

最下方是**识别结果**表格：标准值、显示示值、单位、实测值、偏差、状态，
以及按砝码分组的汇总。

---

## 四、功能状态

当前已实现校验、复核锁定、受控更正、组合查询、正式 PDF 导出和管理员审计查询。历史趋势和备份恢复界面仍待实现。安装、使用和开发说明统一维护在本文件；历史分析与修复过程可通过 Git 提交记录追溯。

### 已完成

| 模块 | 说明 |
|---|---|
| **视频识别** | 三段随包视频均在无语音视觉计划路径得到 9/9 次候选，逐项对应原始 OCR 帧；仍须人工核对，不代表通用准确率验收 |
| **实时输出** | 处理进度、运行日志、OCR 文字流（逐采样帧） |
| **Web 界面** | 登录、工作台概览、我的记录、九次核对、人员管理、天平与砝码配置；三组目录权限置灰 |
| **数据库** | v3，21 张表、20 个保护触发器；版本化迁移，升级前自动备份 |
| **证据草稿** | 固定九个槽位，视频副本与 SHA-256，原始 OCR、人工修正原因、逐次时间及不可变配置快照；重启可恢复 |
| **受控台账** | 单/双量程、分度值、标准砝码、整盒唯一号、生效时间、版本与停用状态 |
| **认证与权限** | 会话管理、三类角色权限矩阵、停用拦截、越权拒绝并留痕 |
| **判定与放行** | 原始十进制文本精确计算 g/mg；±0.05% 含边界；测量结论与清洁、水平、内部校正等放行条件分别保存 |
| **复核闭环** | 校验电子提交、退回及重提、复核确认锁定；待复核修改需说明并重新提交；更正申请经批准建立关联新草稿 |
| **组合查询** | 记录按全部/单台/多台天平、校验日期、人员、测量结论、状态组合筛选和分页；校验人员只查询自己的记录，复核人员查询已提交及待核实记录 |
| **正式 PDF** | 复核人员在已确认记录详情导出；原始字符串、实际单位、九次时间、限值、结论及双方电子确认取自锁定数据；中文字体嵌入、长内容分页、文件索引及 SHA-256；失败留痕且可重试 |
| **审计日志** | 管理员按人员、日期、动作、结果、对象筛选，查看详情并将完整筛选结果归档为 JSON；业务内容按权限裁剪，凭据隐去，原始日志禁止改删 |
| **回归测试** | 14 个应用测试脚本、28 项引擎测试；覆盖迁移、权限、精确边界、复核状态机、真实 HTTP、PDF 失败重试及浏览器下载 |

### 开发中

| 模块 | 计划 |
|---|---|
| 历史趋势分析 | P7 剩余部分 |
| 安装包 / 服务化 / 备份恢复界面 | P8 |

### 三类角色的权限矩阵

按 FR-AUTH-02，三个角色看到的**目录条目完全相同**，只有可用性不同：

| 目录项 | 管理员 | 校验人员 | 复核人员 |
|---|:---:|:---:|:---:|
| 工作台概览 / 新建校验 / 我的记录 | — | **可用** | — |
| 待复核记录 / 全部记录 | — | — | **可用** |
| 历史趋势 | — | — | 预留，未实现 |
| 天平清单 | — | — | 可用 |
| 人员与权限 / 审计日志 | **可用** | — | — |
| 备份与恢复界面 | 预留，未实现 | — | — |

（`—` = 显示但置灰并标注「不可用」）

---

## 五、技术栈

| 层 | 选型 | 为什么 |
|---|---|---|
| **前端** | 原生 HTML / CSS / JavaScript | 零构建、零依赖，离线部署不用镜像源 |
| **后端** | Python 3.10 + 标准库 `http.server` | 同上；而且没有引入 Web 框架的必要 |
| **数据库** | SQLite（WAL 模式） | 单文件、零安装、零运维；本项目规模用不上 C/S 数据库 |
| **OCR** | PaddleOCR 3.3.2（PaddleX 3.3.10） | 中文数字识别效果好；可完全离线 |
| **语音** | faster-whisper 1.2.1（CTranslate2 4.8.2） | 比原版 whisper 快数倍，CPU 上也能跑 |
| **视频** | ffmpeg / ffprobe | 元信息读取与音频抽取 |
| **数值** | NumPy 2.2.6 / OpenCV 4.10.0 | |
| **测试** | 应用回归脚本 / unittest；引擎 pytest；浏览器 Playwright | 按测试类型安装开发依赖 |

**模型**：

| 用途 | 模型 |
|---|---|
| 全图文字检测 | `PP-OCRv5_mobile_det` |
| 全图文字识别 | `PP-OCRv5_mobile_rec` |
| **ROI 数字识别** | `en_PP-OCRv3_mobile_rec` |
| 语音识别 | `faster-whisper-small` |

---

## 六、系统架构

```
                        ┌──────────────────────────────┐
                        │   浏览器（原生 HTML/CSS/JS）    │
                        └───────────────┬──────────────┘
                                        │  HTTP + JSON
                        ┌───────────────▼──────────────┐
                        │      app-ui/server.py        │
                        │  静态页面 + 路由分发 + Cookie   │
                        └───────────────┬──────────────┘
                                        │
                        ┌───────────────▼──────────────┐
                        │   app-ui/api/  路由表 + 权限门  │
                        │   ① 解析会话  ② 登录检查        │
                        │   ③ 权限检查（拒绝也写审计）     │
                        └───────────────┬──────────────┘
                                        │
                        ┌───────────────▼──────────────┐
                        │  app-ui/services/  业务逻辑    │
                        │   认证 · 权限 · 审计 · 账户     │
                        │   （不写 SQL、不碰 HTTP）       │
                        └───────────────┬──────────────┘
                                        │
                        ┌───────────────▼──────────────┐
                        │  app-ui/models/  数据访问      │
                        │   唯一写 SQL 的地方            │
                        └───────────────┬──────────────┘
                                        │
                        ┌───────────────▼──────────────┐
                        │      SQLite  data/balance.db │
                        └──────────────────────────────┘

        ── 识别时另起子进程 ─────────────────────────────────

        app-ui/job.py
              │
              ▼
        recognition-api/recognition_api/recognizer.py
              │  构造隔离的子进程环境
              │  （PYTHONUTF8 / USERPROFILE / TMPDIR / 模型缓存都指向包内）
              ▼
        engine/balance-baseline/main.py
              │
              └─► ffmpeg / ffprobe · PaddleOCR · faster-whisper
```

### 分层原则

**三条纪律**，越界就会破坏可维护性：

1. **只有 `models/` 写 SQL** —— 业务层和接口层拿到的都是 `list[dict]`
2. **`services/` 不碰 HTTP** —— 只抛业务异常，由 `api/` 转成状态码，所以服务层可以完整单测
3. **`api/` 只做参数校验与异常转换** —— 不含业务判断，也不依赖 `http.server`（测试里直接构造 Request 就能调）

---

## 七、识别原理

### 五阶段流水线

| 阶段 | 做什么 | 输出 |
|---|---|---|
| **[1/5]** | ffprobe 读取视频元信息 | 时长、分辨率、有无音轨 |
| **[2/5]** | 加载两个 PaddleOCR 实例 | 全图检测器 + ROI 读数识别器 |
| **[3/5]** | 逐帧 OCR + 稳定示值检测 | **候选读数区间** |
| **[4/5]** | 语音识别（独立子进程） | 带词级时间戳的文本 |
| **[5/5]** | 事件解析 → 匹配 → 时间标注 → 写结果 | 九次测量明细 |

### 关键：先视觉，后语音

> **语音不产生数值。** 它只决定哪个**已经算好的**稳定区间对应第几次称量。

引擎先把整段视频扫完，找出所有"示值连续稳定 ≥3 秒"的区间 —— 这一步只看画面。
界面按所选天平的受控砝码计划分配九个槽位；独立称量优先依赖稳定平台和可观察的卸载间隔。
平台被 OCR 缺失切碎时不直接算作新一次；多余、缺失和未分配候选保留供人工核对。
CLI 未提供 `--plan` 时仍保留旧语音事件匹配模式，不能把该模式视为无语音九次提取。

好处：**没有语音的视频一样能跑**。语音只是辅助定位，不是必要条件。

### 数据漏斗（实测）

```
1181 帧采样
   │  示值连续稳定 ≥3 秒
   ▼
 18 个稳定区间
   │  与语音事件匹配（或按顺序分配）
   ▼
  9 次测量
```

### 双路 OCR

天平屏幕在画面里通常只占一小块，而且数字很小。

| 路径 | 用途 | 模型 |
|---|---|---|
| **全图路径** | 找到天平屏幕在哪（ROI），并跟踪它的位置变化 | `PP-OCRv5_mobile_det` + `PP-OCRv5_mobile_rec` |
| **ROI 路径** | 把 ROI 裁出来 **2× 放大**（`INTER_CUBIC`）后单独识别，拿准确数字 | `en_PP-OCRv3_mobile_rec` |

**为什么要两路**：全图 OCR 的识别模型拿到的是检测框切出来的小图，它**结构上就看不到检测框切掉的部分**。
所以需要先定位、再放大重识别。

**像素几何的作用边界**：像素只用来决定 *看哪里*、*要不要扩大裁剪重识别*、*这一帧算不算数*。
**数值永远来自 OCR**，这是"显示值必须与屏幕一致"这个要求的前提。

### 参数说明

[`engine/balance-baseline/config/default.yaml`](engine/balance-baseline/config/default.yaml) 里有几个经过实测调优的参数：

| 参数 | 值 | 为什么 |
|---|---|---|
| `ocr.numeric_edge_min_height_ratio` | `0.62` | 数字字形的高度必须达到检测框高度的 62% 才算数字。**低于这个值，单位字符 `g`（约 50% 高度）会被当成缺失的数字**，导致整帧被丢弃 —— 实测把某段录像的匹配率从 4/9 提到了 9/9 |
| `matching.before_seconds` | `15.0` | 语音事件向前匹配窗口 |
| `matching.after_seconds` | `5.0` | 向后匹配窗口。**方向不能反**：真实视频是"先放砝码、示值稳定后才说第几次称量"，所以稳定区间的**起点在语音之前**、终点在语音之后 |

---

## 八、仓库结构

```
Balance2026\                          ← 仓库根，也是完整包的根
├── README.md                         本文件
├── 启动.cmd                          双击启动（纯 ASCII，无 BOM）
├── .gitignore                        排除大文件与运行产物
│
├── app-ui\                           界面与本地服务
│   ├── server.py                     HTTP 服务
│   ├── job.py                        识别任务管理
│   ├── picker.py                     文件对话框 / 视频元信息 / 耗时估算
│   ├── store.py                      本地状态与耗时校准
│   ├── start-server.ps1              启动脚本（中文提示都在这里）
│   ├── start-server.cmd              ASCII 包装，绕过执行策略
│   ├── ui\                           前端
│   │   ├── index.html  app.js  style.css
│   │   ├── workbench.js  review-flow.js  record-tools.js
│   │   └── login.html  login.js  login.css  favicon.svg
│   ├── api\                          接口层
│   │   ├── routes.py                 路由表 + 权限门
│   │   ├── request.py                与 http.server 解耦的请求对象
│   │   ├── auth_api.py
│   │   ├── recognition_api.py
│   │   └── workbench_api.py             人员、台账、记录、复核与导出
│   ├── services\                     业务层
│   │   ├── security.py               权限矩阵 + 菜单结构 + 初始账户
│   │   ├── auth.py                   登录 / 会话 / 初始化
│   │   ├── accounts.py               账户播种、人员管理与密码重置
│   │   ├── catalog.py                受控天平与砝码台账
│   │   ├── records.py  recognition.py  九次证据与识别任务
│   │   ├── rules.py  workflow.py      判定、复核锁定与受控更正
│   │   ├── record_query.py  assessment_batch.py
│   │   ├── pdf_export.py  audit_query.py
│   │   ├── audit.py                  审计写入
│   │   └── errors.py
│   ├── models\                       数据访问层
│   │   ├── accounts.py
│   │   ├── catalog.py  records.py
│   │   └── audit.py
│   ├── db\                           数据库
│   │   ├── schema.sql                v1 初始结构
│   │   ├── 002_workbench.sql  003_review.sql   迁移后共 21 张表
│   │   ├── triggers*.sqlite.sql      共 20 个保护触发器
│   │   ├── connection.py             唯一出现 PRAGMA 的地方
│   │   ├── migrate.py                版本化迁移
│   │   └── verify_*.py               回归测试
│   ├── requirements.txt             应用运行依赖（PDF）
│   ├── requirements-dev.txt         应用开发依赖
│   └── tests\                        回归测试
│       ├── run_all.py                一键跑全部
│       └── verify_*.py  test_*.py  ui_*.js  ui_*.cjs
│
├── recognition-api\                  引擎调用封装
│   └── recognition_api\
│       └── recognizer.py             子进程环境隔离 + 进度解析
│
└── engine\                           识别引擎
    └── balance-baseline\
        ├── main.py                   引擎入口
        ├── service.py                内部 HTTP 任务接口（可选）
        ├── src\                      识别、匹配与任务模块
        │   ├── ocr.py                双路 OCR
        │   ├── display_locator.py    天平屏幕定位与跟踪
        │   ├── reading_parser.py     示值解析（原始值 / 单位 / 位数）
        │   ├── stability.py          稳定区间检测
        │   ├── event_parser.py       语音事件解析
        │   ├── matcher.py            事件与区间匹配
        │   ├── measurement_plan.py   受控砝码计划与九次视觉候选
        │   ├── time_resolver.py      时间轴解析
        │   └── ...
        ├── config\default.yaml       参数
        ├── scripts\                  性能基准与视觉计划回归工具
        └── tests\                    引擎自身的测试
```

### 仓库里**没有**什么

下面这些因为体积原因不进版本库（`.gitignore` 已排除），
**要跑起来需要另外准备** —— 或者直接用"完整包"：

| 目录 | 大小 | 是什么 | 从哪儿来 |
|---|---:|---|---|
| `python\` | 942 MB | 便携 Python 3.10.8 + 77 个依赖 | 用 `python -m venv` 自建（见[快速开始](#九快速开始)） |
| `tools\ffmpeg\` | 426 MB | `ffmpeg.exe` + `ffprobe.exe` | https://www.gyan.dev/ffmpeg/builds/ |
| `engine\balance-baseline\models\` | 464 MB | `faster-whisper-small` 语音模型 | 按[模型准备](#模型准备)下载或复制离线资源 |
| `engine\.cache\` | 36 MB | PaddleOCR 模型缓存 | 按[模型准备](#模型准备)提前下载 |
| `app-ui\data\` | — | 数据库与识别输出 | 首次启动自动创建 |

**完整包（含以上全部）约 1.8 GB，另外分发。**

---

## 九、快速开始

### 环境要求

| | |
|---|---|
| 操作系统 | Windows 10 / 11（64 位） |
| Python | 3.10（从源码跑时需要；完整包自带） |
| 网络 | 完整包**不需要**；从源码首次准备时需要 |
| 磁盘 | 完整包约 2 GB；从源码约 1.5 GB（含模型与 ffmpeg） |

### 方式 A：用完整包（推荐给使用者）

1. 拿到完整包（约 1.8 GB，另渠道分发）
2. **完整解压**（不要只解压一部分）
3. 双击 **`启动.cmd`**
4. 浏览器自动打开 `http://127.0.0.1:8770/`
5. 用 [`operator` / `Balance2026`](#二初始账户) 登录

### 方式 B：从源码跑（开发者）

```powershell
# 1. 使用 64 位 Python 3.10 创建环境
# 以下命令均在仓库根目录执行
python -m venv .venv

# 2. 安装 CPU 识别依赖及应用依赖（包含 PDF 导出）
.\.venv\Scripts\python.exe -m pip install -r engine\balance-baseline\requirements-cpu.lock.txt -r app-ui\requirements.txt
.\.venv\Scripts\python.exe -m pip check

# 3. 准备 ffmpeg.exe 与 ffprobe.exe，放进 tools\ffmpeg\
#    然后按下面的“模型准备”完成 OCR 和语音模型下载。

# 4. 在仓库根目录启动；不需要手动激活虚拟环境
powershell -NoProfile -ExecutionPolicy Bypass -File .\app-ui\start-server.ps1 -Open
```

FFmpeg 的 Windows 构建可从 [Gyan](https://www.gyan.dev/ffmpeg/builds/) 获取，保留对应许可证。上述依赖使用 CPU Paddle，无需安装 CUDA 或 GPU Paddle。

### 模型准备

在仓库根目录执行以下命令，首次下载需要联网；已有完整模型时可以直接复制到表中的位置。

```powershell
# OCR：下载三个模型到项目内的 PaddleX 缓存
$env:PADDLE_PDX_CACHE_HOME = Join-Path (Get-Location) 'engine\.cache\paddlex'
.\.venv\Scripts\python.exe -c "from paddlex.inference.utils.official_models import official_models; names = ('PP-OCRv5_mobile_det', 'PP-OCRv5_mobile_rec', 'en_PP-OCRv3_mobile_rec'); [print(official_models[name]) for name in names]"

# ASR：下载 CTranslate2 格式的 Whisper small 本地模型
.\.venv\Scripts\python.exe -c "from modelscope.hub.snapshot_download import snapshot_download; snapshot_download('pengzhendong/faster-whisper-small', local_dir='engine/balance-baseline/models/faster-whisper-small')"
```

| 资源 | 本地位置 |
|---|---|
| OCR 检测 | `engine\.cache\paddlex\official_models\PP-OCRv5_mobile_det\` |
| OCR 全图识别 | `engine\.cache\paddlex\official_models\PP-OCRv5_mobile_rec\` |
| OCR 数字识别 | `engine\.cache\paddlex\official_models\en_PP-OCRv3_mobile_rec\` |
| 语音模型 | `engine\balance-baseline\models\faster-whisper-small\`，保留 `model.bin`、配置、词表等完整文件 |

模型、FFmpeg、虚拟环境和数据库均不随 Git 提交。离线部署须提前准备依赖安装包、工具和全部模型；换机器时重建虚拟环境，不能只复制开发机的 `.venv`。

Windows 下应通过 `启动.cmd` 或 `app-ui\start-server.ps1` 启动。脚本会为中文项目路径中的 Paddle 模型建立英文目录联接，不搬迁模型；直接运行 `python app-ui/server.py` 不会完成这项环境设置。

`start-server.ps1` 会自动定位解释器与引擎：

| | 优先 | 兜底 |
|---|---|---|
| Python | `<根>\python\python.exe` | `<根>\.venv\Scripts\python.exe` |
| 引擎 | `<根>\engine` | `E:\balancejiasu` |

直接调用服务或识别封装时，可以用环境变量指定其他引擎；标准启动脚本会按项目布局重新探测并设置该值：

```powershell
$env:BALANCE_ENGINE = 'D:\另一份引擎'   # 目录里要有 balance-baseline\main.py
```

### 方式 C：只跑识别引擎（不启界面）

```powershell
cd engine\balance-baseline
..\..\.venv\Scripts\python.exe main.py --video D:\some.mp4 --output outputs\run1 --device cpu
```

常用参数：

| 参数 | 说明 |
|---|---|
| `--video` | 输入视频 |
| `--output` | 输出目录 |
| `--device` | `cpu` 或 `cuda` |
| `--max-seconds` | 只处理前 N 秒（调试用） |
| `--skip-asr` | 跳过语音识别；配合 `--plan` 可按受控计划提取视觉称量 |
| `--plan` | 计划 JSON 路径，`weights` 含三个不同标称值 `nominal_g` 与可选 `range_id`；缺配置时保留九个空槽和所有候选 |

调试时加 `--max-seconds 15 --skip-asr`，几秒就能看出视觉部分正不正常。

---

## 十、使用说明

### 界面上的四个步骤

```
① 导入视频  →  ② 核对测量  →  ③ 提交复核  →  ④ 确认归档
```

**①～④ 已有可运行流程**：受控配置与视频 → 九次人工核对和逐次判定 → 校验人员电子提交 → 复核人员确认锁定或退回。确认后复核人员在记录详情点击「导出正式 PDF」。历史趋势仍待开发。

记录列表支持天平多选、校验日期区间（含首尾日期）、校验人员、结论与状态组合查询；管理员进入「系统配置 → 审计日志」，可查看操作详情并归档当前筛选的全部日志，归档不受当前分页影响。

正式 PDF 的运行依赖为 `app-ui/requirements.txt` 中的 ReportLab。本机已安装，Windows 默认使用系统微软雅黑并嵌入 PDF；其他环境可用 `BALANCE_PDF_FONT` 指定本地 TrueType 中文字体。PDF 成功生成后存入数据目录的 `exports/记录ID/` 并登记文件索引，导出失败不会改变复核状态。

### 一次完整操作

**① 选择视频**
点「选择视频」弹系统文件对话框，选一段 MP4。
选完会显示文件大小、时长、分辨率，以及**预计耗时**。

**② 开始识别**
点「开始识别」。右侧实时显示：

- **识别文字流** —— 程序当前读到的屏幕数字（逐采样帧）
- **运行日志** —— 引擎的原始输出，用来确认没卡死

进度百分比表示**视频画面处理进度**，不是总耗时进度。
处理时间约为视频时长的 **1～3 倍**，取决于 CPU。

**③ 核对并保存判定**
逐次回看原视频，核对九次原始数字、g/mg 单位和视频位置；修改示值必须说明原因。核对清洁、水平、内部校正状态，填写异常处置说明后点击「保存并更新判定」。页面分别显示测量总体结论、校验当日放行条件及提交检查原因。缺失配置、单位或未核对项会阻止提交。

**④ 提交与复核**
校验人员点击「电子确认并提交复核」并勾选确认。复核人员从「待复核记录」打开详情，查看视频、九次限值和冻结配置，电子确认后锁定；退回必须填写原因。校验人员修改待复核记录需填写修改说明，保存后回到草稿并重新提交。

**⑤ 锁定后的更正**
原校验人员申请受控更正，复核人员批准后建立关联草稿；原记录保持锁定。新草稿沿用原视频和冻结配置，九次数据重新核对，再次提交、复核。人员或设备识别有差异时，需先由复核人员核实授权；单纯填写说明不能越过差异检查。

识别中途可点击「中止」，保留草稿后继续处理。

### 数据放在哪

首次启动会自动创建 `app-ui\data\`：

```
app-ui\data\
  balance.db      数据库（账户、审计、校验记录）
  backups\        数据库自动备份
  videos\         已导入视频证据副本（带数据库文件索引和 SHA-256）
  runs\           每次识别的输出（含调试图与日志）
```

**备份就是备份这个 `data\` 目录。**

> **`data\` 必须在本地磁盘上**，不能放网络共享盘（NAS / 映射驱动器）。
> SQLite 在网络文件系统上的锁不可靠，会导致**数据库损坏**。

---

## 十一、开发指南

### 跑测试

应用测试前安装开发依赖；引擎测试另需 pytest。以下命令从仓库根目录执行：

```powershell
.\.venv\Scripts\python.exe -m pip install -r app-ui\requirements-dev.txt
.\.venv\Scripts\python.exe -X utf8 app-ui\tests\run_all.py

# 可选：运行引擎自身的测试
.\.venv\Scripts\python.exe -m pip install pytest
Push-Location engine\balance-baseline
..\..\.venv\Scripts\python.exe -X utf8 -m pytest tests -q
Pop-Location
```

前端行为用例需要 Node.js；真实浏览器用例还需要 Playwright 及 Chromium/Chrome/Edge。可通过 `BALANCE_PLAYWRIGHT_MODULE` 指定 Playwright 模块路径，缺少依赖时会明确跳过相应组。查看测试输出中的跳过提示，不能将未执行的浏览器用例视为已通过。

| 脚本 | 覆盖 | 检查项 |
|---|---|---|
| `db/verify_schema.py` | 表结构、约束、触发器真的生效 | 32 |
| `db/verify_migrate.py` | 连接层、迁移、事务回滚、备份、线程模型 | 32 |
| `tests/verify_picker.py` | 文件对话框（含"位置不可用"那个 bug 的回归） | 17 |
| `tests/verify_ui_style.py` | 字体规范 + 文字对比度 | 11 |
| `tests/verify_ui_static.py` | 前端 id 一致性、权限矩阵、公开接口清单 | 13 |
| `tests/test_ui_behavior.py` | 执行前端脚本，覆盖草稿切换、视频隔离、加载失败和运行中切换保护（需要 Node.js） | 1 组行为场景 |
| `tests/verify_p1_auth.py` | 认证、会话、越权、人员管理 | 85 |
| `tests/verify_p1_seed.py` | 内置账户、幂等、审计不可删 | 40 |
| `tests/verify_p1_http.py` | 真实 HTTP 端到端（Cookie、状态码、静态页） | 78 |
| `tests/test_workbench.py` | v1 升级、九次草稿、快照、人工修正、所有权、任务互斥与中止；管理员重置密码、会话撤销与审计 | 14 |
| `tests/test_review_workflow.py` | 精确边界、放行、电子确认、退回重提、授权失效、锁定与受控更正；列表判定一致性与冻结结论 | 24 |
| `tests/test_review_http.py` | 独立 Cookie 的真实 HTTP 复核、更正、角色隔离、密码重置、PDF 失败及下载、审计归档 | 3 个完整场景 |
| `tests/test_query_export_audit.py` | 组合查询权限及日期边界、冻结姓名、批量判定一致性与千条分页、PDF 并发导出及失败重试、审计业务内容隔离及凭据隐藏 | 16 |
| `tests/test_ui_features.py` | 真实浏览器组合查询、多选、审计分页及完整归档、PDF 下载和失败重试、窄屏布局 | 1 组完整场景 |

**全部在临时数据库上跑，跑完自动清理，不碰 `data\` 下的真实数据。**

### 数据库迁移

```powershell
cd app-ui
..\.venv\Scripts\python.exe -X utf8 -m db              # 建库 / 升级
..\.venv\Scripts\python.exe -X utf8 -m db --status     # 只看状态（不创建任何文件）
..\.venv\Scripts\python.exe -X utf8 -m db --backup     # 手工备份
```

新增迁移只需往 `db/migrate.py` 的 `MIGRATIONS` 里**追加**一条：

```python
MIGRATIONS = (
    Migration(1, "初始结构…", "schema.sql"),
    Migration(2, "新增 xxx 字段", "migrations/002_xxx.sql"),   # ← 追加
)
```

> **已发布的迁移只允许追加，不允许修改** —— 改已发布的版本会让不同客户的库结构不一致。

### 数据库无关性

因为选型在设计评审前可能变化，`schema.sql` 刻意写成**数据库无关的标准 SQL**：

| 禁用 | 改成 |
|---|---|
| `AUTOINCREMENT` / `SERIAL` | 应用层生成的 UUID |
| `datetime('now')` / `NOW()` | **时间由应用层生成后传参** |
| `PRAGMA` | 只在 `db/connection.py` 出现 |
| `CREATE TRIGGER ... RAISE` | 按数据库分文件（`triggers.sqlite.sql`） |
| `BOOLEAN` / `ENUM` | `SMALLINT` / `VARCHAR` + `CHECK` |
| JSON 函数 | 结构化数据用子表 |

`verify_schema.py` 会**自动扫描**这 9 类语法（扫描前先剥掉注释）。

**时间格式统一为 ISO 8601 带毫秒**（`2026-10-12T23:21:20.155+08:00`）——
字典序等于时间序，所以范围查询直接字符串比较，不需要任何数据库的日期函数。

### 代码风格

- 4 空格缩进，`snake_case` 函数与模块，`PascalCase` 类，`UPPER_CASE` 常量
- 路径一律用 `pathlib.Path`
- 可调阈值放 YAML，**不要写死在代码里**
- **保留原始证据**：原始 OCR / ASR 结果、显式单位、来源标记、缺失用 `None` 不用默认值

### 几个容易踩的坑

| 坑 | 说明 |
|---|---|
| `.ps1` 必须有 UTF-8 BOM | Windows PowerShell 5.1 对**无 BOM** 的 UTF-8 `.ps1` 按 GBK 解码，中文全乱 |
| `.cmd` 必须**无** BOM 且纯 ASCII | `cmd.exe` 处理 BOM 和非 ASCII 字节都不可靠 |
| 启动脚本不要设 `USERPROFILE` | 设了会让文件对话框找不到 `%USERPROFILE%\Desktop`（见[关键设计决策](#十二关键设计决策)） |

---

## 十二、关键设计决策

| 决策 | 原因 |
|---|---|
| **用 SQLite 而不是 MySQL / PostgreSQL** | 离线物理隔离内网 + 用户拿到包就要能用，数据库不能是"用户要装的东西"。SQLite 标准库自带、单文件、零运维。代价是只能一台机器跑、数据目录必须在本地磁盘 |
| **保留数据库无关的写法** | 选型未定时的低成本保险。业务层与数据层严格分离，将来换库只动 `models/` |
| **原始示值存字符串而不是数字** | SRS 5.1 要求"不得以换算值代替原始示值"。存成数字会丢末尾的零，而**末尾的零是精度证据** |
| **`config_snapshot` 冻结当时的配置** | 如果记录靠实时 join 天平清单取限值，**天平清单一改，所有历史记录的判定结果都会跟着变** —— 这是事后无法补救的数据正确性问题 |
| **审计日志只追加** | 应用层没有改删接口，数据库层再用触发器挡住。实测 `DELETE FROM audit_log` 会被拒绝 |
| **账户只停用不删除** | FR-PER-01 要求"停用后历史记录中的人员信息仍可追溯"。审计日志还冗余保存了 `actor_login`，所以删了账户留痕依然完整 |
| **目录对所有角色一致，只置灰不隐藏** | FR-AUTH-02 的硬要求 |
| **匹配窗口是 15 秒 / 5 秒，不是 15/30** | 真实视频是"先放砝码、示值稳定后才说第几次称量"——稳定区间的**起点在语音之前**。原来的 15/30 假设方向反了 |
| **页面字体用微软雅黑** | 与需求调研阶段的界面示意图一致；且实测**微软雅黑的数字是等宽的**（0/1/8 均 8.80px @15px），所以示值天然对齐，不必再混等宽西文字体 |
| **启动脚本故意不设 `USERPROFILE`** | 设了会让 Windows 文件对话框找不到 `%USERPROFILE%\Desktop`，每次点「选择视频」都弹「位置不可用」。引擎子进程的 `USERPROFILE` 由 `_build_env()` 单独重定向 |
| **交付包用便携 Python 而不是 `.venv`** | venv 只是个空壳，靠 `pyvenv.cfg` 里**绝对路径**的 `home` 去找基础 Python。实测 `home` 失效即退出码 103，改成相对路径也不认（必须绝对）。所以用「基础运行时 + venv 的 site-packages」合成一个自足 Python |

---

## 十三、常见问题

### 双击 `启动.cmd` 一闪而过

用 PowerShell 手动跑，能看到报错：

```powershell
cd Balance2026\app-ui
powershell -NoProfile -ExecutionPolicy Bypass -File .\start-server.ps1
```

### 端口 8770 被占用

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\start-server.ps1 -Port 8771
```

### 点「选择视频」没反应 / 弹「位置不可用」

从源码跑时，`python\tcl\` 是文件对话框必需的（完整包自带）。

如果确实弹了「位置不可用」，说明 `%USERPROFILE%` 下的 `Desktop` 目录有问题。
`app-ui\start-server.ps1` **故意不改** `USERPROFILE`（见[关键设计决策](#十二关键设计决策)），请不要加回去。

### 识别很慢

CPU 占用是正常的。耗时大致是视频时长的 **1～3 倍**，同一台机器上波动也很大 ——
同样的视频实测出现过 **216 秒 / 424 秒 / 1311 秒**（同一份 1777 次 OCR 调用）。
界面上给的预计耗时是经验值，仅供参考。

### 想换一份引擎做对照

```powershell
$env:BALANCE_ENGINE = 'D:\另一份引擎'
```

指向的目录里要有 `balance-baseline\main.py`。

### 怎么彻底重来

删掉 `app-ui\data\` 整个目录。下次启动会重建数据库并装回[初始账户](#二初始账户)。

> 注意：数据库层有触发器**禁止删除审计日志**，所以"清空审计"只能靠删库，不能靠 SQL。这是有意设计的。

### 忘记口令了怎么办

请联系系统管理员，在「人员与权限」找到该人员并点击「重置密码」，输入并再次确认新密码，勾选账户确认后保存。重置会使该账户的全部旧会话失效；本人用新密码登录后，页面会提示通过右上角「修改密码」设置本人密码。保留原数据库，避免丢失历史记录和审计信息。

---

## 十四、已知限制

1. **只能一台机器跑。** SQLite 是应用进程内的库，不是服务；两台机器共享一个数据库文件会导致损坏。
2. **数据目录必须是本地磁盘。** 网络盘（NAS / 映射驱动器）上的文件锁不可靠。
3. **不能放 `C:\Program Files`。** 该目录普通用户无写权限，而 SQLite 需要在同目录写 `-wal` / `-shm`。
4. **备份不能用"复制文件"。** 数据可能在 `-wal` 里（实测见过主文件 4 KB 而 WAL 458 KB 的情况），直接复制会得到空库。程序走的是 SQLite 的在线备份 API。
5. **拍摄起始时间需人工确认。** 引擎会保留可用时间证据；核对页以人工确认的起始时间加真实视频偏移形成逐次时间，并记录来源，不把文件修改时间当成拍摄时间。
6. **并发写是单写者。** SQLite 的写锁是全局的（WAL 下仍只有一个写者）。对本项目规模（一个实验室、每天几条记录）绰绰有余。
7. **仓库不含模型与运行时。** 见[仓库里没有什么](#仓库里没有什么)。
8. **初始口令是公开的。** 交付后必须改。

---

## 十五、路线图

| 期 | 内容 | 状态 |
|---|---|---|
| **P0** | 数据库结构 / 连接层 / 迁移器 | 完成 |
| **P1** | 认证与权限 / 人员管理 / 越权留痕 | 完成 |
| **P2** | 审计日志查看页 | 第三批完成筛选、详情与离线归档 |
| **P3** | 记录持久化（九次明细 + 配置快照 + 人工修正留痕） | 完成 |
| **P4** | 判定规则（±0.05%，边界为合格，逐次判定） | 第二批已实现并验证 |
| **P5** | 提交与复核闭环（确认 / 退回 / 锁定 / 受控更正） | 第二批已实现并验证 |
| **P6** | 天平清单与砝码套装维护 | 本轮已实现 |
| **P7** | 查询 / 趋势分析 / PDF 导出 | 第三批完成组合查询及正式 PDF；历史趋势待实现 |
| **P8** | 安装包 / 服务化 / 备份恢复 / 空白机器验证 | 未开始 |

**关键路径 P0 → P1 → P3 → P5 已可演示。** 交付前仍需真实台账配置、人工标注准确率验收及 P7/P8 等剩余功能。

---

## 十六、许可证

本项目为项目交付物，许可证待定。在明确之前请勿对外分发。

---

<div align="center">
<sub>依据《电子天平日常校验视频分析系统 软件需求规格说明书》V1.0（SRS-EBVA-001）开发</sub>
</div>
