@echo off
setlocal

set "ROOT=%~dp0"
set "PYTHON=%ROOT%backend\.venv\Scripts\python.exe"
set "BACKEND=%ROOT%backend"
set "FRONTEND=%ROOT%frontend"
set "PORT=8000"
set "MODE=prod"

if /i "%~1"=="--help" goto :usage
if /i "%~1"=="-h" goto :usage
if /i "%~1"=="/?" goto :usage

if /i "%~1"=="dev" (
    set "MODE=dev"
    if not "%~2"=="" set "PORT=%~2"
) else if not "%~1"=="" (
    set "PORT=%~1"
)

if not exist "%PYTHON%" (
    echo [ERROR] Python venv not found: %PYTHON%
    pause
    exit /b 1
)

if /i "%MODE%"=="dev" (
    echo [AShare Pool] Dev Mode: Backend http://127.0.0.1:%PORT%  Frontend http://127.0.0.1:5173
    start "AShare-Frontend-Dev" /D "%FRONTEND%" cmd /k npm run dev
) else (
    if not exist "%FRONTEND%\dist\index.html" (
        echo [AShare Pool] Building frontend dist...
        pushd "%FRONTEND%"
        call npm run build
        popd
    )
    echo [AShare Pool] Web Workbench: http://127.0.0.1:%PORT%
    echo [AShare Pool] Press Ctrl+C to stop.
)

pushd "%BACKEND%"
"%PYTHON%" -m uvicorn app.main:app --host 127.0.0.1 --port %PORT%
popd
endlocal
exit /b 0

:usage
echo Usage:
echo   start.cmd           Start Web Workbench on http://127.0.0.1:8000 (double-click ready)
echo   start.cmd 8080      Start on custom port 8080
echo   start.cmd dev       Start Backend (8000) + Frontend Vite Dev Server (5173)
endlocal
exit /b 0
