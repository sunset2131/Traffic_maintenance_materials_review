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
set "PROJECT_ACTION=menu"
if /I "%~1"=="--help" goto usage
if /I "%~1"=="--foreground" (
    set "SERVICE_WINDOW_STYLE=Normal"
) else if not "%~1"=="" (
    set "PROJECT_ACTION="
    for %%A in (start stop restart check build-frontend) do (
        if /I "%~1"=="--%%A" set "PROJECT_ACTION=%%A"
    )
    if not defined PROJECT_ACTION goto usage_error
)
if not "%~2"=="" goto usage_error

call :load_config
call :init_runtime
if errorlevel 1 (
    echo [ERROR] Failed to initialize the launcher runtime directory.
    exit /b 1
)

if "%PROJECT_ACTION%"=="start" (
    call :start_all
    exit /b !errorlevel!
)
if "%PROJECT_ACTION%"=="stop" (
    call :stop_all
    exit /b !errorlevel!
)
if "%PROJECT_ACTION%"=="restart" (
    call :restart_all
    exit /b !errorlevel!
)
if "%PROJECT_ACTION%"=="check" (
    call :check_all
    exit /b !errorlevel!
)
if "%PROJECT_ACTION%"=="build-frontend" (
    call :build_frontend
    exit /b !errorlevel!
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
echo   5. Build frontend
echo.
echo   Service windows: %SERVICE_WINDOW_STYLE%
echo   Use project.bat --foreground to show service windows.
echo.
choice /C 12345 /N /M "Select [1-5]: "

if errorlevel 5 goto menu_build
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
call :restart_all
echo.
pause
goto menu

:menu_build
echo.
call :build_frontend
echo.
pause
goto menu

:read_process_state
call :is_owned_process "%BACKEND_PID_FILE%" "%BACKEND_MARKER%"
set "BACKEND_RUNNING=!OWNED_PROCESS!"
call :is_owned_process "%FRONTEND_PID_FILE%" "%FRONTEND_MARKER%"
set "FRONTEND_RUNNING=!OWNED_PROCESS!"
exit /b 0

:check_all
if not exist "%PROJECT_ROOT%wait-service.ps1" (
    echo [ERROR] wait-service.ps1 is missing from the release.
    exit /b 1
)
call :read_process_state
if "%BACKEND_PORT%"=="%FRONTEND_PORT%" (
    echo [ERROR] BACKEND_PORT and FRONTEND_PORT must be different.
    exit /b 1
)
call :check_port "Backend" "%BACKEND_PORT%" "!BACKEND_RUNNING!" || exit /b 1
call :check_port "Frontend" "%FRONTEND_PORT%" "!FRONTEND_RUNNING!" || exit /b 1
echo [Preflight] Checking frontend release...
call :check_frontend || exit /b 1
echo [Preflight] Checking backend imports and database schema...
pushd "%PROJECT_ROOT%backend" || exit /b 1
"%PROJECT_PYTHON%" -B -c "import fastapi,sqlalchemy,alembic,psycopg,uvicorn,docx,openpyxl,xlrd,pdfplumber,pymupdf,reportlab,bs4,httpx,chardet,openai,olefile,pythoncom,win32com.client,win32api,win32event,win32job,win32process; assert callable(win32job.AssignProcessToJobObject); assert callable(win32event.CreateMutex); import main; from db.schema import require_current_schema; main.engine.dialect.name != 'postgresql' or require_current_schema(main.engine)"
set "CHECK_RESULT=!errorlevel!"
popd
if not "!CHECK_RESULT!"=="0" (
    echo [ERROR] Backend preflight failed. Verify the deployed code, runtime and schema.
    exit /b 1
)
echo [Preflight] Passed.
exit /b 0

:check_port
call :port_in_use "%~2"
if "!PORT_CHECK_RESULT!"=="invalid" (
    echo [ERROR] %~1 port is invalid: %~2
    exit /b 1
)
if "!PORT_CHECK_RESULT!"=="busy" if "%~3"=="0" (
    echo [ERROR] %~1 port %~2 is used by another process.
    exit /b 1
)
exit /b 0

:check_frontend
pushd "%PROJECT_ROOT%backend" || exit /b 1
"%PROJECT_PYTHON%" -B -c "from frontend_server import create_frontend_app; create_frontend_app()"
set "CHECK_RESULT=!errorlevel!"
popd
exit /b !CHECK_RESULT!

:build_frontend
call :read_process_state
if "!FRONTEND_RUNNING!"=="1" (
    echo [ERROR] Stop the frontend or build in a separate release directory.
    exit /b 1
)
where npm.cmd >nul 2>nul || (
    echo [ERROR] npm.cmd was not found in PATH.
    exit /b 1
)
if not exist "%PROJECT_ROOT%frontend\node_modules" (
    echo [ERROR] Frontend dependencies are missing. Run npm ci --prefix frontend first.
    exit /b 1
)
pushd "%PROJECT_ROOT%frontend" || exit /b 1
call npm.cmd run build
set "FRONTEND_BUILD_RESULT=!errorlevel!"
popd
if not "!FRONTEND_BUILD_RESULT!"=="0" exit /b 1
call :check_frontend
exit /b !errorlevel!

:restart_all
call :check_all || exit /b 1
call :stop_all || exit /b 1
call :start_all checked
exit /b !errorlevel!

:start_all
set "BACKEND_STARTED=0"
set "FRONTEND_STARTED=0"
call :read_process_state
if not "%~1"=="checked" if "!BACKEND_RUNNING!!FRONTEND_RUNNING!" neq "11" (
    call :check_all || exit /b 1
)

if "!BACKEND_RUNNING!"=="0" (
    echo [Backend] Starting one API coordinator with owned review subprocesses. Do not add API workers.
    echo [Backend] BACKEND_RELOAD defaults to false; keep it false in the production .env.
    echo [Logs] Backend and worker logs use LOG_DIR, default outputs\logs.
    call :launch_service "__run_backend" "%BACKEND_MARKER%" "%BACKEND_PID_FILE%" "%PROJECT_ROOT%backend"
    if errorlevel 1 (
        echo [ERROR] Failed to start the backend process.
        goto startup_failed
    )
    set "BACKEND_STARTED=1"
)

echo [Backend] Waiting for HTTP readiness on port %BACKEND_PORT%...
call :wait_for_http "%BACKEND_PORT%" "90" "%BACKEND_PID_FILE%"
if errorlevel 1 (
    echo [ERROR] Backend exited or failed its HTTP readiness check.
    goto startup_failed
)

if "!FRONTEND_RUNNING!"=="0" (
    call :launch_service "__run_frontend" "%FRONTEND_MARKER%" "%FRONTEND_PID_FILE%" "%PROJECT_ROOT%backend"
    if errorlevel 1 (
        echo [ERROR] Failed to start the frontend process.
        goto startup_failed
    )
    set "FRONTEND_STARTED=1"
)

echo [Frontend] Waiting for HTML and proxied API on port %FRONTEND_PORT%...
call :wait_for_http "%FRONTEND_PORT%" "30" "%FRONTEND_PID_FILE%" "-Frontend"
if errorlevel 1 (
    echo [ERROR] Frontend exited or failed its HTTP readiness check.
    goto startup_failed
)

echo [RESULT] Project started: http://127.0.0.1:%FRONTEND_PORT%
exit /b 0

:startup_failed
if "!FRONTEND_STARTED!"=="1" call :stop_service "Frontend" "%FRONTEND_PID_FILE%" "%FRONTEND_MARKER%"
if "!BACKEND_STARTED!"=="1" call :stop_service "Backend" "%BACKEND_PID_FILE%" "%BACKEND_MARKER%"
echo [RESULT] The project did not start completely. See backend logs or use --foreground.
exit /b 1

:stop_all
set "STOP_FAILED=0"
call :stop_service "Frontend" "%FRONTEND_PID_FILE%" "%FRONTEND_MARKER%" || set "STOP_FAILED=1"
call :stop_service "Backend" "%BACKEND_PID_FILE%" "%BACKEND_MARKER%" || set "STOP_FAILED=1"
if "!STOP_FAILED!"=="1" exit /b 1
echo [RESULT] Stop completed.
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

:wait_for_http
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%PROJECT_ROOT%wait-service.ps1" -Port "%~1" -TimeoutSeconds "%~2" -PidFile "%~3" %~4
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
echo Usage: project.bat [--foreground ^| --start ^| --stop ^| --restart ^| --check ^| --build-frontend]
echo.
echo Default: show the manager menu; run backend and frontend in hidden windows.
echo --foreground: show backend and frontend console windows for diagnostics.
echo --start and --restart reuse frontend\dist. --build-frontend builds it explicitly.
endlocal
exit /b 0

:usage_error
echo Usage: project.bat [--foreground ^| --start ^| --stop ^| --restart ^| --check ^| --build-frontend]
endlocal
exit /b 1
