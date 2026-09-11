# ============================================================
# GitHub Auto Backup Script
# Purpose: Backup D:\workspace and D:\d to GitHub
# Repository: https://github.com/caiyuhen/j_workspace.git
# ============================================================

$ErrorActionPreference = "Stop"

# Configuration
$username = "caiyuhen"
$githubToken = "REDACTED_GITHUB_TOKEN"
$workspace = "D:\workspace"
$dDir = "D:\d"
$repo = "https://github.com/caiyuhen/j_workspace.git"

# Check Git installation
Write-Host "=== Checking Git Environment ===" -ForegroundColor Cyan
$gitVersion = git --version 2>&1
if ($LASTEXITCODE -ne 0) {
    Write-Host "ERROR: Git not found. Please install Git for Windows." -ForegroundColor Red
    Write-Host "Download: https://git-scm.com/download/win" -ForegroundColor Yellow
    exit 1
}
Write-Host "Git version: $gitVersion" -ForegroundColor Green

# Check directories
Write-Host ""
Write-Host "=== Checking Directories ===" -ForegroundColor Cyan
if (-not (Test-Path $workspace)) {
    Write-Host "ERROR: $workspace does not exist" -ForegroundColor Red
    exit 1
}
Write-Host "Working directory: $workspace OK" -ForegroundColor Green

$dExists = Test-Path $dDir
if ($dExists) {
    $dItemCount = (Get-ChildItem -Path $dDir -Recurse -Force | Measure-Object).Count
    Write-Host "D:\d exists with $dItemCount items" -ForegroundColor Green
} else {
    Write-Host "D:\d does not exist, will only backup D:\workspace" -ForegroundColor Yellow
}

# Change to working directory
Set-Location -Path $workspace
Write-Host ""
Write-Host "=== Starting Backup ===" -ForegroundColor Cyan

# Configure Git
Write-Host "Configuring Git..." -ForegroundColor Yellow
git config core.longpaths true
git config http.postBuffer 524288000
git config http.lowSpeedLimit 0
git config http.lowSpeedTime 999999
git config user.name $username
git config user.email "$username@users.noreply.github.com"

# Set remote repository
Write-Host "Setting remote repository..." -ForegroundColor Yellow
$remoteUrl = "https://$username`:$githubToken@github.com/$username/j_workspace.git"
$existingRemote = git remote get-url origin 2>$null
if ($existingRemote) {
    git remote set-url origin $remoteUrl
    Write-Host "Updated remote URL" -ForegroundColor Green
} else {
    git remote add origin $remoteUrl
    Write-Host "Added remote URL" -ForegroundColor Green
}

# Fetch latest remote content
Write-Host "Fetching latest from remote..." -ForegroundColor Yellow
git fetch origin main 2>&1 | Out-Null
Write-Host "Remote fetch complete" -ForegroundColor Green

# Try to merge remote changes
Write-Host "Checking and merging remote changes..." -ForegroundColor Yellow
$hasLocalCommits = git log --oneline -1 2>$null
if ($hasLocalCommits) {
    try {
        git merge origin/main --allow-unrelated-histories --no-edit 2>&1 | Out-Null
        Write-Host "Merge complete" -ForegroundColor Green
    } catch {
        Write-Host "Merge conflicts, will use force push" -ForegroundColor Yellow
    }
}

# If D:\d exists, copy content
if ($dExists) {
    Write-Host ""
    Write-Host "=== Copying D:\d Content ===" -ForegroundColor Cyan
    $destDir = "$workspace\d_backup"
    
    if (Test-Path $destDir) {
        Write-Host "Removing old d_backup..." -ForegroundColor Yellow
        Remove-Item -Path $destDir -Recurse -Force -ErrorAction SilentlyContinue
    }
    
    New-Item -ItemType Directory -Path $destDir -Force | Out-Null
    Write-Host "Copying files from D:\d to d_backup..." -ForegroundColor Yellow
    
    Copy-Item -Path "$dDir\*" -Destination $destDir -Recurse -Force -ErrorAction SilentlyContinue
    
    $newItemCount = (Get-ChildItem -Path $destDir -Recurse -Force | Measure-Object).Count
    Write-Host "Copy complete: $newItemCount items" -ForegroundColor Green
}

# Check changes
Write-Host ""
Write-Host "Checking Git status..." -ForegroundColor Cyan
$gitStatus = git status --porcelain 2>&1
if (-not $gitStatus -or $gitStatus -match "nothing to commit") {
    Write-Host "No changes to commit!" -ForegroundColor Green
} else {
    $fileCount = ($gitStatus | Measure-Object).Count
    Write-Host "Found $fileCount changed files" -ForegroundColor Yellow
    
    # Add all changes
    Write-Host "Adding files to staging area..." -ForegroundColor Yellow
    git add -A --force 2>&1 | Out-Null
    Write-Host "Files added" -ForegroundColor Green
    
    # Commit
    $commitDate = Get-Date -Format "yyyy-MM-dd HH:mm:ss"
    $commitMsg = "Auto backup: $commitDate"
    Write-Host "Creating commit: $commitMsg" -ForegroundColor Yellow
    
    $commitResult = git commit -m "$commitMsg" 2>&1
    if ($LASTEXITCODE -ne 0) {
        Write-Host "Commit failed: $commitResult" -ForegroundColor Red
        exit 1
    }
    Write-Host "Commit successful!" -ForegroundColor Green
}

# Push to GitHub
Write-Host ""
Write-Host "Pushing to GitHub..." -ForegroundColor Cyan
$pushResult = git push --force origin main 2>&1

if ($LASTEXITCODE -eq 0) {
    Write-Host ""
    Write-Host "========================================" -ForegroundColor Green
    Write-Host "SUCCESS! Backup complete." -ForegroundColor Green
    Write-Host "Repository: $repo" -ForegroundColor Green
    Write-Host "Branch: main" -ForegroundColor Green
    Write-Host "========================================" -ForegroundColor Green
} else {
    Write-Host ""
    Write-Host "========================================" -ForegroundColor Red
    Write-Host "FAILED! Push error." -ForegroundColor Red
    Write-Host "Error: $pushResult" -ForegroundColor Red
    Write-Host "========================================" -ForegroundColor Red
    exit 1
}

Write-Host ""
Write-Host "Operation complete!" -ForegroundColor Cyan
