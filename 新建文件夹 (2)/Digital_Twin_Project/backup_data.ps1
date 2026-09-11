# backup_data.ps1
# 数据备份脚本 - Windows版本

param(
    [string]$BackupPath = ".\backup",
    [int]$KeepDays = 7
)

Write-Host "========================================" -ForegroundColor Green
Write-Host "数据备份工具" -ForegroundColor Green
Write-Host "========================================" -ForegroundColor Green

$Timestamp = Get-Date -Format "yyyyMMdd_HHmmss"
$BackupDir = Join-Path $BackupPath $Timestamp

# 创建备份目录
New-Item -ItemType Directory -Path $BackupDir -Force | Out-Null

# 备份数据目录
$DataDirs = @(
    "data\users",
    "data\patients",
    "data\license",
    "data\extracted_data",
    "data\output",
    "data\timeseries_output",
    "data\source_data",
    "data\logs"
)

$BackupCount = 0

foreach ($Dir in $DataDirs) {
    if (Test-Path $Dir) {
        $Dest = Join-Path $BackupDir $Dir
        Copy-Item -Path $Dir -Destination $Dest -Recurse -Force
        Write-Host "已备份: $Dir" -ForegroundColor Yellow
        $BackupCount++
    }
}

if ($BackupCount -eq 0) {
    Write-Host "警告: 没有找到需要备份的数据目录" -ForegroundColor Red
    Remove-Item -Path $BackupDir -Force
    exit 1
}

# 创建压缩包
$ZipFile = Join-Path $BackupPath "backup_$Timestamp.zip"
Compress-Archive -Path $BackupDir -DestinationPath $ZipFile -Force

# 删除临时目录
Remove-Item -Path $BackupDir -Recurse -Force

# 清理旧备份（保留最近N天）
$CutoffDate = (Get-Date).AddDays(-$KeepDays)
Get-ChildItem -Path $BackupPath -Filter "backup_*.zip" | 
    Where-Object { $_.LastWriteTime -lt $CutoffDate } | 
    ForEach-Object {
        Remove-Item $_.FullName -Force
        Write-Host "已删除旧备份: $($_.Name)" -ForegroundColor Gray
    }

Write-Host "========================================" -ForegroundColor Green
Write-Host "备份完成！" -ForegroundColor Green
Write-Host "备份文件: $ZipFile" -ForegroundColor Cyan
$BackupSize = (Get-Item $ZipFile).Length / 1MB
Write-Host "备份大小: $([math]::Round($BackupSize, 2)) MB" -ForegroundColor Cyan
Write-Host "保留天数: $KeepDays 天" -ForegroundColor Gray
Write-Host "========================================" -ForegroundColor Green
