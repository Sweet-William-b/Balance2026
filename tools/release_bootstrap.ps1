$ErrorActionPreference = 'Stop'
$mode = $args[0]
$options = @($args | Select-Object -Skip 1)

function Get-InstallLock([string]$path) {
    $until = [DateTime]::UtcNow.AddMinutes(5)
    do {
        try {
            return [IO.File]::Open($path, 'OpenOrCreate', 'ReadWrite', 'None')
        } catch [IO.IOException] {
            if ([DateTime]::UtcNow -ge $until) { throw }
            Start-Sleep -Milliseconds 300
        }
    } while ($true)
}

function Get-Sha256([string]$path) {
    $algorithm = [Security.Cryptography.SHA256]::Create()
    $stream = [IO.File]::OpenRead($path)
    try {
        return [BitConverter]::ToString($algorithm.ComputeHash($stream)).Replace('-', '')
    } finally {
        $stream.Dispose()
        $algorithm.Dispose()
    }
}

try {
    if ($mode -notin @('Web', 'LAN')) { throw '请选择启动.cmd 或 Start-LAN.cmd。' }
    $info = Get-Content -LiteralPath (Join-Path $PSScriptRoot 'build.json') -Raw | ConvertFrom-Json
    $payload = Join-Path $PSScriptRoot 'app.zip'
    $apkFile = 'android/Balance2026-Android-test.apk'
    $apk = Join-Path $PSScriptRoot 'B26.apk'
    if ($info.sha256 -notmatch '^[0-9a-f]{64}$' -or $info.apk -ne $apkFile -or
        !(Test-Path -LiteralPath $payload -PathType Leaf) -or !(Test-Path -LiteralPath $apk -PathType Leaf)) {
        throw '离线包文件缺失。请完整解压后再启动。'
    }
    $version = 'v' + $info.sha256.Substring(0, 16)
    $bases = if ($env:BALANCE_INSTALL_ROOT) { @($env:BALANCE_INSTALL_ROOT) } else {
        @((Join-Path ([Environment]::GetFolderPath('LocalApplicationData')) 'B26'),
          (Join-Path $env:USERPROFILE 'B26'))
    }
    $root = $null
    foreach ($candidate in $bases) {
        $candidate = [IO.Path]::GetFullPath($candidate)
        if ($candidate -notmatch '^[a-zA-Z]:[\\/]' -or
            (Join-Path $candidate $version).Length + 1 + $info.max_relative_path -gt 245) {
            continue
        }
        try {
            [void][IO.Directory]::CreateDirectory($candidate)
            $lock = Get-InstallLock (Join-Path $candidate 'setup.lock')
            $root = $candidate
            break
        } catch [UnauthorizedAccessException] {
            continue
        }
    }
    if (!$root) {
        throw '无法创建本地运行目录。请让部署人员将 BALANCE_INSTALL_ROOT 指向一个较短、可写的本地目录。'
    }

    try {
        $runtime = Join-Path $root $version
        if (!(Test-Path -LiteralPath (Join-Path $runtime 'release-manifest.json') -PathType Leaf)) {
            Write-Host "正在安装内置运行环境，目标目录 $runtime"
            if ((Get-Sha256 $payload) -ne $info.sha256 -or (Get-Sha256 $apk) -ne $info.apk_sha256) {
                throw '离线包内容校验失败。请重新复制或解压发布 ZIP。'
            }
            Add-Type -AssemblyName System.IO.Compression.FileSystem
            $stage = Join-Path $root ('t' + [Guid]::NewGuid().ToString('N').Substring(0, 16))
            [void][IO.Directory]::CreateDirectory($stage)
            try {
                [IO.Compression.ZipFile]::ExtractToDirectory($payload, $stage)
                $installedApk = Join-Path $stage $apkFile
                [void][IO.Directory]::CreateDirectory([IO.Path]::GetDirectoryName($installedApk))
                [IO.File]::Copy($apk, $installedApk)
                [IO.Directory]::Move($stage, $runtime)
            } finally {
                if ([IO.Directory]::Exists($stage) -and [IO.Path]::GetDirectoryName($stage) -eq $root) {
                    [IO.Directory]::Delete($stage, $true)
                }
            }
        }
    } finally {
        $lock.Dispose()
    }

    if (!$env:BALANCE_DATA_DIR) { $env:BALANCE_DATA_DIR = Join-Path $root 'data' }
    $launcher = Join-Path $runtime 'tools/offline_launcher.py'
    if ($mode -eq 'LAN') { $options = @('--lan') + $options }
    & (Join-Path $runtime 'python/python.exe') -I -B -X utf8 $launcher @options
    exit $LASTEXITCODE
} catch {
    [Console]::Error.WriteLine($_.Exception.Message)
    exit 2
}
