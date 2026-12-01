@echo off
if /I "%~1"=="__run_backend" goto run_backend
if /I "%~1"=="__run_frontend" goto run_frontend
chcp 65001 >nul 2>nul
setlocal EnableExtensions
set "AI1_LAUNCHER_PATH=%~f0"
set "AI1_PROJECT_ROOT=%~dp0"
set "AI1_ARG1=%~1"
set "AI1_ARG2=%~2"
set "AI1_ARG3=%~3"
set "AI1_ARG4=%~4"
powershell.exe -NoProfile -ExecutionPolicy Bypass -Command "$c=[IO.File]::ReadAllText($env:AI1_LAUNCHER_PATH,[Text.Encoding]::UTF8);$m='#__AI1_'+'PS_BODY__';$i=$c.IndexOf($m);if($i -lt 0){exit 1};&([ScriptBlock]::Create($c.Substring($i+$m.Length)))"
set "AI1_EXIT=%ERRORLEVEL%"
endlocal & exit /b %AI1_EXIT%

:run_backend
chcp 65001 >nul 2>nul
title AI-1 Backend Service
set "AI1_LAUNCHER_MARKER=%~2"
set "PYTHONUTF8=1"
call :resolve_python
cd /D "%~dp0backend" || exit /b 1
"%PROJECT_PYTHON%" main.py
set "SVC_EXIT=%ERRORLEVEL%"
if /I "%SERVICE_WINDOW_STYLE%"=="Normal" if not "%SVC_EXIT%"=="0" (
    echo.
    echo [ERROR] Backend exited with code %SVC_EXIT%. Waiting 20s for inspection...
    timeout /t 20 >nul
)
exit /b %SVC_EXIT%

:run_frontend
chcp 65001 >nul 2>nul
title AI-1 Frontend Service
set "AI1_LAUNCHER_MARKER=%~2"
set "PYTHONUTF8=1"
call :resolve_python
cd /D "%~dp0backend" || exit /b 1
"%PROJECT_PYTHON%" frontend_server.py
set "SVC_EXIT=%ERRORLEVEL%"
if /I "%SERVICE_WINDOW_STYLE%"=="Normal" if not "%SVC_EXIT%"=="0" (
    echo.
    echo [ERROR] Frontend exited with code %SVC_EXIT%. Waiting 20s for inspection...
    timeout /t 20 >nul
)
exit /b %SVC_EXIT%

:resolve_python
if exist "%~dp0localinstall\runtime\python\python.exe" (
    set "PROJECT_PYTHON=%~dp0localinstall\runtime\python\python.exe"
) else if exist "%~dp0.venv\Scripts\python.exe" (
    set "PROJECT_PYTHON=%~dp0.venv\Scripts\python.exe"
) else (
    set "PROJECT_PYTHON=python.exe"
)
exit /b 0
#__AI1_PS_BODY__
$ErrorActionPreference = 'Continue'
$utf8NoBom = New-Object System.Text.UTF8Encoding($false)
try {
    [Console]::InputEncoding = $utf8NoBom
    [Console]::OutputEncoding = $utf8NoBom
} catch {}
$OutputEncoding = $utf8NoBom

$script:ProjectRoot = [IO.Path]::GetFullPath($env:AI1_PROJECT_ROOT).TrimEnd('\')
$script:LauncherPath = $env:AI1_LAUNCHER_PATH

# 优先使用项目便携 Node / Python 运行时
$portableNodeDir = Join-Path $script:ProjectRoot 'localinstall\runtime\node'
if (Test-Path (Join-Path $portableNodeDir 'node.exe')) {
    $env:PATH = "$portableNodeDir;$env:PATH"
}
$portablePy = Join-Path $script:ProjectRoot 'localinstall\runtime\python\python.exe'
$venvPy = Join-Path $script:ProjectRoot '.venv\Scripts\python.exe'
if (Test-Path $portablePy) {
    $script:ProjectPython = $portablePy
} elseif (Test-Path $venvPy) {
    $script:ProjectPython = $venvPy
} else {
    $script:ProjectPython = 'python.exe'
}

$script:ServiceWindowStyle = 'Hidden'
$script:BackendPort = '8005'
$script:FrontendPort = '8000'
$script:LogDirPath = Join-Path $script:ProjectRoot 'outputs\logs'

function Load-Config {
    $script:BackendPort = '8005'
    $script:FrontendPort = '8000'
    $logRaw = 'outputs\logs'
    $envFile = Join-Path $script:ProjectRoot '.env'
    if (Test-Path $envFile) {
        foreach ($rawLine in [IO.File]::ReadAllLines($envFile, [Text.Encoding]::UTF8)) {
            $line = $rawLine.Trim()
            if (-not $line -or $line.StartsWith('#')) { continue }
            $eq = $line.IndexOf('=')
            if ($eq -lt 1) { continue }
            $k = $line.Substring(0, $eq).Trim()
            $v = $line.Substring($eq + 1).Trim().Trim('"').Trim("'")
            if ($k -ieq 'BACKEND_PORT' -and $v) { $script:BackendPort = $v }
            elseif ($k -ieq 'FRONTEND_PORT' -and $v) { $script:FrontendPort = $v }
            elseif ($k -ieq 'LOG_DIR' -and $v) { $logRaw = $v }
        }
    }
    if ($env:BACKEND_PORT) { $script:BackendPort = $env:BACKEND_PORT.Trim() }
    if ($env:FRONTEND_PORT) { $script:FrontendPort = $env:FRONTEND_PORT.Trim() }
    if ($env:LOG_DIR) { $logRaw = $env:LOG_DIR.Trim() }
    $logNorm = $logRaw.Replace('/', '\').Trim()
    if ([IO.Path]::IsPathRooted($logNorm)) {
        $script:LogDirPath = [IO.Path]::GetFullPath($logNorm)
    } else {
        $script:LogDirPath = [IO.Path]::GetFullPath((Join-Path $script:ProjectRoot $logNorm))
    }
}

function Init-Runtime {
    $normalized = $script:ProjectRoot.ToLowerInvariant()
    $sha = [Security.Cryptography.SHA256]::Create()
    try {
        $hashBytes = $sha.ComputeHash([Text.Encoding]::UTF8.GetBytes($normalized))
        $projectKey = ([BitConverter]::ToString($hashBytes).Replace('-', '')).Substring(0, 12)
    } finally {
        $sha.Dispose()
    }
    $script:RuntimeDir = Join-Path $env:TEMP "AI1-project-launcher\$projectKey"
    if (-not (Test-Path $script:RuntimeDir)) {
        New-Item -ItemType Directory -Path $script:RuntimeDir -Force | Out-Null
    }
    $script:BackendPidFile = Join-Path $script:RuntimeDir 'backend.pid'
    $script:FrontendPidFile = Join-Path $script:RuntimeDir 'frontend.pid'
    $script:BackendMarker = "AI1_${projectKey}_BACKEND"
    $script:FrontendMarker = "AI1_${projectKey}_FRONTEND"
}

function Get-OwnedProcess {
    param([string]$PidFile, [string]$Marker)
    if (-not (Test-Path $PidFile)) {
        return @{ Running = $false; Pid = $null }
    }
    $raw = ([IO.File]::ReadAllText($PidFile, [Text.Encoding]::ASCII)).Trim()
    $pidNum = 0
    if (-not [int]::TryParse($raw, [ref]$pidNum)) {
        Remove-Item -LiteralPath $PidFile -Force -ErrorAction SilentlyContinue
        return @{ Running = $false; Pid = $null }
    }
    $proc = Get-CimInstance Win32_Process -Filter ("ProcessId=" + $pidNum) -ErrorAction SilentlyContinue
    if ($null -ne $proc -and $proc.CommandLine -like "*$Marker*") {
        return @{ Running = $true; Pid = $pidNum }
    }
    Remove-Item -LiteralPath $PidFile -Force -ErrorAction SilentlyContinue
    return @{ Running = $false; Pid = $null }
}

function Get-ProcessState {
    $be = Get-OwnedProcess $script:BackendPidFile $script:BackendMarker
    $fe = Get-OwnedProcess $script:FrontendPidFile $script:FrontendMarker
    return @{
        BackendRunning  = $be.Running
        BackendPid      = $be.Pid
        FrontendRunning = $fe.Running
        FrontendPid     = $fe.Pid
    }
}

function Test-PortState {
    param([string]$PortText)
    $val = 0
    if (-not [int]::TryParse($PortText, [ref]$val) -or $val -lt 1 -or $val -gt 65535) {
        return 'invalid'
    }
    $conn = Get-NetTCPConnection -State Listen -LocalPort $val -ErrorAction SilentlyContinue
    if ($conn) { return 'busy' }
    return 'free'
}

function Assert-PortAvailable {
    param([string]$Label, [string]$PortText, [bool]$IsOwnedRunning)
    $state = Test-PortState $PortText
    if ($state -eq 'invalid') {
        Write-Host "[错误] ${Label}端口配置无效: $PortText" -ForegroundColor Red
        return $false
    }
    if ($state -eq 'busy' -and -not $IsOwnedRunning) {
        Write-Host "[错误] ${Label}端口 $PortText 已被其他进程占用。" -ForegroundColor Red
        return $false
    }
    return $true
}

function Test-FrontendRelease {
    Push-Location (Join-Path $script:ProjectRoot 'backend')
    try {
        & $script:ProjectPython -B -c "from frontend_server import create_frontend_app; create_frontend_app()" | Out-Host
        return ($LASTEXITCODE -eq 0)
    } finally {
        Pop-Location
    }
}

function Show-Status {
    $st = Get-ProcessState
    Write-Host "[状态] 项目目录: $($script:ProjectRoot)"
    Write-Host "[状态] Python 解释器: $($script:ProjectPython)"
    if ($st.BackendRunning) {
        Write-Host "[状态] 后端服务: 运行中（PID $($st.BackendPid)，端口 $($script:BackendPort)）" -ForegroundColor Green
    } else {
        $pState = Test-PortState $script:BackendPort
        if ($pState -eq 'busy') {
            Write-Host "[状态] 后端服务: 未由本启动器托管，但端口 $($script:BackendPort) 已被其他进程占用" -ForegroundColor Yellow
        } else {
            Write-Host "[状态] 后端服务: 未运行（端口 $($script:BackendPort) 空闲）"
        }
    }
    if ($st.FrontendRunning) {
        Write-Host "[状态] 前端服务: 运行中（PID $($st.FrontendPid)，端口 $($script:FrontendPort)）" -ForegroundColor Green
    } else {
        $pState = Test-PortState $script:FrontendPort
        if ($pState -eq 'busy') {
            Write-Host "[状态] 前端服务: 未由本启动器托管，但端口 $($script:FrontendPort) 已被其他进程占用" -ForegroundColor Yellow
        } else {
            Write-Host "[状态] 前端服务: 未运行（端口 $($script:FrontendPort) 空闲）"
        }
    }
    Write-Host "[状态] 日志目录: $($script:LogDirPath)"
    return 0
}

function Invoke-CheckAll {
    $waitScript = Join-Path $script:ProjectRoot 'wait-service.ps1'
    if (-not (Test-Path $waitScript)) {
        Write-Host '[错误] 缺少启动检测脚本 wait-service.ps1，请检查发布目录完整性。' -ForegroundColor Red
        return 1
    }
    $st = Get-ProcessState
    if ($script:BackendPort -eq $script:FrontendPort) {
        Write-Host "[错误] BACKEND_PORT 与 FRONTEND_PORT 不能相同（当前均为 $($script:BackendPort)）。" -ForegroundColor Red
        return 1
    }
    if (-not (Assert-PortAvailable '后端' $script:BackendPort $st.BackendRunning)) { return 1 }
    if (-not (Assert-PortAvailable '前端' $script:FrontendPort $st.FrontendRunning)) { return 1 }

    Write-Host '[预检] 正在检查前端构建产物（frontend\dist）...'
    if (-not (Test-FrontendRelease)) {
        Write-Host '[错误] 前端构建产物校验失败，请先执行“完全重新构建前端”（选项 7 或 --rebuild-frontend）。' -ForegroundColor Red
        return 1
    }

    Write-Host '[预检] 正在检查后端依赖导入与数据库结构版本...'
    Push-Location (Join-Path $script:ProjectRoot 'backend')
    try {
        $pyCheck = 'import fastapi,sqlalchemy,alembic,psycopg,uvicorn,docx,openpyxl,xlrd,pdfplumber,pymupdf,reportlab,bs4,httpx,chardet,openai,olefile,pythoncom,win32com.client,win32api,win32event,win32job,win32process; assert callable(win32job.AssignProcessToJobObject); assert callable(win32event.CreateMutex); import main; from db.schema import require_current_schema; require_current_schema(main.engine)'
        & $script:ProjectPython -B -c $pyCheck | Out-Host
        $code = $LASTEXITCODE
    } finally {
        Pop-Location
    }
    if ($code -ne 0) {
        Write-Host '[错误] 后端预检未通过，请检查上方报错信息（常见原因：数据库未启动/未升级，可尝试选项 11）。' -ForegroundColor Red
        return 1
    }
    Write-Host '[预检] 全部检查项通过。' -ForegroundColor Green
    return 0
}

function Get-NpmCommand {
    $cmd = Get-Command 'npm.cmd' -ErrorAction SilentlyContinue
    if (-not $cmd) {
        Write-Host '[错误] 未在 PATH 中找到 npm.cmd，请确认已安装 Node.js 或已放置 localinstall\runtime\node。' -ForegroundColor Red
        return $null
    }
    return $cmd.Source
}

function Stop-OwnedService {
    param([string]$Label, [string]$PidFile, [string]$Marker)
    $info = Get-OwnedProcess $PidFile $Marker
    if (-not $info.Running) {
        Write-Host "[$Label] 当前未由本启动器运行。"
        return $true
    }
    & taskkill.exe /PID $info.Pid /T /F *> $null
    if ($LASTEXITCODE -ne 0) {
        Write-Host "[警告] 停止${Label}进程 $($info.Pid) 失败。" -ForegroundColor Yellow
        return $false
    }
    Remove-Item -LiteralPath $PidFile -Force -ErrorAction SilentlyContinue
    Write-Host "[$Label] 已停止（PID $($info.Pid)）。"
    return $true
}

function Invoke-StopAll {
    $ok = $true
    if (-not (Stop-OwnedService '前端' $script:FrontendPidFile $script:FrontendMarker)) { $ok = $false }
    if (-not (Stop-OwnedService '后端' $script:BackendPidFile $script:BackendMarker)) { $ok = $false }
    if (-not $ok) { return 1 }
    Write-Host '[结果] 服务已停止。' -ForegroundColor Green
    return 0
}

function Start-OwnedService {
    param([string]$Mode, [string]$Marker, [string]$PidFile, [string]$WorkDir)
    $env:SERVICE_WINDOW_STYLE = $script:ServiceWindowStyle
    $argStr = '/d /c ""{0}" {1} "{2}""' -f $script:LauncherPath, $Mode, $Marker
    try {
        $proc = Start-Process -FilePath $env:ComSpec -ArgumentList $argStr -WorkingDirectory $WorkDir -WindowStyle $script:ServiceWindowStyle -PassThru
        [IO.File]::WriteAllText($PidFile, [string]$proc.Id, [Text.Encoding]::ASCII)
        return $true
    } catch {
        Write-Host "[错误] 启动进程异常: $($_.Exception.Message)" -ForegroundColor Red
        return $false
    }
}

function Wait-HttpReady {
    param([string]$PortText, [int]$TimeoutSeconds, [string]$PidFile, [bool]$IsFrontend = $false)
    $waitScript = Join-Path $script:ProjectRoot 'wait-service.ps1'
    if ($IsFrontend) {
        & $waitScript -Port ([int]$PortText) -TimeoutSeconds $TimeoutSeconds -PidFile $PidFile -Frontend | Out-Host
    } else {
        & $waitScript -Port ([int]$PortText) -TimeoutSeconds $TimeoutSeconds -PidFile $PidFile | Out-Host
    }
    return ($LASTEXITCODE -eq 0)
}

function Show-LatestLog {
    param([int]$Lines = 50)
    if (-not (Test-Path $script:LogDirPath)) {
        Write-Host "[日志] 日志目录不存在: $($script:LogDirPath)"
        return 0
    }
    $files = Get-ChildItem -LiteralPath $script:LogDirPath -File -Filter 'review-*.log' -ErrorAction SilentlyContinue |
        Where-Object { $_.Length -gt 0 } |
        Sort-Object LastWriteTime -Descending
    if (-not $files) {
        Write-Host '[日志] 暂未找到非空的后端日志文件。'
        return 0
    }
    $latest = $files[0]
    Write-Host "[日志] 文件: $($latest.FullName)" -ForegroundColor Cyan
    Write-Host '----------------------------------------------------'
    Get-Content -LiteralPath $latest.FullName -Encoding UTF8 -Tail $Lines | Out-Host
    return 0
}

function Invoke-StartAll {
    param([bool]$AlreadyChecked = $false)
    $backendStarted = $false
    $frontendStarted = $false
    $st = Get-ProcessState
    if (-not $AlreadyChecked -and (-not ($st.BackendRunning -and $st.FrontendRunning))) {
        if ((Invoke-CheckAll) -ne 0) { return 1 }
    }

    $backendDir = Join-Path $script:ProjectRoot 'backend'
    if (-not $st.BackendRunning) {
        Write-Host '[后端] 正在启动单协调器 API 服务（由协调器托管审核子进程，请勿增加 workers）。'
        Write-Host '[后端] BACKEND_RELOAD 默认为 false，生产环境 .env 请保持关闭。'
        Write-Host "[日志] 后端与工作进程日志目录: $($script:LogDirPath)"
        if (-not (Start-OwnedService '__run_backend' $script:BackendMarker $script:BackendPidFile $backendDir)) {
            Write-Host '[错误] 启动后端进程失败。' -ForegroundColor Red
            return (Handle-StartupFailed $backendStarted $frontendStarted)
        }
        $backendStarted = $true
    } else {
        Write-Host "[后端] 已在运行中（PID $($st.BackendPid)），跳过重复启动。"
    }

    Write-Host "[后端] 正在等待端口 $($script:BackendPort) HTTP 就绪检查..."
    if (-not (Wait-HttpReady $script:BackendPort 90 $script:BackendPidFile $false)) {
        Write-Host '[错误] 后端进程提前退出或 HTTP 就绪检查超时。' -ForegroundColor Red
        return (Handle-StartupFailed $backendStarted $frontendStarted)
    }

    if (-not $st.FrontendRunning) {
        Write-Host '[前端] 正在启动前端静态与 /api 反向代理服务...'
        if (-not (Start-OwnedService '__run_frontend' $script:FrontendMarker $script:FrontendPidFile $backendDir)) {
            Write-Host '[错误] 启动前端进程失败。' -ForegroundColor Red
            return (Handle-StartupFailed $backendStarted $frontendStarted)
        }
        $frontendStarted = $true
    } else {
        Write-Host "[前端] 已在运行中（PID $($st.FrontendPid)），跳过重复启动。"
    }

    Write-Host "[前端] 正在等待端口 $($script:FrontendPort) 页面及代理接口就绪..."
    if (-not (Wait-HttpReady $script:FrontendPort 30 $script:FrontendPidFile $true)) {
        Write-Host '[错误] 前端进程提前退出或 HTTP 就绪检查超时。' -ForegroundColor Red
        return (Handle-StartupFailed $backendStarted $frontendStarted)
    }

    Write-Host "[结果] 项目启动成功: http://127.0.0.1:$($script:FrontendPort)" -ForegroundColor Green
    return 0
}

function Handle-StartupFailed {
    param([bool]$BackendStarted, [bool]$FrontendStarted)
    if ($FrontendStarted) { [void](Stop-OwnedService '前端' $script:FrontendPidFile $script:FrontendMarker) }
    if ($BackendStarted) { [void](Stop-OwnedService '后端' $script:BackendPidFile $script:BackendMarker) }
    Write-Host ''
    Write-Host '[诊断] 最近后端日志摘要（最后 20 行）：' -ForegroundColor Yellow
    [void](Show-LatestLog 20)
    Write-Host ''
    Write-Host '[结果] 项目未能完整启动，请查看上方日志或切换至“前台诊断窗口”（选项 10 / --foreground）排查。' -ForegroundColor Red
    return 1
}

function Invoke-RestartAll {
    if ((Invoke-CheckAll) -ne 0) { return 1 }
    if ((Invoke-StopAll) -ne 0) { return 1 }
    return (Invoke-StartAll $true)
}

function Invoke-RestartFrontend {
    $st = Get-ProcessState
    if (-not $st.BackendRunning) {
        Write-Host '[提示] 检测到后端服务当前未运行，将执行完整项目启动（后端 + 前端）...' -ForegroundColor Yellow
        return (Invoke-StartAll $false)
    }
    if (-not (Test-FrontendRelease)) {
        Write-Host '[错误] 前端构建产物校验失败，无法重启前端。' -ForegroundColor Red
        return 1
    }
    if (-not (Stop-OwnedService '前端' $script:FrontendPidFile $script:FrontendMarker)) { return 1 }
    if (-not (Assert-PortAvailable '前端' $script:FrontendPort $false)) { return 1 }
    Write-Host '[前端] 正在启动前端静态资源与 /api 反向代理服务...'
    $backendDir = Join-Path $script:ProjectRoot 'backend'
    if (-not (Start-OwnedService '__run_frontend' $script:FrontendMarker $script:FrontendPidFile $backendDir)) {
        return 1
    }
    Write-Host "[前端] 正在等待端口 $($script:FrontendPort) 页面及代理接口就绪..."
    if (-not (Wait-HttpReady $script:FrontendPort 30 $script:FrontendPidFile $true)) {
        [void](Stop-OwnedService '前端' $script:FrontendPidFile $script:FrontendMarker)
        Write-Host '[错误] 前端进程已退出或 HTTP 健康检查失败。' -ForegroundColor Red
        return 1
    }
    Write-Host "[结果] 前端服务重启成功: http://127.0.0.1:$($script:FrontendPort)" -ForegroundColor Green
    return 0
}

function Invoke-BuildFrontend {
    $st = Get-ProcessState
    if ($st.FrontendRunning) {
        Write-Host '[错误] 前端服务当前正在运行，请先停止前端，或改用“完全重新构建前端并启动/重启服务”（选项 8 / --rebuild-start）。' -ForegroundColor Red
        return 1
    }
    $npm = Get-NpmCommand
    if (-not $npm) { return 1 }
    $frontendDir = Join-Path $script:ProjectRoot 'frontend'
    if (-not (Test-Path (Join-Path $frontendDir 'node_modules'))) {
        Write-Host '[错误] 缺少前端依赖目录 frontend\node_modules，请先安装依赖或使用选项 7 / 9。' -ForegroundColor Red
        return 1
    }
    Write-Host '[构建] 正在执行前端快速构建（npm run build）...'
    Push-Location $frontendDir
    try {
        & $npm run build | Out-Host
        $code = $LASTEXITCODE
    } finally {
        Pop-Location
    }
    if ($code -ne 0) {
        Write-Host '[错误] 前端构建失败，请检查上方编译日志。' -ForegroundColor Red
        return 1
    }
    Write-Host '[构建] 正在校验前端产物完整性...'
    if (-not (Test-FrontendRelease)) {
        Write-Host '[错误] 前端产物校验未通过。' -ForegroundColor Red
        return 1
    }
    Write-Host '[结果] 前端快速构建并校验完成。' -ForegroundColor Green
    return 0
}

function Invoke-RebuildFrontend {
    $npm = Get-NpmCommand
    if (-not $npm) { return 1 }
    $st = Get-ProcessState
    if ($st.FrontendRunning) {
        Write-Host '[构建] 检测到前端服务正在运行，正在先停止前端服务...'
        if (-not (Stop-OwnedService '前端' $script:FrontendPidFile $script:FrontendMarker)) { return 1 }
    }
    $frontendDir = Join-Path $script:ProjectRoot 'frontend'
    $distDir = Join-Path $frontendDir 'dist'
    $viteCache = Join-Path $frontendDir 'node_modules\.vite'

    Write-Host '[构建] 正在清理旧的前端产物与 Vite 缓存...'
    if (Test-Path $distDir) {
        Remove-Item -LiteralPath $distDir -Recurse -Force -ErrorAction SilentlyContinue
        if (Test-Path $distDir) {
            Write-Host '[错误] 清理 frontend\dist 失败，可能有进程占用文件，请检查后重试。' -ForegroundColor Red
            return 1
        }
    }
    if (Test-Path $viteCache) {
        Remove-Item -LiteralPath $viteCache -Recurse -Force -ErrorAction SilentlyContinue
    }
    if (-not (Test-Path (Join-Path $frontendDir 'node_modules'))) {
        Write-Host '[构建] 未检测到 frontend\node_modules，正在自动执行 npm ci 安装依赖...'
        Push-Location $frontendDir
        try {
            & $npm ci | Out-Host
            $ciCode = $LASTEXITCODE
        } finally {
            Pop-Location
        }
        if ($ciCode -ne 0) {
            Write-Host '[错误] npm ci 安装前端依赖失败。' -ForegroundColor Red
            return 1
        }
    }

    Write-Host '[构建] 正在全新构建前端（npm run build）...'
    Push-Location $frontendDir
    try {
        & $npm run build | Out-Host
        $buildCode = $LASTEXITCODE
    } finally {
        Pop-Location
    }
    if ($buildCode -ne 0) {
        Write-Host '[错误] 前端构建失败，请检查上方编译日志。' -ForegroundColor Red
        return 1
    }
    Write-Host '[构建] 正在校验前端产物完整性...'
    if (-not (Test-FrontendRelease)) {
        Write-Host '[错误] 前端产物校验未通过。' -ForegroundColor Red
        return 1
    }
    Write-Host '[结果] 前端已完全重新构建并通过校验。' -ForegroundColor Green
    return 0
}

function Invoke-CleanInstallBuildFrontend {
    param([bool]$Interactive = $false)
    if ($Interactive) {
        Write-Host '[警告] 本操作将删除 frontend\node_modules 与 frontend\dist，并联网重新执行 npm ci 与构建。' -ForegroundColor Yellow
        $ans = Read-Host '确认继续？输入 Y 确认，其他键取消'
        if ($ans -ine 'Y') {
            Write-Host '[取消] 已取消彻底重装依赖。'
            return 0
        }
    }
    $npm = Get-NpmCommand
    if (-not $npm) { return 1 }
    $st = Get-ProcessState
    if ($st.FrontendRunning) {
        Write-Host '[构建] 正在先停止前端服务...'
        if (-not (Stop-OwnedService '前端' $script:FrontendPidFile $script:FrontendMarker)) { return 1 }
    }
    $frontendDir = Join-Path $script:ProjectRoot 'frontend'
    $distDir = Join-Path $frontendDir 'dist'
    $nodeMods = Join-Path $frontendDir 'node_modules'

    if (Test-Path $distDir) {
        Write-Host '[构建] 正在删除 frontend\dist...'
        Remove-Item -LiteralPath $distDir -Recurse -Force -ErrorAction SilentlyContinue
    }
    if (Test-Path $nodeMods) {
        Write-Host '[构建] 正在删除 frontend\node_modules（文件较多，请稍候）...'
        Remove-Item -LiteralPath $nodeMods -Recurse -Force -ErrorAction SilentlyContinue
        if (Test-Path $nodeMods) {
            Write-Host '[错误] 删除 frontend\node_modules 失败，请关闭占用该目录的编辑器或进程后重试。' -ForegroundColor Red
            return 1
        }
    }
    Write-Host '[构建] 正在执行 npm ci 安装锁定版本依赖...'
    Push-Location $frontendDir
    try {
        & $npm ci | Out-Host
        $ciCode = $LASTEXITCODE
    } finally {
        Pop-Location
    }
    if ($ciCode -ne 0) {
        Write-Host '[错误] npm ci 执行失败，请检查网络或镜像源配置。' -ForegroundColor Red
        return 1
    }
    Write-Host '[构建] 正在执行 npm run build...'
    Push-Location $frontendDir
    try {
        & $npm run build | Out-Host
        $buildCode = $LASTEXITCODE
    } finally {
        Pop-Location
    }
    if ($buildCode -ne 0) {
        Write-Host '[错误] 前端构建失败。' -ForegroundColor Red
        return 1
    }
    if (-not (Test-FrontendRelease)) {
        Write-Host '[错误] 前端产物校验未通过。' -ForegroundColor Red
        return 1
    }
    Write-Host '[结果] 前端依赖重装与完全重新构建已完成。' -ForegroundColor Green
    return 0
}

function Invoke-RebuildAndStart {
    Write-Host '[流程] 步骤 1/3：停止正在运行的托管服务...' -ForegroundColor Cyan
    if ((Invoke-StopAll) -ne 0) { return 1 }
    Write-Host ''
    Write-Host '[流程] 步骤 2/3：完全重新构建前端...' -ForegroundColor Cyan
    if ((Invoke-RebuildFrontend) -ne 0) { return 1 }
    Write-Host ''
    Write-Host '[流程] 步骤 3/3：执行环境预检并启动前后端服务...' -ForegroundColor Cyan
    if ((Invoke-CheckAll) -ne 0) { return 1 }
    return (Invoke-StartAll $true)
}

function Invoke-UpgradeDb {
    param([bool]$Interactive = $false)
    $st = Get-ProcessState
    if ($st.BackendRunning) {
        Write-Host '[错误] 检测到后端服务正在运行，升级数据库结构前请先停止项目（选项 2 / --stop）。' -ForegroundColor Red
        return 1
    }
    if ($Interactive) {
        Write-Host '[提示] 建议在升级 PostgreSQL 结构前先完成 pg_dump 备份。' -ForegroundColor Yellow
        $ans = Read-Host '确认执行数据库升级（manage_database.py upgrade）？输入 Y 确认，其他键取消'
        if ($ans -ine 'Y') {
            Write-Host '[取消] 已取消数据库结构升级。'
            return 0
        }
    }
    Write-Host '[数据库] 正在执行 PostgreSQL 结构升级...'
    Push-Location (Join-Path $script:ProjectRoot 'backend')
    try {
        & $script:ProjectPython 'scripts\manage_database.py' 'upgrade' | Out-Host
        $code = $LASTEXITCODE
    } finally {
        Pop-Location
    }
    if ($code -ne 0) {
        Write-Host '[错误] 数据库结构升级失败，请检查上方错误信息。' -ForegroundColor Red
        return 1
    }
    Write-Host '[结果] 数据库结构升级并校验完成。' -ForegroundColor Green
    return 0
}

function Show-Usage {
    param([int]$ExitCode = 0)
    if ($ExitCode -ne 0) {
        Write-Host '[错误] 无效的参数组合。' -ForegroundColor Red
        Write-Host ''
    }
    Write-Host '用法: project.bat [--foreground] [操作参数]'
    Write-Host ''
    Write-Host '可用操作参数（不传参数时打开中文交互菜单）：'
    Write-Host '  --start                  启动项目（复用现有 frontend\dist）'
    Write-Host '  --stop                   停止项目'
    Write-Host '  --restart                重启项目（预检 + 停止 + 启动）'
    Write-Host '  --restart-frontend       仅重启前端服务'
    Write-Host '  --check                  执行环境与数据库预检'
    Write-Host '  --status                 查看当前前后端运行状态'
    Write-Host '  --build-frontend         快速构建前端（npm run build）'
    Write-Host '  --rebuild-frontend       完全重新构建前端（清理 dist/缓存 + 重新构建）'
    Write-Host '  --rebuild-start          完全重新构建前端并启动/重启服务'
    Write-Host '  --clean-install-frontend 彻底删除 node_modules/dist 后 npm ci 并构建'
    Write-Host '  --upgrade-db             执行 PostgreSQL 数据库结构升级'
    Write-Host '  --foreground             显示前后端控制台窗口（可与上述任意启动/重启参数组合使用）'
    Write-Host '  --help                   显示本帮助信息'
    exit $ExitCode
}

function Pause-Menu {
    if (-not [Console]::IsInputRedirected) {
        Write-Host ''
        Write-Host '按回车键返回主菜单...' -ForegroundColor DarkGray
        [void][Console]::ReadLine()
    }
}

function Run-Menu {
    while ($true) {
        $st = Get-ProcessState
        $beText = if ($st.BackendRunning) { "运行中（PID $($st.BackendPid)）" } else { '未运行' }
        $feText = if ($st.FrontendRunning) { "运行中（PID $($st.FrontendPid)）" } else { '未运行' }
        $winText = if ($script:ServiceWindowStyle -eq 'Normal') { '前台诊断窗口' } else { '后台隐藏窗口' }

        if (-not [Console]::IsOutputRedirected) { Clear-Host }
        Write-Host '====================================================' -ForegroundColor Cyan
        Write-Host '         交维材料 AI 审核系统 · 服务管理器' -ForegroundColor Cyan
        Write-Host '====================================================' -ForegroundColor Cyan
        Write-Host ("  后端服务: {0,-18} 端口: {1}" -f $beText, $script:BackendPort)
        Write-Host ("  前端服务: {0,-18} 端口: {1}" -f $feText, $script:FrontendPort)
        Write-Host ("  窗口模式: {0}" -f $winText)
        Write-Host ("  访问地址: http://127.0.0.1:{0}" -f $script:FrontendPort)
        Write-Host '----------------------------------------------------'
        Write-Host '  【服务启停】' -ForegroundColor Yellow
        Write-Host '    1. 启动项目（复用现有 frontend\dist）'
        Write-Host '    2. 停止项目'
        Write-Host '    3. 重启项目（预检 + 停止 + 启动）'
        Write-Host '    4. 仅重启前端服务'
        Write-Host '    5. 服务状态与环境预检'
        Write-Host ''
        Write-Host '  【前端构建】' -ForegroundColor Yellow
        Write-Host '    6. 快速构建前端（直接执行 npm run build）'
        Write-Host '    7. 完全重新构建前端（清理 dist 与缓存后重建）'
        Write-Host '    8. 完全重新构建前端并启动/重启服务'
        Write-Host '    9. 彻底重装依赖并完全构建前端（清理 node_modules + npm ci + build）'
        Write-Host ''
        Write-Host '  【诊断与维护】' -ForegroundColor Yellow
        Write-Host '   10. 切换前台/后台窗口模式（排查报错推荐前台）'
        Write-Host '   11. 执行数据库结构升级（PostgreSQL 迁移）'
        Write-Host '   12. 查看最新后端日志（尾部 50 行）'
        Write-Host ''
        Write-Host '    0. 退出'
        Write-Host '====================================================' -ForegroundColor Cyan
        Write-Host ''

        if ([Console]::IsInputRedirected) {
            Write-Host -NoNewline '请输入选项序号并按回车 [0-12]: '
            $choice = [Console]::ReadLine()
            if ($null -eq $choice) { return 0 }
        } else {
            $choice = Read-Host '请输入选项序号并按回车 [0-12]'
        }
        $choice = $choice.Trim()

        switch ($choice) {
            '0'  { return 0 }
            '1'  { Write-Host ''; [void](Invoke-StartAll $false); Pause-Menu }
            '2'  { Write-Host ''; [void](Invoke-StopAll); Pause-Menu }
            '3'  { Write-Host ''; [void](Invoke-RestartAll); Pause-Menu }
            '4'  { Write-Host ''; [void](Invoke-RestartFrontend); Pause-Menu }
            '5'  { Write-Host ''; [void](Show-Status); Write-Host ''; [void](Invoke-CheckAll); Pause-Menu }
            '6'  { Write-Host ''; [void](Invoke-BuildFrontend); Pause-Menu }
            '7'  { Write-Host ''; [void](Invoke-RebuildFrontend); Pause-Menu }
            '8'  { Write-Host ''; [void](Invoke-RebuildAndStart); Pause-Menu }
            '9'  { Write-Host ''; [void](Invoke-CleanInstallBuildFrontend $true); Pause-Menu }
            '10' {
                if ($script:ServiceWindowStyle -eq 'Normal') { $script:ServiceWindowStyle = 'Hidden' }
                else { $script:ServiceWindowStyle = 'Normal' }
            }
            '11' { Write-Host ''; [void](Invoke-UpgradeDb $true); Pause-Menu }
            '12' { Write-Host ''; [void](Show-LatestLog 50); Pause-Menu }
            default {
                Write-Host "[提示] 无效选项“$choice”，请输入 0 到 12 之间的数字。" -ForegroundColor Yellow
                Start-Sleep -Seconds 1
            }
        }
    }
}

# ===== 入口参数解析 =====
$rawArgs = @($env:AI1_ARG1, $env:AI1_ARG2, $env:AI1_ARG3, $env:AI1_ARG4) | Where-Object { $_ -ne '' -and $null -ne $_ }
$validActions = @(
    'start', 'stop', 'restart', 'restart-frontend', 'check', 'status',
    'build-frontend', 'rebuild-frontend', 'rebuild-start', 'clean-install-frontend', 'upgrade-db'
)
$action = 'menu'
$actionSet = $false

foreach ($arg in $rawArgs) {
    if ($arg -ieq '--help' -or $arg -ieq '-h') { Show-Usage 0 }
    if ($arg -ieq '--foreground') {
        $script:ServiceWindowStyle = 'Normal'
        continue
    }
    if ($arg.StartsWith('--')) {
        $name = $arg.Substring(2).ToLowerInvariant()
        if ($validActions -contains $name -and -not $actionSet) {
            $action = $name
            $actionSet = $true
            continue
        }
    }
    Show-Usage 1
}

Load-Config
try {
    Init-Runtime
} catch {
    Write-Host "[错误] 无法初始化启动器运行时目录: $($_.Exception.Message)" -ForegroundColor Red
    exit 1
}

switch ($action) {
    'start'                  { exit (Invoke-StartAll $false) }
    'stop'                   { exit (Invoke-StopAll) }
    'restart'                { exit (Invoke-RestartAll) }
    'restart-frontend'       { exit (Invoke-RestartFrontend) }
    'check'                  { exit (Invoke-CheckAll) }
    'status'                 { exit (Show-Status) }
    'build-frontend'         { exit (Invoke-BuildFrontend) }
    'rebuild-frontend'       { exit (Invoke-RebuildFrontend) }
    'rebuild-start'          { exit (Invoke-RebuildAndStart) }
    'clean-install-frontend' { exit (Invoke-CleanInstallBuildFrontend $false) }
    'upgrade-db'             { exit (Invoke-UpgradeDb $false) }
    default                  { exit (Run-Menu) }
}
