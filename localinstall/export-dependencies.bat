@echo off
setlocal EnableExtensions

set "PYTHONUTF8=1"
set "PYTHON_VERSION=3.11.9"
set "NODE_VERSION=22.14.0"
set "BUNDLE_DIR=%~dp0"
for %%I in ("%BUNDLE_DIR%..") do set "PROJECT_ROOT=%%~fI"
set "PYTHON_PACKAGES=%BUNDLE_DIR%python-packages"
set "NPM_CACHE=%BUNDLE_DIR%npm-cache"
set "MANIFESTS=%BUNDLE_DIR%manifests"
set "RUNTIME_DIR=%BUNDLE_DIR%runtime"
set "PYTHON_RUNTIME=%RUNTIME_DIR%\python"
set "NODE_RUNTIME=%RUNTIME_DIR%\node"
set "PYTHON_ZIP=%RUNTIME_DIR%\python-embed.zip"
set "NODE_ZIP=%RUNTIME_DIR%\node.zip"
set "NODE_EXTRACT=%RUNTIME_DIR%\node-extract"
set "PYTHON_URL=https://www.python.org/ftp/python/%PYTHON_VERSION%/python-%PYTHON_VERSION%-embed-amd64.zip"
set "NODE_URL=https://nodejs.org/dist/v%NODE_VERSION%/node-v%NODE_VERSION%-win-x64.zip"

echo ========================================
echo   Export AI-1 portable dependencies
echo ========================================
echo.
echo [Deployment] Export dependencies on the build machine, then update production code and runtimes incrementally.
echo [Deployment] Preserve the server .env, data, uploads and existing outputs; do not ship a development database.

call :main
set "RESULT=%errorlevel%"
echo.
if "%RESULT%"=="0" (
    echo [RESULT] Portable bundle exported successfully.
    echo Folder: %BUNDLE_DIR%
) else (
    echo [FAILED] Export stopped with error code %RESULT%.
)
echo.
pause
exit /b %RESULT%

:main
set "PROJECT_ROOT_FOR_CHECK=%PROJECT_ROOT%"
powershell.exe -NoProfile -ExecutionPolicy Bypass -Command "$root=[IO.Path]::GetFullPath($env:PROJECT_ROOT_FOR_CHECK).TrimEnd('\'); $active=Get-CimInstance Win32_Process | Where-Object { $_.Name -in @('python.exe','node.exe') -and $_.CommandLine -and $_.CommandLine.Contains($root) }; if ($active) { $active | Select-Object ProcessId,Name,CommandLine | Format-Table -AutoSize; exit 1 }"
if errorlevel 1 (
    echo [ERROR] Stop all project services with project.bat before regenerating the portable runtimes.
    exit /b 1
)

where python.exe >nul 2>nul
if errorlevel 1 (
    echo [ERROR] The export computer needs Python 3.11 in PATH.
    exit /b 1
)
python.exe -c "import platform,sys; raise SystemExit(0 if sys.version_info[:2] == (3, 11) and platform.machine().lower() in ('amd64', 'x86_64') else 1)"
if errorlevel 1 (
    echo [ERROR] The export computer must use 64-bit Python 3.11.
    exit /b 1
)
where powershell.exe >nul 2>nul
if errorlevel 1 (
    echo [ERROR] Windows PowerShell was not found.
    exit /b 1
)

if not exist "%PYTHON_PACKAGES%" mkdir "%PYTHON_PACKAGES%"
if not exist "%NPM_CACHE%" mkdir "%NPM_CACHE%"
if not exist "%MANIFESTS%" mkdir "%MANIFESTS%"
if not exist "%RUNTIME_DIR%" mkdir "%RUNTIME_DIR%"

copy /Y "%PROJECT_ROOT%\backend\requirements.txt" "%MANIFESTS%\requirements.txt" >nul
copy /Y "%PROJECT_ROOT%\frontend\package.json" "%MANIFESTS%\package.json" >nul
copy /Y "%PROJECT_ROOT%\frontend\package-lock.json" "%MANIFESTS%\package-lock.json" >nul

echo [1/6] Downloading Python wheels...
python.exe -m pip download --only-binary=:all: --dest "%PYTHON_PACKAGES%" --requirement "%MANIFESTS%\requirements.txt"
if errorlevel 1 (
    echo [ERROR] Python wheel download failed.
    exit /b 1
)

echo.
echo [2/6] Downloading portable Python %PYTHON_VERSION%...
if exist "%PYTHON_RUNTIME%" rmdir /S /Q "%PYTHON_RUNTIME%"
powershell.exe -NoProfile -ExecutionPolicy Bypass -Command "$ProgressPreference='SilentlyContinue'; Invoke-WebRequest -UseBasicParsing -Uri $env:PYTHON_URL -OutFile $env:PYTHON_ZIP"
if errorlevel 1 (
    echo [ERROR] Portable Python download failed: %PYTHON_URL%
    exit /b 1
)
powershell.exe -NoProfile -ExecutionPolicy Bypass -Command "Expand-Archive -LiteralPath $env:PYTHON_ZIP -DestinationPath $env:PYTHON_RUNTIME -Force; $pth=Join-Path $env:PYTHON_RUNTIME 'python311._pth'; @('python311.zip','.','Lib','Lib\site-packages','..\..\..\backend','import site') | Set-Content -LiteralPath $pth -Encoding ASCII"
if errorlevel 1 (
    echo [ERROR] Portable Python extraction failed.
    exit /b 1
)
del /Q "%PYTHON_ZIP%" >nul 2>nul
if not exist "%PYTHON_RUNTIME%\Lib\site-packages" mkdir "%PYTHON_RUNTIME%\Lib\site-packages"

echo.
echo [3/6] Installing packages into portable Python...
python.exe -m pip install --ignore-installed --no-index --find-links "%PYTHON_PACKAGES%" --target "%PYTHON_RUNTIME%\Lib\site-packages" --upgrade --requirement "%MANIFESTS%\requirements.txt"
if errorlevel 1 (
    echo [ERROR] Portable Python package installation failed.
    exit /b 1
)
"%PYTHON_RUNTIME%\python.exe" -B -c "from zoneinfo import ZoneInfo; import fastapi,sqlalchemy,alembic,psycopg,uvicorn,docx,openpyxl,xlrd,pdfplumber,pymupdf,reportlab,bs4,httpx,chardet,openai,pythoncom,win32com.client,olefile,win32api,win32event,win32job,win32process; assert callable(win32job.AssignProcessToJobObject); assert callable(win32event.CreateMutex); print(ZoneInfo('Asia/Shanghai')); print('pywin32 / Alembic / psycopg: OK')"
if errorlevel 1 (
    echo [ERROR] Portable Python verification failed, including pywin32 Office COM / Job Object / Mutex.
    exit /b 1
)

echo.
echo [4/6] Downloading portable Node.js %NODE_VERSION%...
if exist "%NODE_RUNTIME%" rmdir /S /Q "%NODE_RUNTIME%"
if exist "%NODE_EXTRACT%" rmdir /S /Q "%NODE_EXTRACT%"
powershell.exe -NoProfile -ExecutionPolicy Bypass -Command "$ProgressPreference='SilentlyContinue'; Invoke-WebRequest -UseBasicParsing -Uri $env:NODE_URL -OutFile $env:NODE_ZIP"
if errorlevel 1 (
    echo [ERROR] Portable Node.js download failed: %NODE_URL%
    exit /b 1
)
powershell.exe -NoProfile -ExecutionPolicy Bypass -Command "Expand-Archive -LiteralPath $env:NODE_ZIP -DestinationPath $env:NODE_EXTRACT -Force"
if errorlevel 1 (
    echo [ERROR] Portable Node.js extraction failed.
    exit /b 1
)
move "%NODE_EXTRACT%\node-v%NODE_VERSION%-win-x64" "%NODE_RUNTIME%" >nul
if errorlevel 1 (
    echo [ERROR] Portable Node.js directory preparation failed.
    exit /b 1
)
rmdir /S /Q "%NODE_EXTRACT%" >nul 2>nul
del /Q "%NODE_ZIP%" >nul 2>nul
if not exist "%NODE_RUNTIME%\node.exe" (
    echo [ERROR] Portable Node.js executable is missing.
    exit /b 1
)
set "PATH=%NODE_RUNTIME%;%PATH%"

echo.
echo [5/6] Populating the npm offline cache...
pushd "%PROJECT_ROOT%\frontend"
call "%NODE_RUNTIME%\npm.cmd" ci --cache "%NPM_CACHE%" --prefer-online --no-audit --no-fund
set "NPM_RESULT=%errorlevel%"
popd
if not "%NPM_RESULT%"=="0" (
    echo [ERROR] npm dependency export failed.
    exit /b 1
)
call "%NODE_RUNTIME%\npm.cmd" cache verify --cache "%NPM_CACHE%"
if errorlevel 1 (
    echo [ERROR] npm cache verification failed.
    exit /b 1
)

echo.
echo [6/6] Writing bundle metadata...
(
    echo Target OS: Windows x64
    "%PYTHON_RUNTIME%\python.exe" --version
    "%NODE_RUNTIME%\node.exe" --version
    call "%NODE_RUNTIME%\npm.cmd" --version
    echo Python runtime: included
    echo Node.js runtime: included
    echo Windows pywin32 Office COM / Job Object / Mutex: verified
    echo Production data: preserve existing .env, database, uploads and outputs
) > "%BUNDLE_DIR%bundle-info.txt"
exit /b 0
