<#
.SYNOPSIS
  Cài đặt môi trường chạy cho UTB-LMS Assistant trên Windows (PowerShell 5.1).
  - Tự dùng kho cache/venv dùng chung tại D:\.uv-cache và D:\.venvs\utb-lms nếu tồn tại (Máy 1).
  - Trên máy không có D:\.venvs (ví dụ Máy 2), dùng cấu hình uv mặc định.
#>
[CmdletBinding()]
param()

$ErrorActionPreference = 'Stop'
$RepoRoot = Split-Path -Parent $PSScriptRoot
Set-Location $RepoRoot

Write-Host '=== UTB-LMS Assistant - Setup ===' -ForegroundColor Cyan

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
    Write-Host "Shared uv cache : $env:UV_CACHE_DIR"
    Write-Host "Shared python   : $env:UV_PYTHON_INSTALL_DIR"
    Write-Host "Project venv    : $env:UV_PROJECT_ENVIRONMENT"
}

# 1. Khởi tạo file .env nếu chưa có (không ghi đè file .env hiện tại)
$envExample = Join-Path $RepoRoot '.env.example'
$envFile = Join-Path $RepoRoot '.env'
if (-not (Test-Path $envFile) -and (Test-Path $envExample)) {
    Copy-Item -Path $envExample -Destination $envFile
    Write-Host '[OK] Da tao .env tu .env.example. Hay dien GEMINI_API_KEY / OPENAI_API_KEY neu can.' -ForegroundColor Green
} elseif (Test-Path $envFile) {
    Write-Host '[OK] Da co san file .env (giu nguyen khong ghi de).' -ForegroundColor DarkGray
}

# 2. Cài đặt Backend (uv)
$backendDir = Join-Path $RepoRoot 'backend'
$pyproject = Join-Path $backendDir 'pyproject.toml'
if (Test-Path $pyproject) {
    if (-not (Get-Command uv -ErrorAction SilentlyContinue)) {
        Write-Error 'Chua tim thay lenh "uv". Vui long cai uv truoc khi chay setup.'
        exit 1
    }
    Write-Host '--- Dang cai dat Backend (uv sync) ---' -ForegroundColor Cyan
    Push-Location $backendDir
    try {
        uv sync
        if ($LASTEXITCODE -ne 0) {
            throw "uv sync that bai (exit code $LASTEXITCODE)."
        }
    } finally {
        Pop-Location
    }
    Write-Host '[OK] Backend da san sang.' -ForegroundColor Green
} else {
    Write-Warning 'Chua co backend/pyproject.toml (co the T01 chua merge vao nhanh nay). Bo qua buoc uv sync.'
}

# 3. Cài đặt Frontend (luôn dùng npm.cmd vì PowerShell chặn npm.ps1)
$frontendDir = Join-Path $RepoRoot 'frontend'
$packageJson = Join-Path $frontendDir 'package.json'
if (Test-Path $packageJson) {
    if (-not (Get-Command npm.cmd -ErrorAction SilentlyContinue)) {
        Write-Error 'Chua tim thay lenh "npm.cmd". Vui long cai Node.js truoc khi chay setup.'
        exit 1
    }
    Write-Host '--- Dang cai dat Frontend (npm.cmd install) ---' -ForegroundColor Cyan
    Push-Location $frontendDir
    try {
        npm.cmd install
        if ($LASTEXITCODE -ne 0) {
            throw "npm.cmd install that bai (exit code $LASTEXITCODE)."
        }
    } finally {
        Pop-Location
    }
    Write-Host '[OK] Frontend da san sang.' -ForegroundColor Green
} else {
    Write-Warning 'Chua co frontend/package.json. Bo qua buoc npm.cmd install.'
}

Write-Host '=== Hoan tat cai dat! Chay ".\scripts\dev.ps1" de khoi dong Web App. ===' -ForegroundColor Green
