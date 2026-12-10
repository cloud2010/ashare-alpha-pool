<#
.SYNOPSIS
一键启动「A股短线连板 & 波段趋势选股池」Web 应用。
#>
param(
    [int]$Port = 8000,
    [switch]$DevFrontend
)

$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
$Python = Join-Path $Root "backend\.venv\Scripts\python.exe"
$BackendDir = Join-Path $Root "backend"
$FrontendDir = Join-Path $Root "frontend"

if (-not (Test-Path $Python)) {
    Write-Error "未找到虚拟环境 Python: $Python"
    exit 1
}

if ($DevFrontend) {
    Write-Host "启动前后端开发模式: 后端 http://127.0.0.1:$Port | 前端 http://127.0.0.1:5173" -ForegroundColor Cyan
    Start-Process powershell -ArgumentList "-NoExit", "-Command", "cd '$FrontendDir'; npm run dev"
} else {
    if (-not (Test-Path (Join-Path $FrontendDir "dist\index.html"))) {
        Write-Host "首次构建前端生产包..." -ForegroundColor Yellow
        Push-Location $FrontendDir
        npm run build
        Pop-Location
    }
    Write-Host "启动 A股选股池 Web 服务: http://127.0.0.1:$Port" -ForegroundColor Green
}

Push-Location $BackendDir
& $Python -m uvicorn app.main:app --host 127.0.0.1 --port $Port
Pop-Location
