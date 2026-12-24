<#
.SYNOPSIS
  Cài đặt môi trường chạy cho UTB-LMS Assistant trên Windows (PowerShell 5.1).
  - Kiểm tra và dùng môi trường ảo uv NGOÀI repo (tránh tạo .venv trong mã nguồn).
  - Không thay đổi biến môi trường User/Machine toàn cục.
#>
[CmdletBinding()]
param()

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
        $rootClean = $RepoRoot.TrimEnd('\')
        $repoPrefix = $rootClean + '\'
        $sharedRoot = 'D:\.venvs'
        $leafName = Split-Path -Leaf $resolvedTarget
        if ($resolvedTarget.Equals($sharedRoot, [System.StringComparison]::OrdinalIgnoreCase) -or
            $leafName.Equals('.venvs', [System.StringComparison]::OrdinalIgnoreCase)) {
            throw "UV_PROJECT_ENVIRONMENT khong duoc tro vao thu muc goc chua nhieu venv ($resolvedTarget). Hay chi dinh thu muc con, vi du D:\.venvs\utb-lms."
        }
        if ($resolvedTarget.Equals($rootClean, [System.StringComparison]::OrdinalIgnoreCase) -or
            $resolvedTarget.StartsWith($repoPrefix, [System.StringComparison]::OrdinalIgnoreCase)) {
            throw "UV_PROJECT_ENVIRONMENT khong duoc nam ben trong repo ($resolvedTarget). Hay tro ra ngoai, vi du D:\.venvs\utb-lms."
        }
        $parentDir = Split-Path -Parent $resolvedTarget
        if (-not $parentDir -or -not (Test-Path $parentDir)) {
            throw "Thu muc cha cua UV_PROJECT_ENVIRONMENT khong ton tai: '$parentDir'. Hay tao truoc hoac chinh lai UV_PROJECT_ENVIRONMENT."
        }
        $env:UV_PROJECT_ENVIRONMENT = $resolvedTarget
    }
}

Write-Host '=== UTB-LMS Assistant - Setup ===' -ForegroundColor Cyan
Resolve-ExternalVenv -RootPath $RepoRoot

if ($env:UV_CACHE_DIR) { Write-Host "UV_CACHE_DIR          : $env:UV_CACHE_DIR" }
if ($env:UV_LINK_MODE) { Write-Host "UV_LINK_MODE          : $env:UV_LINK_MODE" }
if ($env:UV_PYTHON_INSTALL_DIR) { Write-Host "UV_PYTHON_INSTALL_DIR : $env:UV_PYTHON_INSTALL_DIR" }
if ($env:UV_PROJECT_ENVIRONMENT) { Write-Host "UV_PROJECT_ENVIRONMENT: $env:UV_PROJECT_ENVIRONMENT" }

# 1. Khởi tạo file .env nếu chưa có (không ghi đè file .env hiện tại)
$envExample = Join-Path $RepoRoot '.env.example'
$envFile = Join-Path $RepoRoot '.env'
if (-not (Test-Path $envFile) -and (Test-Path $envExample)) {
    Copy-Item -Path $envExample -Destination $envFile
    Write-Host '[OK] Da tao .env tu .env.example. Hay dien GEMINI_API_KEY / OPENAI_API_KEY.' -ForegroundColor Green
} elseif (Test-Path $envFile) {
    Write-Host '[OK] Da co san file .env (giu nguyen khong ghi de).' -ForegroundColor DarkGray
}

# 2. Cài đặt Backend (uv) — chặn tạo .venv nội bộ khi thiếu UV_PROJECT_ENVIRONMENT hợp lệ
$backendDir = Join-Path $RepoRoot 'backend'
$pyproject = Join-Path $backendDir 'pyproject.toml'
if (Test-Path $pyproject) {
    if (-not (Get-Command uv -ErrorAction SilentlyContinue)) {
        Write-Error 'Chua tim thay lenh "uv". Vui long cai uv truoc khi chay setup.'
        exit 1
    }
    if (-not $env:UV_PROJECT_ENVIRONMENT) {
        Write-Error 'Chua dat UV_PROJECT_ENVIRONMENT tro toi venv ngoai repo (vi du D:\.venvs\utb-lms). Dung lai de tranh tao .venv trong thu muc ma nguon.'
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
    Write-Warning 'Chua co backend/pyproject.toml. Bo qua buoc uv sync.'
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

Write-Host '=== Hoan tat cai dat! Chay ".\scripts\dev.ps1" de khoi dong Web App (mac dinh chi localhost). ===' -ForegroundColor Green
