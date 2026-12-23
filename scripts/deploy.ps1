<#
.SYNOPSIS
    本地 Git 提交推送 + 生产机 (ssh zzh) 单次 SSH 自动部署脚本。
.EXAMPLE
    .\scripts\deploy.ps1 -Message "feat: init phase 1"
    .\scripts\deploy.ps1 -Message "feat: add milvus client" -InstallDeps
    .\scripts\deploy.ps1 -SkipDeploy -Message "docs: update progress"
    .\scripts\deploy.ps1 -SkipCommit
#>
[CmdletBinding()]
param(
    [Alias("m")]
    [string]$Message = "",
    [string]$Branch = "main",
    [string]$RemoteHost = "zzh",
    [string]$RemoteDir = "/opt/project-b",
    [string]$RepoUrl = "https://github.com/sunamamx/project-river.git",
    [string]$ServiceName = "ecom-copilot",
    [switch]$InstallDeps,
    [switch]$SkipCommit,
    [switch]$SkipDeploy
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

# 修复 PowerShell 5.1 管道默认使用 US-ASCII 导致传给 ssh 的中文变成问号
$utf8NoBom = New-Object System.Text.UTF8Encoding($false)
$OutputEncoding = $utf8NoBom
[Console]::InputEncoding = $utf8NoBom
[Console]::OutputEncoding = $utf8NoBom

$RepoRoot = Resolve-Path (Join-Path $PSScriptRoot "..")
Push-Location $RepoRoot

try {
    Write-Host "=== [Project B] 提交与部署脚本 ===" -ForegroundColor Cyan
    Write-Host "本地目录: $RepoRoot"
    Write-Host "目标分支: $Branch | 远端主机: $RemoteHost ($RemoteDir)"

    # 1. 本地 Git 提交与推送
    if (-not $SkipCommit) {
        Write-Host "`n[1/2] 检查本地 Git 状态..." -ForegroundColor Yellow
        $status = git status --porcelain
        if ($LASTEXITCODE -ne 0) { throw "git status 执行失败" }

        if ($status) {
            Write-Host "检测到以下变更:" -ForegroundColor Gray
            git status --short

            if ([string]::IsNullOrWhiteSpace($Message)) {
                $Message = Read-Host "请输入 Commit Message (留空将取消)"
                if ([string]::IsNullOrWhiteSpace($Message)) {
                    throw "未提供 Commit Message，已取消提交与部署。"
                }
            }

            git add -A
            if ($LASTEXITCODE -ne 0) { throw "git add 失败" }

            git commit -m $Message
            if ($LASTEXITCODE -ne 0) { throw "git commit 失败" }
        } else {
            Write-Host "工作区干净，无新增变更需要 commit。" -ForegroundColor Green
        }

        Write-Host "正在推送到 origin/$Branch ..." -ForegroundColor Yellow
        git push -u origin $Branch
        if ($LASTEXITCODE -ne 0) { throw "git push 失败，已中止后续部署。" }
        Write-Host "GitHub 推送完成。" -ForegroundColor Green
    } else {
        Write-Host "`n[1/2] 已跳过本地提交与推送 (-SkipCommit)。" -ForegroundColor DarkGray
    }

    # 2. 生产机单次 SSH 部署 (避免 Windows 无 ControlMaster 多次握手)
    if (-not $SkipDeploy) {
        Write-Host "`n[2/2] 连接生产机 ($RemoteHost) 执行部署..." -ForegroundColor Yellow
        $installFlag = if ($InstallDeps) { "1" } else { "0" }

        $remoteScript = @'
set -euo pipefail

# 非交互 SSH 显式启用本机 clash-verge 代理以便访问 GitHub / PyPI
export HTTP_PROXY="http://127.0.0.1:7897"
export HTTPS_PROXY="http://127.0.0.1:7897"
export http_proxy="http://127.0.0.1:7897"
export https_proxy="http://127.0.0.1:7897"
export NO_PROXY="localhost,127.0.0.1,192.168.31.0/24"
export no_proxy="localhost,127.0.0.1,192.168.31.0/24"

REMOTE_DIR="__REMOTE_DIR__"
REPO_URL="__REPO_URL__"
BRANCH="__BRANCH__"
SERVICE_NAME="__SERVICE_NAME__"
INSTALL_DEPS="__INSTALL_DEPS__"

echo "[remote] 目标目录: $REMOTE_DIR (分支: $BRANCH)"

if [ ! -d "$REMOTE_DIR/.git" ]; then
    echo "[remote] 首次部署，初始化目录并克隆仓库..."
    sudo mkdir -p "$REMOTE_DIR"
    sudo chown -R "$USER:$USER" "$REMOTE_DIR"
    git clone -b "$BRANCH" "$REPO_URL" "$REMOTE_DIR"
    cd "$REMOTE_DIR"
else
    cd "$REMOTE_DIR"
    echo "[remote] 拉取最新代码..."
    git fetch origin "$BRANCH"
    git checkout "$BRANCH"
    git pull --ff-only origin "$BRANCH"
fi

echo "[remote] 当前版本: $(git log -1 --oneline)"

if [ -f "$REMOTE_DIR/pyproject.toml" ]; then
    if [ ! -d "$REMOTE_DIR/venv" ]; then
        echo "[remote] 创建独立虚拟环境 $REMOTE_DIR/venv ..."
        python3 -m venv "$REMOTE_DIR/venv"
        INSTALL_DEPS="1"
    fi
    if [ "$INSTALL_DEPS" = "1" ]; then
        echo "[remote] 安装/更新 Python 依赖..."
        "$REMOTE_DIR/venv/bin/pip" install --upgrade pip -q
        "$REMOTE_DIR/venv/bin/pip" install -e "$REMOTE_DIR"
    fi
fi

if systemctl list-unit-files "${SERVICE_NAME}.service" --no-legend 2>/dev/null | grep -q "${SERVICE_NAME}.service"; then
    echo "[remote] 重启服务 ${SERVICE_NAME}.service ..."
    sudo systemctl restart "${SERVICE_NAME}.service"
    sleep 1
    systemctl is-active "${SERVICE_NAME}.service"
else
    echo "[remote] 提示: 尚未安装 ${SERVICE_NAME}.service，已完成代码同步（跳过服务重启）。"
fi

echo "[remote] 部署完成。"
'@

        $remoteScript = $remoteScript.Replace("__REMOTE_DIR__", $RemoteDir)
        $remoteScript = $remoteScript.Replace("__REPO_URL__", $RepoUrl)
        $remoteScript = $remoteScript.Replace("__BRANCH__", $Branch)
        $remoteScript = $remoteScript.Replace("__SERVICE_NAME__", $ServiceName)
        $remoteScript = $remoteScript.Replace("__INSTALL_DEPS__", $installFlag)
        # 强制转换为 LF，防止 Windows CRLF 导致 Linux bash 报错
        $remoteScript = $remoteScript -replace "`r`n", "`n"

        $remoteScript | ssh $RemoteHost "bash -s"
        if ($LASTEXITCODE -ne 0) { throw "远程部署失败 (exit code: $LASTEXITCODE)" }
        Write-Host "`n全部流程执行成功！" -ForegroundColor Green
    } else {
        Write-Host "`n[2/2] 已跳过服务器部署 (-SkipDeploy)。" -ForegroundColor DarkGray
    }
}
finally {
    Pop-Location
}
