<#
.SYNOPSIS
  Khởi chạy Backend (FastAPI) và Frontend (Vite) cho UTB-LMS Assistant trên Windows (PowerShell 5.1).
  - H06: Mặc định CHỈ nghe trên 127.0.0.1 (loopback). Dùng -EnableLanMobile khi cần quét QR từ
    điện thoại (khi đó Backend vẫn chỉ nghe 127.0.0.1; Vite middleware chặn mọi /api/* từ LAN
    ngoại trừ /api/v1/mobile/*).
  - M09: Kiểm tra và truyền nguyên vẹn UV_* / venv ngoài repo cho cả chế độ chung lẫn -SeparateWindows.
  - M10: Dọn toàn bộ cây tiến trình con do script khởi tạo bằng taskkill /T /F khi Ctrl+C.
  - M11: Truyền VITE_BACKEND_PORT thực tế sang Vite proxy.
#>
[CmdletBinding()]
param(
    [int]$BackendPort = 8000,
    [int]$FrontendPort = 5173,
    [switch]$EnableLanMobile,
    [switch]$SeparateWindows
)

$ErrorActionPreference = 'Stop'
$RepoRoot = (Resolve-Path (Split-Path -Parent $PSScriptRoot)).Path
Set-Location $RepoRoot

function Resolve-ExternalVenv {
    param([string]$RootPath)

    if (-not $env:UV_CACHE_DIR -and (Test-Path 'D:\.uv-cache')) {
        $env:UV_CACHE_DIR = 'D:\.uv-cache'
    }
    if (-not $env:UV_LINK_MODE) {
        $env:UV_LINK_MODE = 'hardlink'
    }
    if (-not $env:UV_PYTHON_INSTALL_DIR -and (Test-Path 'D:\.venvs\python')) {
        $env:UV_PYTHON_INSTALL_DIR = 'D:\.venvs\python'
    }
    if (-not $env:UV_PROJECT_ENVIRONMENT -and (Test-Path 'D:\.venvs')) {
        $env:UV_PROJECT_ENVIRONMENT = 'D:\.venvs\utb-lms'
    }

    if ($env:UV_PROJECT_ENVIRONMENT) {
        $resolvedTarget = [System.IO.Path]::GetFullPath($env:UV_PROJECT_ENVIRONMENT).TrimEnd('\')
        $rootClean = $RootPath.TrimEnd('\')
        $repoPrefix = $rootClean + '\'
        $sharedRoot = 'D:\.venvs'
        $leafName = Split-Path -Leaf $resolvedTarget
        if ($resolvedTarget.Equals($sharedRoot, [System.StringComparison]::OrdinalIgnoreCase) -or
            $leafName.Equals('.venvs', [System.StringComparison]::OrdinalIgnoreCase)) {
            throw "UV_PROJECT_ENVIRONMENT khong duoc tro vao thu muc goc chua nhieu venv ($resolvedTarget). Hay chi dinh thu muc con, vi du D:\.venvs\utb-lms."
        }
        if ($resolvedTarget.Equals($rootClean, [System.StringComparison]::OrdinalIgnoreCase) -or
            $resolvedTarget.StartsWith($repoPrefix, [System.StringComparison]::OrdinalIgnoreCase)) {
            throw "UV_PROJECT_ENVIRONMENT khong duoc nam ben trong repo ($resolvedTarget)."
        }
        $env:UV_PROJECT_ENVIRONMENT = $resolvedTarget
    }
}

function Stop-ProcessTree {
    param([int]$ProcessId)
    try {
        & taskkill.exe /PID $ProcessId /T /F 2>$null | Out-Null
    } catch {
        # Bỏ qua nếu tiến trình đã tự thoát
    }
}

Resolve-ExternalVenv -RootPath $RepoRoot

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

$backendDir = Join-Path $RepoRoot 'backend'
$frontendDir = Join-Path $RepoRoot 'frontend'
$hasBackend = Test-Path (Join-Path $backendDir 'pyproject.toml')
$hasFrontend = Test-Path (Join-Path $frontendDir 'package.json')

if (-not $hasBackend -and -not $hasFrontend) {
    Write-Error 'Khong tim thay backend/pyproject.toml hoac frontend/package.json.'
    exit 1
}

if ($hasBackend) {
    if (-not $env:UV_PROJECT_ENVIRONMENT -or -not (Test-Path (Join-Path $env:UV_PROJECT_ENVIRONMENT 'Scripts\python.exe'))) {
        Write-Error "Chua tim thay venv hop le tai UV_PROJECT_ENVIRONMENT='$env:UV_PROJECT_ENVIRONMENT'. Vui long chay '.\scripts\setup.ps1' truoc."
        exit 1
    }
}

# H06: Backend LUÔN bind loopback 127.0.0.1; Frontend chỉ bind 0.0.0.0 khi bật -EnableLanMobile
$viteHost = if ($EnableLanMobile) { '0.0.0.0' } else { '127.0.0.1' }
$env:VITE_BACKEND_PORT = "$BackendPort"
$env:VITE_FRONTEND_PORT = "$FrontendPort"
$env:VITE_HOST = $viteHost

$lanIp = $null
if ($EnableLanMobile) {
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
}

Write-Host '=== UTB-LMS Assistant - Dev Server ===' -ForegroundColor Cyan
Write-Host "Frontend (Desktop) : http://127.0.0.1:$FrontendPort"
Write-Host "Backend (Loopback) : http://127.0.0.1:$BackendPort/docs"
Write-Host "Vite API Proxy     : /api -> http://127.0.0.1:$BackendPort"
if ($EnableLanMobile) {
    Write-Host 'LAN Mobile Mode    : BAT (chi mo /api/v1/mobile/* cho thiet bi LAN; chan API giang vien)' -ForegroundColor Yellow
    if ($lanIp) {
        Write-Host "LAN Mobile URL     : http://${lanIp}:$FrontendPort/mobile-upload/<token>" -ForegroundColor Yellow
    }
} else {
    Write-Host 'LAN Mobile Mode    : TAT (an toan - chi nghe loopback 127.0.0.1)' -ForegroundColor Green
}
if ($env:UV_PROJECT_ENVIRONMENT) {
    Write-Host "Python venv (uv)   : $env:UV_PROJECT_ENVIRONMENT"
}

if ($SeparateWindows) {
    if ($hasBackend) {
        $beEnvParts = @()
        foreach ($varName in @('UV_CACHE_DIR', 'UV_LINK_MODE', 'UV_PYTHON_INSTALL_DIR', 'UV_PROJECT_ENVIRONMENT')) {
            $val = [System.Environment]::GetEnvironmentVariable($varName, 'Process')
            if ($val) {
                $escaped = $val.Replace("'", "''")
                $beEnvParts += "`$env:$varName = '$escaped'"
            }
        }
        $beDirEsc = $backendDir.Replace("'", "''")
        $beCmd = ($beEnvParts + @(
            "Set-Location '$beDirEsc'",
            "uv run uvicorn app.main:app --reload --host 127.0.0.1 --port $BackendPort"
        )) -join '; '
        Start-Process powershell -ArgumentList @('-NoExit', '-Command', $beCmd) | Out-Null
    }
    if ($hasFrontend) {
        $feDirEsc = $frontendDir.Replace("'", "''")
        $feCmd = "`$env:VITE_BACKEND_PORT = '$BackendPort'; `$env:VITE_FRONTEND_PORT = '$FrontendPort'; `$env:VITE_HOST = '$viteHost'; Set-Location '$feDirEsc'; npm.cmd run dev -- --host $viteHost --port $FrontendPort"
        Start-Process powershell -ArgumentList @('-NoExit', '-Command', $feCmd) | Out-Null
    }
    Write-Host 'Da mo cua so Backend/Frontend rieng (ke thua dung venv & port da chon).' -ForegroundColor Green
    exit 0
}

$procs = New-Object System.Collections.ArrayList
try {
    if ($hasBackend) {
        $beProc = Start-Process -FilePath 'uv' `
            -ArgumentList @('run', 'uvicorn', 'app.main:app', '--reload', '--host', '127.0.0.1', '--port', "$BackendPort") `
            -WorkingDirectory $backendDir `
            -NoNewWindow -PassThru
        [void]$procs.Add($beProc)
    }

    if ($hasFrontend) {
        $feProc = Start-Process -FilePath 'npm.cmd' `
            -ArgumentList @('run', 'dev', '--', '--host', $viteHost, '--port', "$FrontendPort") `
            -WorkingDirectory $frontendDir `
            -NoNewWindow -PassThru
        [void]$procs.Add($feProc)
    }

    Write-Host 'Nhan Ctrl+C de dung toan bo cay tien trinh Backend va Frontend.' -ForegroundColor DarkGray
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
    # M10: Always invoke taskkill /T /F on every spawned PID even if parent wrapper already exited.
    foreach ($p in $procs) {
        if ($p) {
            Stop-ProcessTree -ProcessId $p.Id
        }
    }
}
