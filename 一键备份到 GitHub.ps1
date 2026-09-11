# ============================================================
# GitHub 自动备份脚本 - 一键执行版
# ============================================================
# 用途：备份 D:\workspace 和 D:\d 到 GitHub
# 仓库：https://github.com/caiyuhen/j_workspace.git
# ============================================================

# 确保执行策略允许脚本运行
$ErrorActionPreference = "Stop"

# 配置参数
$username = "caiyuhen"
$githubToken = "REDACTED_GITHUB_TOKEN"
$workspace = "D:\workspace"
$dDir = "D:\d"
$repo = "https://github.com/caiyuhen/j_workspace.git"

# 检查 Git 是否安装
Write-Host "=== 检查 Git 环境 ===" -ForegroundColor Cyan
$gitVersion = git --version 2>&1
if ($LASTEXITCODE -ne 0) {
    Write-Host "错误：未找到 Git，请先安装 Git for Windows" -ForegroundColor Red
    Write-Host "下载地址：https://git-scm.com/download/win" -ForegroundColor Yellow
    exit 1
}
Write-Host "Git 版本：$gitVersion" -ForegroundColor Green

# 检查工作目录
Write-Host ""
Write-Host "=== 检查目录 ===" -ForegroundColor Cyan
if (-not (Test-Path $workspace)) {
    Write-Host "错误：$workspace 不存在" -ForegroundColor Red
    exit 1
}
Write-Host "工作目录：$workspace ✓" -ForegroundColor Green

# 检查 D:\d
$dExists = Test-Path $dDir
if ($dExists) {
    $dItemCount = (Get-ChildItem -Path $dDir -Recurse -Force | Measure-Object).Count
    Write-Host "D:\d 存在，包含 $dItemCount 个项目" -ForegroundColor Green
} else {
    Write-Host "D:\d 不存在，将只备份 D:\workspace" -ForegroundColor Yellow
}

# 切换到工作目录
Set-Location -Path $workspace
Write-Host ""
Write-Host "=== 开始备份 ===" -ForegroundColor Cyan

# 配置 Git
Write-Host "配置 Git..." -ForegroundColor Yellow
git config core.longpaths true
git config http.postBuffer 524288000
git config http.lowSpeedLimit 0
git config http.lowSpeedTime 999999
git config user.name $username
git config user.email "$username@users.noreply.github.com"

# 设置远程仓库
Write-Host "设置远程仓库..." -ForegroundColor Yellow
$remoteUrl = "https://$username`:$githubToken@github.com/$username/j_workspace.git"
$existingRemote = git remote get-url origin 2>$null
if ($existingRemote) {
    git remote set-url origin $remoteUrl
    Write-Host "更新远程地址" -ForegroundColor Green
} else {
    git remote add origin $remoteUrl
    Write-Host "添加远程地址" -ForegroundColor Green
}

# 拉取最新远程内容
Write-Host "拉取远程最新内容..." -ForegroundColor Yellow
git fetch origin main 2>&1 | Out-Null
Write-Host "远程拉取完成" -ForegroundColor Green

# 尝试合并（如果本地有未推送的提交）
Write-Host "检查并合并远程更改..." -ForegroundColor Yellow
$hasLocalCommits = git log --oneline -1 2>$null
if ($hasLocalCommits) {
    try {
        git merge origin/main --allow-unrelated-histories --no-edit 2>&1 | Out-Null
        Write-Host "合并完成" -ForegroundColor Green
    } catch {
        Write-Host "合并冲突，将使用强制推送" -ForegroundColor Yellow
    }
}

# 如果 D:\d 存在，复制内容
if ($dExists) {
    Write-Host ""
    Write-Host "=== 复制 D:\d 内容 ===" -ForegroundColor Cyan
    $destDir = "$workspace\d_backup"
    
    if (Test-Path $destDir) {
        Write-Host "删除旧的 d_backup..." -ForegroundColor Yellow
        Remove-Item -Path $destDir -Recurse -Force -ErrorAction SilentlyContinue
    }
    
    New-Item -ItemType Directory -Path $destDir -Force | Out-Null
    Write-Host "从 D:\d 复制文件到 d_backup..." -ForegroundColor Yellow
    
    Copy-Item -Path "$dDir\*" -Destination $destDir -Recurse -Force -ErrorAction SilentlyContinue
    
    $newItemCount = (Get-ChildItem -Path $destDir -Recurse -Force | Measure-Object).Count
    Write-Host "复制完成，共 $newItemCount 个项目" -ForegroundColor Green
}

# 检查更改
Write-Host ""
Write-Host "检查 Git 状态..." -ForegroundColor Cyan
$gitStatus = git status --porcelain 2>&1
if (-not $gitStatus -or $gitStatus -match "nothing to commit") {
    Write-Host "没有需要提交的更改！" -ForegroundColor Green
} else {
    $fileCount = ($gitStatus | Measure-Object).Count
    Write-Host "发现 $fileCount 个更改的文件" -ForegroundColor Yellow
    
    # 添加所有更改
    Write-Host "添加文件到暂存区..." -ForegroundColor Yellow
    git add -A --force 2>&1 | Out-Null
    Write-Host "文件已添加" -ForegroundColor Green
    
    # 提交
    $commitDate = Get-Date -Format "yyyy-MM-dd HH:mm:ss"
    $commitMsg = "自动备份：$commitDate"
    Write-Host "创建提交：$commitMsg" -ForegroundColor Yellow
    
    $commitResult = git commit -m "$commitMsg" 2>&1
    if ($LASTEXITCODE -ne 0) {
        Write-Host "提交失败：$commitResult" -ForegroundColor Red
        exit 1
    }
    Write-Host "提交成功！" -ForegroundColor Green
}

# 推送到 GitHub
Write-Host ""
Write-Host "推送到 GitHub..." -ForegroundColor Cyan
$pushResult = git push --force origin main 2>&1

if ($LASTEXITCODE -eq 0) {
    Write-Host ""
    Write-Host "========================================" -ForegroundColor Green
    Write-Host "✓ 备份成功！" -ForegroundColor Green
    Write-Host "仓库：$repo" -ForegroundColor Green
    Write-Host "分支：main" -ForegroundColor Green
    Write-Host "========================================" -ForegroundColor Green
} else {
    Write-Host ""
    Write-Host "========================================" -ForegroundColor Red
    Write-Host "✗ 推送失败！" -ForegroundColor Red
    Write-Host "错误信息：$pushResult" -ForegroundColor Red
    Write-Host "========================================" -ForegroundColor Red
    exit 1
}

Write-Host ""
Write-Host "操作完成！" -ForegroundColor Cyan
