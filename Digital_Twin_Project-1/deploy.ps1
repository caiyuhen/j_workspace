# deploy.ps1
# 部署脚本 - Windows版本

param(
    [string]$Action = "start"
)

Write-Host "========================================" -ForegroundColor Green
Write-Host "脊柱数字孪生系统 - 部署工具" -ForegroundColor Green
Write-Host "========================================" -ForegroundColor Green

function Create-DataDirectories {
    Write-Host "创建数据目录..." -ForegroundColor Yellow
    
    $DataDirs = @(
        "data\license",
        "data\users",
        "data\patients",
        "data\extracted_data",
        "data\output",
        "data\timeseries_output",
        "data\source_data",
        "data\logs",
        "backup"
    )
    
    foreach ($Dir in $DataDirs) {
        if (-not (Test-Path $Dir)) {
            New-Item -ItemType Directory -Path $Dir -Force | Out-Null
            Write-Host "  创建: $Dir" -ForegroundColor Gray
        }
    }
}

function Create-EnvFile {
    $EnvFile = ".env"
    if (-not (Test-Path $EnvFile)) {
        Write-Host "创建环境配置文件..." -ForegroundColor Yellow
        
        # 生成随机JWT密钥
        $JwtSecret = -join ((65..90) + (97..122) + (48..57) | Get-Random -Count 32 | ForEach-Object {[char]$_})
        
        @"
# JWT密钥（请修改为安全的随机字符串）
JWT_SECRET=$JwtSecret
"@ | Out-File -FilePath $EnvFile -Encoding utf8
        
        Write-Host "  已创建 .env 文件" -ForegroundColor Gray
        Write-Host "  JWT密钥已自动生成" -ForegroundColor Gray
    }
}

function Create-DefaultLicense {
    $LicenseFile = "data\license\license.lic"
    if (-not (Test-Path $LicenseFile)) {
        Write-Host "创建默认License文件..." -ForegroundColor Yellow
        
        $DefaultLicense = @{
            version = "1.0"
            license_id = "DEMO-$(Get-Date -Format 'yyyyMMdd')-000001"
            license_type = "demo"
            hospital_info = @{
                name = "演示医院"
                contact = "演示"
                phone = "00000000000"
            }
            authorization = @{
                max_users = 5
                valid_from = (Get-Date -Format "yyyy-MM-dd")
                valid_until = "2099-12-31"
                features = @("ocr", "xray", "simulation", "visualization")
            }
            hardware_binding = @{
                cpu_id_hash = ""
                mac_hash = ""
                disk_hash = ""
                combined_hash = ""
            }
            metadata = @{
                created_at = (Get-Date -Format "yyyy-MM-ddTHH:mm:ssZ")
                created_by = "演示系统"
                checksum = "demo"
            }
            signature = "demo-signature"
        }
        
        $DefaultLicense | ConvertTo-Json -Depth 10 | Out-File -FilePath $LicenseFile -Encoding utf8
        Write-Host "  已创建演示License: $LicenseFile" -ForegroundColor Gray
    }
}

switch ($Action.ToLower()) {
    "start" {
        Create-DataDirectories
        Create-EnvFile
        Create-DefaultLicense
        
        Write-Host "启动服务..." -ForegroundColor Yellow
        docker-compose up -d
        
        Write-Host "========================================" -ForegroundColor Green
        Write-Host "服务已启动！" -ForegroundColor Green
        Write-Host "访问地址: http://localhost:8080" -ForegroundColor Cyan
        Write-Host "登录页面: http://localhost:8080/login" -ForegroundColor Cyan
        Write-Host "管理员页面: http://localhost:8080/admin" -ForegroundColor Cyan
        Write-Host "默认管理员账号: admin / admin123" -ForegroundColor Yellow
        Write-Host "========================================" -ForegroundColor Green
    }
    
    "stop" {
        Write-Host "停止服务..." -ForegroundColor Yellow
        docker-compose down
        Write-Host "服务已停止" -ForegroundColor Green
    }
    
    "restart" {
        Write-Host "重启服务..." -ForegroundColor Yellow
        docker-compose down
        docker-compose up -d
        Write-Host "服务已重启" -ForegroundColor Green
    }
    
    "build" {
        Write-Host "构建Docker镜像..." -ForegroundColor Yellow
        docker-compose build
        Write-Host "构建完成" -ForegroundColor Green
    }
    
    "logs" {
        docker-compose logs -f
    }
    
    "status" {
        docker-compose ps
    }
    
    "backup" {
        & ".\backup_data.ps1"
    }
    
    default {
        Write-Host "用法: .\deploy.ps1 -Action <start|stop|restart|build|logs|status|backup>" -ForegroundColor Yellow
        Write-Host ""
        Write-Host "  start   - 启动服务"
        Write-Host "  stop    - 停止服务"
        Write-Host "  restart - 重启服务"
        Write-Host "  build   - 构建Docker镜像"
        Write-Host "  logs    - 查看日志"
        Write-Host "  status  - 查看状态"
        Write-Host "  backup  - 备份数据"
    }
}
