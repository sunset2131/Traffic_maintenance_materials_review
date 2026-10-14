@echo off
setlocal EnableExtensions

set "PYTHONUTF8=1"
set "BUNDLE_DIR=%~dp0"
for %%I in ("%BUNDLE_DIR%..") do set "PROJECT_ROOT=%%~fI"
set "PYTHON_RUNTIME=%BUNDLE_DIR%runtime\python"
set "NODE_RUNTIME=%BUNDLE_DIR%runtime\node"
set "NPM_CACHE=%BUNDLE_DIR%npm-cache"
set "MANIFESTS=%BUNDLE_DIR%manifests"
set "INSTALL_LOG_DIR=%PROJECT_ROOT%\outputs\logs"
if not exist "%INSTALL_LOG_DIR%" mkdir "%INSTALL_LOG_DIR%"
if not exist "%INSTALL_LOG_DIR%" exit /b 1
set "LOG_FILE=%INSTALL_LOG_DIR%\install-offline.log"
set "PATH=%NODE_RUNTIME%;%PATH%"

echo ========================================
echo   Install AI-1 offline dependencies
echo ========================================
echo.
echo [Deployment] Keep the production .env, data and uploads directories when updating code and runtimes.
echo [Deployment] Backend startup adds missing SQLite progress fields automatically; do not replace the database.
echo [Logs] Setup result: %LOG_FILE%

call :main
set "RESULT=%errorlevel%"
echo.
if "%RESULT%"=="0" (
    echo [RESULT] Offline setup completed successfully.
    echo Double-click project.bat in the project root to start.
) else (
    echo [FAILED] Offline setup stopped with error code %RESULT%.
    echo Review the error above. This window will remain open.
)
echo Result=%RESULT% > "%LOG_FILE%"
echo.
pause
exit /b %RESULT%

:main
set "PROJECT_ROOT_FOR_CHECK=%PROJECT_ROOT%"
powershell.exe -NoProfile -ExecutionPolicy Bypass -Command "$root=[IO.Path]::GetFullPath($env:PROJECT_ROOT_FOR_CHECK).TrimEnd('\'); $active=Get-CimInstance Win32_Process | Where-Object { $_.Name -in @('python.exe','node.exe') -and $_.CommandLine -and $_.CommandLine.Contains($root) }; if ($active) { $active | Select-Object ProcessId,Name,CommandLine | Format-Table -AutoSize; exit 1 }"
if errorlevel 1 (
    echo [ERROR] Stop all project services with project.bat before installing or replacing dependencies.
    exit /b 1
)

if not exist "%PYTHON_RUNTIME%\python.exe" (
    echo [ERROR] Portable Python is missing:
    echo %PYTHON_RUNTIME%\python.exe
    echo Run export-dependencies.bat on an internet-connected computer again.
    exit /b 1
)
if not exist "%NODE_RUNTIME%\node.exe" (
    echo [ERROR] Portable Node.js is missing:
    echo %NODE_RUNTIME%\node.exe
    echo Run export-dependencies.bat on an internet-connected computer again.
    exit /b 1
)
if not exist "%NODE_RUNTIME%\npm.cmd" (
    echo [ERROR] Portable npm is missing.
    exit /b 1
)
if not exist "%NPM_CACHE%\_cacache" (
    echo [ERROR] npm-cache is missing or incomplete.
    exit /b 1
)
if not exist "%MANIFESTS%\requirements.txt" (
    echo [ERROR] Exported dependency manifests are missing.
    exit /b 1
)

fc.exe /B "%MANIFESTS%\requirements.txt" "%PROJECT_ROOT%\backend\requirements.txt" >nul
if errorlevel 1 (
    echo [ERROR] backend\requirements.txt does not match this bundle.
    exit /b 1
)
fc.exe /B "%MANIFESTS%\package.json" "%PROJECT_ROOT%\frontend\package.json" >nul
if errorlevel 1 (
    echo [ERROR] frontend\package.json does not match this bundle.
    exit /b 1
)
fc.exe /B "%MANIFESTS%\package-lock.json" "%PROJECT_ROOT%\frontend\package-lock.json" >nul
if errorlevel 1 (
    echo [ERROR] frontend\package-lock.json does not match this bundle.
    exit /b 1
)

echo [1/4] Verifying portable Python 3.11 and backend packages...
"%PYTHON_RUNTIME%\python.exe" -B -c "import platform,sys; from zoneinfo import ZoneInfo; import fastapi,sqlalchemy,uvicorn,docx,openpyxl,xlrd,pdfplumber,pymupdf,reportlab,bs4,httpx,chardet,openai,olefile,pythoncom,win32com.client,win32api,win32event,win32job,win32process; assert callable(win32job.AssignProcessToJobObject); assert callable(win32event.CreateMutex); assert sys.version_info[:2] == (3,11); assert platform.machine().lower() in ('amd64','x86_64'); print(sys.version); print(ZoneInfo('Asia/Shanghai')); print('pywin32 Office COM / Job Object / Mutex: OK')"
if errorlevel 1 (
    echo [ERROR] Portable Python verification failed, including pywin32 Office COM / Job Object / Mutex.
    exit /b 1
)

echo.
echo [2/4] Verifying portable Node.js...
"%NODE_RUNTIME%\node.exe" -e "const [a,b]=process.versions.node.split('.').map(Number); console.log(process.version); process.exit((a===20&&b>=19)||(a===22&&b>=12)||a>22?0:1)"
if errorlevel 1 (
    echo [ERROR] The bundled Node.js version is incompatible.
    exit /b 1
)

echo.
echo [3/4] Installing frontend packages from the local cache...
pushd "%PROJECT_ROOT%\frontend"
call "%NODE_RUNTIME%\npm.cmd" ci --offline --cache "%NPM_CACHE%" --no-audit --no-fund
set "NPM_RESULT=%errorlevel%"
if "%NPM_RESULT%"=="0" call "%NODE_RUNTIME%\npm.cmd" run build
set "BUILD_RESULT=%errorlevel%"
popd
if not "%NPM_RESULT%"=="0" (
    echo [ERROR] Offline npm installation failed.
    exit /b 1
)
if not "%BUILD_RESULT%"=="0" (
    echo [ERROR] Frontend build verification failed.
    exit /b 1
)

echo.
echo [4/4] Checking project configuration...
if not exist "%PROJECT_ROOT%\.env" (
    echo [WARNING] .env is missing. Copy .env.example to .env and configure AI_BASE_URL, AI_API_KEY, and AI_MODEL.
) else (
    echo [OK] .env exists. Confirm the AI API address is allowed by the internal network firewall.
)
echo [Config] Merge new settings from .env.example into the existing .env; keep BACKEND_RELOAD=false.
echo [Config] Defaults: upload=2, heavy=2; task=3600s, file=300s, Office=60s, AI response=600s.
echo [Deployment] Setup does not start the backend or migrate the production database.
exit /b 0
