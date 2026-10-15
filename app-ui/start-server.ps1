<#
.SYNOPSIS
    启动「电子天平日常校验 · 视频分析系统」本地服务。

.DESCRIPTION
    不需要手动激活虚拟环境。脚本会准备好本项目自带的运行环境：

      1. 使用项目内 .venv 的 Python 3.10 解释器；
      2. 把项目内 tools\ffmpeg 加入 PATH（ffprobe 与引擎都要用）；
      3. 把用户主目录和临时目录指向项目内 .cache，避免依赖库往 C 盘写缓存。

    以上环境变量只对本次脚本进程及其子进程生效，不修改系统设置。

    服务默认只监听本机 127.0.0.1，同一网段的其他机器访问不到。

.PARAMETER Port
    监听端口，默认 8770。端口被占用时会给出提示和替代端口。

.PARAMETER BindHost
    监听地址，默认 127.0.0.1（仅本机可访问）。

    ⚠ 改成 0.0.0.0 会让同网段任何人都能调用本服务的接口，
      服务使用账户认证；跨机器部署还需另行配置 TLS 与访问范围。

.PARAMETER Open
    启动后自动用默认浏览器打开界面。

.EXAMPLE
    .\start-server.ps1
    在默认端口启动，手动打开 http://127.0.0.1:8770/

.EXAMPLE
    .\start-server.ps1 -Open
    启动并自动打开浏览器。

.EXAMPLE
    .\start-server.ps1 -Port 8780 -Open
    换端口启动（8770 被别的程序占用时）。

.NOTES
    停止服务：在本窗口按 Ctrl+C。

    已知限制：服务被强制结束时，如果当时正在跑识别，那个识别子进程有可能
    残留。正常收尾请用界面上的「中止」按钮，或等识别跑完再停服务。
#>
[CmdletBinding()]
param(
    [int]$Port = 8770,
    [string]$BindHost = '127.0.0.1',
    [switch]$Open
)

$ErrorActionPreference = 'Stop'

$AppUi  = $PSScriptRoot
$Root   = Split-Path -Parent $AppUi          # 包根（交付包）或项目根（开发机）
$Server = Join-Path $AppUi 'server.py'
$Ffmpeg = Join-Path $Root 'tools\ffmpeg'
$Cache  = Join-Path $Root '.cache\home'
$Url    = "http://${BindHost}:$Port/"

# ── 解释器：交付包自带 python\，开发机用 .venv ──────────────────────────
# ★ 交付包必须用自带的便携 Python。.venv 的 pyvenv.cfg 里 home 指向的是
#   打包那台机器上的基础 Python，换台机器根本启动不了（实测退出码 103：
#   No Python at '...\python.exe'）。所以两者都找，交付包优先。
$Python = Join-Path $Root 'python\python.exe'
if (-not (Test-Path -LiteralPath $Python)) {
    $Python = Join-Path $Root '.venv\Scripts\python.exe'
}

# ── 引擎：包内 engine\，开发机在 E:\balancejiasu ───────────────────────
$Engine = Join-Path $Root 'engine'
if (-not (Test-Path -LiteralPath (Join-Path $Engine 'balance-baseline\main.py'))) {
    $Engine = 'E:\balancejiasu'
}
# 交给子进程，让 picker.py 用同一个值 —— 免得两边各猜一套
$env:BALANCE_ENGINE = $Engine

function Write-Head {
    Write-Host ''
    Write-Host '  电子天平日常校验 · 视频分析系统' -ForegroundColor Cyan
    Write-Host '  ────────────────────────────────────────────' -ForegroundColor DarkGray
}

# ── 前置检查 ────────────────────────────────────────────────────────────

if (-not (Test-Path -LiteralPath $Python)) {
    Write-Head
    Write-Host '  ✗ 找不到 Python 解释器：' -ForegroundColor Red
    Write-Host "    $Python"
    Write-Host ''
    Write-Host '    交付包应当自带 python\ 目录；开发机应当有 .venv。' -ForegroundColor DarkGray
    exit 2
}

if (-not (Test-Path -LiteralPath $Server)) {
    Write-Head
    Write-Host "  ✗ 找不到服务入口：$Server" -ForegroundColor Red
    exit 2
}

$ffprobeMissing = -not (Test-Path -LiteralPath (Join-Path $Ffmpeg 'ffprobe.exe'))

# ── 端口检查 ────────────────────────────────────────────────────────────
# 已在本服务在跑 -> 直接打开浏览器；被别的程序占用 -> 提示换端口。

$listening = Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue
if ($listening) {
    $ownerPid = $listening[0].OwningProcess
    $owner    = Get-Process -Id $ownerPid -ErrorAction SilentlyContinue

    $alreadyOurs = $false
    try {
        $probe = [System.Net.WebRequest]::Create("http://127.0.0.1:$Port/api/health")
        $probe.Timeout = 2000
        $response = $probe.GetResponse()
        $alreadyOurs = [int]$response.StatusCode -eq 200
        $response.Close()
    } catch { }

    Write-Head
    if ($alreadyOurs) {
        Write-Host "  服务已经在运行：$Url" -ForegroundColor Yellow
        Write-Host '  无需重复启动。'
        if ($Open) {
            Start-Process $Url
            Write-Host '  已为你打开浏览器。' -ForegroundColor DarkGray
        }
        exit 0
    }

    Write-Host "  ✗ 端口 $Port 已被占用" -ForegroundColor Red
    Write-Host "    占用进程：$($owner.ProcessName)（PID $ownerPid）"
    Write-Host ''
    Write-Host "    换一个端口重试：  .\start-server.ps1 -Port $($Port + 1)" -ForegroundColor DarkGray
    exit 3
}

# ── 环境准备（只影响本次进程及其子进程）────────────────────────────────
#
# ★ 这里**故意不设 USERPROFILE / HOME**。
#
#   踩过的坑：原来把 USERPROFILE 指向 .cache\home，结果每次点「选择视频」
#   都弹「位置不可用：...\.cache\home\Desktop 不可用」。
#
#   原因：Windows 的通用文件对话框会用 %USERPROFILE% 下的外壳文件夹
#   （Desktop / Documents / Downloads …）去填左侧导航栏，而 .cache\home
#   里只有缓存目录、没有 Desktop。实测 .NET 的 GetFolderPath('Desktop')
#   在这种情况下**直接返回空字符串**，对话框就崩在这儿。
#
#   引擎子进程的 USERPROFILE / HOME 由 recognition_api 的 _build_env()
#   单独设置（那里才是真正需要的地方——Paddle 的 DATA_HOME 走它），
#   所以本进程不需要、也不应该改。

New-Item -ItemType Directory -Force -Path $Cache | Out-Null

$env:PATH       = "$Ffmpeg;$env:PATH"
$env:PYTHONUTF8 = '1'
foreach ($key in 'TMPDIR', 'TEMP', 'TMP') { Set-Item -Path "env:$key" -Value $Cache }

# Paddle 的 Windows 原生模型加载器无法打开某些中文路径。
# 用英文目录联接访问原缓存，模型仍保存在项目中；不同项目使用不同入口。
$ModelCache = Join-Path $Engine '.cache\paddlex'
if ((Test-Path -LiteralPath $ModelCache) -and $ModelCache -match '[^\x00-\x7F]') {
    $ModelCache = (Resolve-Path -LiteralPath $ModelCache).Path
    $ModelHasher = [System.Security.Cryptography.SHA256]::Create()
    try {
        $ModelHash = ([System.BitConverter]::ToString(
            $ModelHasher.ComputeHash([System.Text.Encoding]::UTF8.GetBytes($ModelCache))
        )).Replace('-', '').ToLowerInvariant().Substring(0, 12)
    } finally { $ModelHasher.Dispose() }
    $ModelAliasParent = Join-Path $env:USERPROFILE '.cache'
    $ModelAlias = Join-Path $ModelAliasParent "balance2026-paddlex-$ModelHash"
    if ($ModelAlias -match '[^\x00-\x7F]') {
        throw 'Paddle model alias also contains non-ASCII characters; use an ASCII model cache path.'
    }
    New-Item -ItemType Directory -Force -Path $ModelAliasParent | Out-Null
    if (-not (Test-Path -LiteralPath $ModelAlias)) {
        New-Item -ItemType Junction -Path $ModelAlias -Target $ModelCache | Out-Null
    }
    $ModelAliasItem = Get-Item -LiteralPath $ModelAlias
    if ($ModelAliasItem.LinkType -ne 'Junction' -or [string]$ModelAliasItem.Target -ne $ModelCache) {
        throw "Unexpected Paddle model alias target: $ModelAlias"
    }
    $env:PADDLE_PDX_CACHE_HOME = $ModelAlias
}

# ── 启动 ────────────────────────────────────────────────────────────────

Write-Head
Write-Host "  界面地址   $Url"
Write-Host "  解释器     $Python"
Write-Host "  识别引擎   $Engine"
$DataDirectory = if ($env:BALANCE_DATA_DIR) { $env:BALANCE_DATA_DIR } else { Join-Path $AppUi 'data' }
Write-Host "  运行记录   $(Join-Path $DataDirectory 'runs')"
Write-Host ''

if ($ffprobeMissing) {
    Write-Host "  ⚠ 找不到 $Ffmpeg\ffprobe.exe" -ForegroundColor Yellow
    Write-Host '    服务能启动，但「选择视频」会失败。' -ForegroundColor Yellow
    Write-Host ''
}
if ($BindHost -ne '127.0.0.1' -and $BindHost -ne 'localhost') {
    Write-Host "  ⚠ 正在监听 $BindHost" -ForegroundColor Yellow
    Write-Host '    同网段其他机器可以访问本服务，而它没有任何认证。' -ForegroundColor Yellow
    Write-Host ''
}

Write-Host '  停止服务：按 Ctrl+C' -ForegroundColor DarkGray
Write-Host ''

$serverArgs = @('-X', 'utf8', '-u', 'server.py', '--host', $BindHost, '--port', "$Port")
if ($Open) { $serverArgs += '--open' }

Push-Location $AppUi
try {
    & $Python @serverArgs
    $exitCode = $LASTEXITCODE
} finally {
    Pop-Location
}

exit $exitCode
