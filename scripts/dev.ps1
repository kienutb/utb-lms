<#
.SYNOPSIS
  Khởi chạy đồng thời Backend (FastAPI :8000) và Frontend (Vite :5173) cho UTB-LMS Assistant.
  Dùng PowerShell 5.1; tự động dọn tiến trình con khi nhấn Ctrl+C hoặc mở cửa sổ riêng với -SeparateWindows.
#>
[CmdletBinding()]
param(
    [int]$BackendPort = 8000,
    [int]$FrontendPort = 5173,
    [switch]$SeparateWindows
)

$ErrorActionPreference = 'Stop'
$RepoRoot = Split-Path -Parent $PSScriptRoot
Set-Location $RepoRoot

# Tự phát hiện môi trường uv dùng chung trên Máy 1 (không ép cứng cho Máy 2)
if (Test-Path 'D:\.venvs') {
    if (-not $env:UV_CACHE_DIR -and (Test-Path 'D:\.uv-cache')) {
        $env:UV_CACHE_DIR = 'D:\.uv-cache'
    }
    if (-not $env:UV_PYTHON_INSTALL_DIR -and (Test-Path 'D:\.venvs\python')) {
        $env:UV_PYTHON_INSTALL_DIR = 'D:\.venvs\python'
    }
    if (-not $env:UV_PROJECT_ENVIRONMENT) {
        $env:UV_PROJECT_ENVIRONMENT = 'D:\.venvs\utb-lms'
    }
}

# Đọc port từ .env nếu có và người dùng không truyền tham số tường minh
$envFile = Join-Path $RepoRoot '.env'
if (Test-Path $envFile) {
    Get-Content $envFile | ForEach-Object {
        $line = $_.Trim()
        if ($line -and -not $line.StartsWith('#') -and $line.Contains('=')) {
            $parts = $line.Split('=', 2)
            $key = $parts[0].Trim()
            $val = $parts[1].Trim()
            if ($key -eq 'BACKEND_PORT' -and -not $PSBoundParameters.ContainsKey('BackendPort') -and $val -match '^\d+$') {
                $BackendPort = [int]$val
            }
            if ($key -eq 'FRONTEND_PORT' -and -not $PSBoundParameters.ContainsKey('FrontendPort') -and $val -match '^\d+$') {
                $FrontendPort = [int]$val
            }
        }
    }
}

# Tự phát hiện địa chỉ IP LAN IPv4 để hiển thị gợi ý quét QR điện thoại
$lanIp = $null
try {
    $candidates = Get-NetIPAddress -AddressFamily IPv4 -ErrorAction SilentlyContinue |
        Where-Object {
            $_.IPAddress -notlike '127.*' -and
            $_.IPAddress -notlike '169.254.*' -and
            $_.InterfaceAlias -notmatch 'vEthernet|Loopback|WSL|VirtualBox|VMware'
        } |
        Select-Object -ExpandProperty IPAddress
    if ($candidates) {
        $lanIp = @($candidates)[0]
    }
} catch {
    $lanIp = $null
}

Write-Host '=== UTB-LMS Assistant - Dev Server ===' -ForegroundColor Cyan
Write-Host "Frontend (Desktop) : http://localhost:$FrontendPort"
Write-Host "Backend API Docs   : http://localhost:$BackendPort/docs"
if ($lanIp) {
    Write-Host "LAN (QR Dien thoai): http://${lanIp}:$FrontendPort/mobile-upload/<token>" -ForegroundColor Yellow
} else {
    Write-Host 'LAN (QR Dien thoai): khong tu phat hien duoc IPv4 LAN (kiem tra Wi-Fi/Ethernet).' -ForegroundColor DarkYellow
}
if ($env:UV_PROJECT_ENVIRONMENT) {
    Write-Host "Python venv (uv)   : $env:UV_PROJECT_ENVIRONMENT"
}

$backendDir = Join-Path $RepoRoot 'backend'
$frontendDir = Join-Path $RepoRoot 'frontend'
$hasBackend = Test-Path (Join-Path $backendDir 'pyproject.toml')
$hasFrontend = Test-Path (Join-Path $frontendDir 'package.json')

if (-not $hasBackend -and -not $hasFrontend) {
    Write-Error 'Khong tim thay backend/pyproject.toml hoac frontend/package.json.'
    exit 1
}

if (-not $hasBackend) {
    Write-Warning 'Chua co backend/pyproject.toml (co the T01 chua merge). Chi khoi dong Frontend.'
}

if ($SeparateWindows) {
    if ($hasBackend) {
        $beCmd = "Set-Location '$backendDir'; if (Test-Path 'D:\.venvs') { `$env:UV_CACHE_DIR = 'D:\.uv-cache'; `$env:UV_PYTHON_INSTALL_DIR = 'D:\.venvs\python'; `$env:UV_PROJECT_ENVIRONMENT = 'D:\.venvs\utb-lms' }; uv run uvicorn app.main:app --reload --host 0.0.0.0 --port $BackendPort"
        Start-Process powershell -ArgumentList @('-NoExit', '-Command', $beCmd) | Out-Null
    }
    if ($hasFrontend) {
        $feCmd = "Set-Location '$frontendDir'; npm.cmd run dev -- --host --port $FrontendPort"
        Start-Process powershell -ArgumentList @('-NoExit', '-Command', $feCmd) | Out-Null
    }
    Write-Host 'Da mo cua so Backend/Frontend rieng.' -ForegroundColor Green
    exit 0
}

$procs = New-Object System.Collections.ArrayList
try {
    if ($hasBackend) {
        $beProc = Start-Process -FilePath 'uv' `
            -ArgumentList @('run', 'uvicorn', 'app.main:app', '--reload', '--host', '0.0.0.0', '--port', "$BackendPort") `
            -WorkingDirectory $backendDir `
            -NoNewWindow -PassThru
        [void]$procs.Add($beProc)
    }

    if ($hasFrontend) {
        $feProc = Start-Process -FilePath 'npm.cmd' `
            -ArgumentList @('run', 'dev', '--', '--host', '--port', "$FrontendPort") `
            -WorkingDirectory $frontendDir `
            -NoNewWindow -PassThru
        [void]$procs.Add($feProc)
    }

    Write-Host 'Nhan Ctrl+C de dung ca Backend va Frontend.' -ForegroundColor DarkGray
    while ($true) {
        $alive = $false
        foreach ($p in $procs) {
            if (-not $p.HasExited) {
                $alive = $true
            }
        }
        if (-not $alive) {
            break
        }
        Start-Sleep -Seconds 1
    }
} finally {
    foreach ($p in $procs) {
        if (-not $p.HasExited) {
            try {
                Stop-Process -Id $p.Id -Force -ErrorAction SilentlyContinue
            } catch {
                # Bỏ qua nếu tiến trình đã tự thoát
            }
        }
    }
}
