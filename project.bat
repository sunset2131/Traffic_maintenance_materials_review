@echo off
setlocal EnableExtensions EnableDelayedExpansion
set "PROJECT_ROOT=%~dp0"
set "LAUNCHER_PATH=%~f0"
if exist "%PROJECT_ROOT%localinstall\runtime\node\node.exe" (
    set "PATH=%PROJECT_ROOT%localinstall\runtime\node;%PATH%"
)
if exist "%PROJECT_ROOT%localinstall\runtime\python\python.exe" (
    set "PROJECT_PYTHON=%PROJECT_ROOT%localinstall\runtime\python\python.exe"
) else if exist "%PROJECT_ROOT%.venv\Scripts\python.exe" (
    set "PROJECT_PYTHON=%PROJECT_ROOT%.venv\Scripts\python.exe"
) else (
    set "PROJECT_PYTHON=python.exe"
)

if /I "%~1"=="__run_backend" goto run_backend
if /I "%~1"=="__run_frontend" goto run_frontend

set "SERVICE_WINDOW_STYLE=Hidden"
if /I "%~1"=="--help" goto usage
if /I "%~1"=="--foreground" (
    set "SERVICE_WINDOW_STYLE=Normal"
) else if not "%~1"=="" (
    echo [ERROR] Unknown argument: %~1
    goto usage_error
)
if not "%~2"=="" goto usage_error

call :load_config
call :init_runtime
if errorlevel 1 (
    echo [ERROR] Failed to initialize the launcher runtime directory.
    pause
    exit /b 1
)

:menu
cls
echo ========================================
echo             AI-1 Project Manager
echo ========================================
echo.
echo   1. Start project
echo   2. Stop project
echo   3. Restart project
echo   4. Exit
echo.
echo   Service windows: %SERVICE_WINDOW_STYLE%
echo   Use project.bat --foreground to show service windows.
echo.
choice /C 1234 /N /M "Select [1-4]: "

if errorlevel 4 goto end
if errorlevel 3 goto menu_restart
if errorlevel 2 goto menu_stop
if errorlevel 1 goto menu_start
goto menu

:menu_start
echo.
call :start_all
echo.
pause
goto menu

:menu_stop
echo.
call :stop_all
echo.
pause
goto menu

:menu_restart
echo.
call :stop_all
echo.
call :start_all
echo.
pause
goto menu

:start_all
set "START_FAILED=0"

call :is_owned_process "%BACKEND_PID_FILE%" "%BACKEND_MARKER%"
set "BACKEND_RUNNING=!OWNED_PROCESS!"
call :is_owned_process "%FRONTEND_PID_FILE%" "%FRONTEND_MARKER%"
set "FRONTEND_RUNNING=!OWNED_PROCESS!"

if "!BACKEND_RUNNING!"=="1" echo [Backend] Already running under this launcher.
if "!FRONTEND_RUNNING!"=="1" echo [Frontend] Already running under this launcher.

if "!BACKEND_RUNNING!"=="0" (
    "%PROJECT_PYTHON%" --version >nul 2>nul
    if errorlevel 1 (
        echo [ERROR] Python was not found in PATH.
        set "START_FAILED=1"
    )
    if "!START_FAILED!"=="0" (
        "%PROJECT_PYTHON%" -B -c "import fastapi,sqlalchemy,alembic,psycopg,uvicorn,docx,openpyxl,xlrd,pdfplumber,pymupdf,reportlab,bs4,httpx,chardet,openai,olefile,pythoncom,win32com.client,win32api,win32event,win32job,win32process; assert callable(win32job.AssignProcessToJobObject); assert callable(win32event.CreateMutex)" >nul 2>nul
        if errorlevel 1 (
            echo [ERROR] Python dependencies are incomplete, including pywin32 Office COM, Job Object and Mutex support.
            echo [ERROR] Do not run -m pip in localinstall\runtime\python; it is an embeddable runtime without pip.
            echo [ERROR] Run localinstall\export-dependencies.bat on an internet-connected Windows x64 machine,
            echo [ERROR] then copy the regenerated localinstall directory to this machine.
            set "START_FAILED=1"
        )
    )
    if not exist "%PROJECT_ROOT%backend\main.py" (
        echo [ERROR] backend\main.py was not found.
        set "START_FAILED=1"
    )
    call :port_in_use "%BACKEND_PORT%"
    if "!PORT_CHECK_RESULT!"=="busy" (
        echo [ERROR] Backend port %BACKEND_PORT% is used by another process. It will not be stopped.
        set "START_FAILED=1"
    )
    if "!PORT_CHECK_RESULT!"=="invalid" (
        echo [ERROR] BACKEND_PORT is invalid: %BACKEND_PORT%
        set "START_FAILED=1"
    )
)

if "!FRONTEND_RUNNING!"=="0" (
    where npm.cmd >nul 2>nul
    if errorlevel 1 (
        echo [ERROR] npm was not found in PATH. Install Node.js first.
        set "START_FAILED=1"
    )
    if not exist "%PROJECT_ROOT%frontend\package.json" (
        echo [ERROR] frontend\package.json was not found.
        set "START_FAILED=1"
    )
    if not exist "%PROJECT_ROOT%frontend\node_modules" (
        echo [ERROR] Frontend dependencies are missing. Run npm install in frontend first.
        set "START_FAILED=1"
    )
    call :port_in_use "%FRONTEND_PORT%"
    if "!PORT_CHECK_RESULT!"=="busy" (
        echo [ERROR] Frontend port %FRONTEND_PORT% is used by another process. It will not be stopped.
        set "START_FAILED=1"
    )
    if "!PORT_CHECK_RESULT!"=="invalid" (
        echo [ERROR] FRONTEND_PORT is invalid: %FRONTEND_PORT%
        set "START_FAILED=1"
    )
)

if "!START_FAILED!"=="1" (
    echo [RESULT] Preflight checks failed. Nothing was started.
    exit /b 1
)

if "!FRONTEND_RUNNING!"=="0" (
    echo [Frontend] Building optimized static assets before startup...
    pushd "%PROJECT_ROOT%frontend"
    call npm.cmd run build
    set "FRONTEND_BUILD_RESULT=!errorlevel!"
    popd
    if not "!FRONTEND_BUILD_RESULT!"=="0" (
        echo [ERROR] Frontend build failed. No new services were started.
        exit /b 1
    )
)

if "!BACKEND_RUNNING!"=="0" (
    echo [Backend] Starting one API coordinator with owned review subprocesses. Do not add API workers.
    echo [Backend] BACKEND_RELOAD defaults to false; keep it false in the production .env.
    echo [Logs] Backend and worker logs use LOG_DIR, default outputs\logs.
    call :launch_service "__run_backend" "%BACKEND_MARKER%" "%BACKEND_PID_FILE%" "%PROJECT_ROOT%backend"
    if errorlevel 1 (
        echo [ERROR] Failed to start the backend process.
        set "START_FAILED=1"
    ) else (
        echo [Backend] Start command launched on port %BACKEND_PORT%.
    )
)

if "!START_FAILED!"=="0" (
    echo [Backend] Waiting for port %BACKEND_PORT%...
    call :wait_for_port "%BACKEND_PORT%" "30"
    if errorlevel 1 (
        echo [ERROR] Backend did not become ready within 30 seconds.
        set "START_FAILED=1"
    )
)

if "!FRONTEND_RUNNING!"=="0" if "!START_FAILED!"=="0" (
    call :launch_service "__run_frontend" "%FRONTEND_MARKER%" "%FRONTEND_PID_FILE%" "%PROJECT_ROOT%backend"
    if errorlevel 1 (
        echo [ERROR] Failed to start the frontend process.
        set "START_FAILED=1"
    ) else (
        echo [Frontend] Start command launched on port %FRONTEND_PORT%.
    )
)

if "!START_FAILED!"=="0" (
    echo [Frontend] Waiting for port %FRONTEND_PORT%...
    call :wait_for_port "%FRONTEND_PORT%" "30"
    if errorlevel 1 (
        echo [ERROR] Frontend did not become ready within 30 seconds.
        set "START_FAILED=1"
    )
)

if "!START_FAILED!"=="1" (
    echo [RESULT] The project did not start completely. Review the errors above.
    exit /b 1
)

echo [RESULT] Project started: http://127.0.0.1:%FRONTEND_PORT%
exit /b 0

:stop_all
call :stop_service "Backend" "%BACKEND_PID_FILE%" "%BACKEND_MARKER%"
call :stop_service "Frontend" "%FRONTEND_PID_FILE%" "%FRONTEND_MARKER%"
echo [RESULT] Stop completed. Manual and unrelated processes were not affected.
exit /b 0

:launch_service
set "LAUNCH_MODE=%~1"
set "LAUNCH_MARKER=%~2"
set "PID_FILE=%~3"
set "SERVICE_DIR=%~4"
powershell.exe -NoProfile -ExecutionPolicy Bypass -Command ^
    "$arguments = '/d /c ""{0}" {1} "{2}""' -f $env:LAUNCHER_PATH, $env:LAUNCH_MODE, $env:LAUNCH_MARKER; $process = Start-Process -FilePath $env:ComSpec -ArgumentList $arguments -WorkingDirectory $env:SERVICE_DIR -WindowStyle $env:SERVICE_WINDOW_STYLE -PassThru; [IO.File]::WriteAllText($env:PID_FILE, [string]$process.Id, [Text.Encoding]::ASCII)" >nul 2>nul
if errorlevel 1 exit /b 1
exit /b 0

:stop_service
set "SERVICE_NAME=%~1"
set "SERVICE_PID_FILE=%~2"
set "SERVICE_MARKER=%~3"
call :is_owned_process "%SERVICE_PID_FILE%" "%SERVICE_MARKER%"
if "!OWNED_PROCESS!"=="0" (
    echo [%SERVICE_NAME%] Not running under this launcher.
    exit /b 0
)

taskkill.exe /PID !OWNED_PID! /T /F >nul 2>nul
if errorlevel 1 (
    echo [WARNING] Failed to stop %SERVICE_NAME% process !OWNED_PID!.
    exit /b 1
)
del /Q "%SERVICE_PID_FILE%" >nul 2>nul
echo [%SERVICE_NAME%] Stopped.
exit /b 0

:is_owned_process
set "CHECK_PID_FILE=%~1"
set "CHECK_MARKER=%~2"
set "OWNED_PROCESS=0"
set "OWNED_PID="

if not exist "%CHECK_PID_FILE%" exit /b 0
set /P OWNED_PID=<"%CHECK_PID_FILE%"
if not defined OWNED_PID (
    del /Q "%CHECK_PID_FILE%" >nul 2>nul
    exit /b 0
)

powershell.exe -NoProfile -ExecutionPolicy Bypass -Command ^
    "$value = 0; if (-not [int]::TryParse($env:OWNED_PID, [ref]$value)) { exit 1 }; $process = Get-CimInstance Win32_Process -Filter ('ProcessId=' + $value) -ErrorAction SilentlyContinue; if ($null -ne $process -and $process.CommandLine -like ('*' + $env:CHECK_MARKER + '*')) { exit 0 }; exit 1" >nul 2>nul
if not errorlevel 1 (
    set "OWNED_PROCESS=1"
    exit /b 0
)

del /Q "%CHECK_PID_FILE%" >nul 2>nul
set "OWNED_PID="
exit /b 0

:port_in_use
set "CHECK_PORT=%~1"
set "PORT_CHECK_RESULT=free"
powershell.exe -NoProfile -ExecutionPolicy Bypass -Command ^
    "$value = 0; if (-not [int]::TryParse($env:CHECK_PORT, [ref]$value) -or $value -lt 1 -or $value -gt 65535) { exit 2 }; if (Get-NetTCPConnection -State Listen -LocalPort $value -ErrorAction SilentlyContinue) { exit 0 }; exit 1" >nul 2>nul
set "PORT_CHECK_CODE=!errorlevel!"
if "!PORT_CHECK_CODE!"=="0" set "PORT_CHECK_RESULT=busy"
if "!PORT_CHECK_CODE!"=="2" set "PORT_CHECK_RESULT=invalid"
exit /b 0

:wait_for_port
set "WAIT_PORT=%~1"
set "WAIT_SECONDS=%~2"
powershell.exe -NoProfile -ExecutionPolicy Bypass -Command ^
    "$port = [int]$env:WAIT_PORT; $deadline = (Get-Date).AddSeconds([int]$env:WAIT_SECONDS); do { if (Get-NetTCPConnection -State Listen -LocalPort $port -ErrorAction SilentlyContinue) { exit 0 }; Start-Sleep -Milliseconds 250 } while ((Get-Date) -lt $deadline); exit 1" >nul 2>nul
exit /b %errorlevel%

:load_config
set "BACKEND_PORT=8005"
set "FRONTEND_PORT=8000"
if exist "%PROJECT_ROOT%.env" (
    for /F "usebackq tokens=1,* delims==" %%A in ("%PROJECT_ROOT%.env") do (
        if /I "%%A"=="BACKEND_PORT" set "BACKEND_PORT=%%B"
        if /I "%%A"=="FRONTEND_PORT" set "FRONTEND_PORT=%%B"
    )
)
exit /b 0

:init_runtime
set "PROJECT_KEY="
for /F "usebackq delims=" %%I in (`powershell.exe -NoProfile -ExecutionPolicy Bypass -Command "$path = [IO.Path]::GetFullPath($env:PROJECT_ROOT).TrimEnd('\').ToLowerInvariant(); $sha = [Security.Cryptography.SHA256]::Create(); try { $hash = $sha.ComputeHash([Text.Encoding]::UTF8.GetBytes($path)); [BitConverter]::ToString($hash).Replace('-', '').Substring(0, 12) } finally { $sha.Dispose() }"`) do set "PROJECT_KEY=%%I"
if not defined PROJECT_KEY exit /b 1

set "RUNTIME_DIR=%TEMP%\AI1-project-launcher\%PROJECT_KEY%"
if not exist "%RUNTIME_DIR%" mkdir "%RUNTIME_DIR%" >nul 2>nul
if not exist "%RUNTIME_DIR%" exit /b 1

set "BACKEND_PID_FILE=%RUNTIME_DIR%\backend.pid"
set "FRONTEND_PID_FILE=%RUNTIME_DIR%\frontend.pid"
set "BACKEND_MARKER=AI1_%PROJECT_KEY%_BACKEND"
set "FRONTEND_MARKER=AI1_%PROJECT_KEY%_FRONTEND"
exit /b 0

:run_backend
title AI-1 Backend
set "AI1_LAUNCHER_MARKER=%~2"
cd /D "%PROJECT_ROOT%backend" || exit /b 1
"%PROJECT_PYTHON%" main.py
exit /b %errorlevel%

:run_frontend
title AI-1 Frontend
set "AI1_LAUNCHER_MARKER=%~2"
cd /D "%PROJECT_ROOT%backend" || exit /b 1
"%PROJECT_PYTHON%" frontend_server.py
exit /b %errorlevel%

:end
endlocal
exit /b 0

:usage
echo Usage: project.bat [--foreground]
echo.
echo Default: show the manager menu; run backend and frontend in hidden windows.
echo --foreground: show backend and frontend console windows for diagnostics.
echo Restart running services to apply a different window mode.
endlocal
exit /b 0

:usage_error
echo Usage: project.bat [--foreground]
endlocal
exit /b 1
