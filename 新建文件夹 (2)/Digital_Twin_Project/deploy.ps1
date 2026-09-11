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
        "data\uploads",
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

function Create-EncryptedLicense {
    $LicenseFile = "data\license\license.lic"
    if (-not (Test-Path $LicenseFile)) {
        Write-Host "创建默认License文件（加密格式）..." -ForegroundColor Yellow
        
        $pythonCmd = Get-Command python -ErrorAction SilentlyContinue
        if ($pythonCmd) {
            $pythonCode = @"
import json
import base64
from cryptography.fernet import Fernet
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC
from cryptography.hazmat.primitives import hashes

def get_fernet_key(password: str) -> bytes:
    kdf = PBKDF2HMAC(
        algorithm=hashes.SHA256(),
        length=32,
        salt=b"SpineDigitalTwinLicenseSalt2024",
        iterations=100000,
    )
    return base64.urlsafe_b64encode(kdf.derive(password.encode()))

lic = {
    "version": "1.0",
    "license_id": "DEMO-DOCKER-000001",
    "license_type": "demo",
    "hospital_info": {
        "name": "演示医院",
        "contact": "演示",
        "phone": "00000000000"
    },
    "authorization": {
        "max_users": 10,
        "valid_from": "2024-01-01",
        "valid_until": "2099-12-31",
        "features": ["ocr", "xray", "simulation", "visualization"]
    },
    "signature": "demo-license"
}

key = get_fernet_key("SpineDigitalTwin2024LicenseSecretKey32B!")
fernet = Fernet(key)
encrypted = fernet.encrypt(json.dumps(lic, ensure_ascii=False).encode('utf-8'))

with open(r"data\license\license.lic", "w", encoding="utf-8") as f:
    f.write(encrypted.decode('utf-8'))

print("  已创建加密演示License")
"@
            $pythonCode | python
        } else {
            Write-Host "  警告: 未找到 Python，请手动上传加密的 License 文件到 data\license\license.lic" -ForegroundColor Red
        }
    }
}

switch ($Action.ToLower()) {
    "start" {
        Create-DataDirectories
        Create-EncryptedLicense
        
        Write-Host "启动服务..." -ForegroundColor Yellow
        docker compose up -d
        
        Write-Host "========================================" -ForegroundColor Green
        Write-Host "服务已启动！" -ForegroundColor Green
        Write-Host "访问地址: http://localhost:9997" -ForegroundColor Cyan
        Write-Host "管理员页面: http://localhost:9997/admin" -ForegroundColor Cyan
        Write-Host "默认管理员账号: admin / admin123" -ForegroundColor Yellow
        Write-Host "========================================" -ForegroundColor Green
        Write-Host ""
        Write-Host "提示:" -ForegroundColor Yellow
        Write-Host "  首次访问请先完成系统初始化（自动生成 RSA 密钥）"
        Write-Host "  如需对接外部系统，请在管理员页面配置外部公钥"
    }
    
    "stop" {
        Write-Host "停止服务..." -ForegroundColor Yellow
        docker compose down
        Write-Host "服务已停止" -ForegroundColor Green
    }
    
    "restart" {
        Write-Host "重启服务..." -ForegroundColor Yellow
        docker compose down
        docker compose up -d
        Write-Host "服务已重启" -ForegroundColor Green
    }
    
    "build" {
        Write-Host "构建Docker镜像..." -ForegroundColor Yellow
        docker compose build
        Write-Host "构建完成" -ForegroundColor Green
    }
    
    "logs" {
        docker compose logs -f
    }
    
    "status" {
        docker compose ps
    }
    
    "update" {
        Write-Host "更新服务..." -ForegroundColor Yellow
        docker compose pull
        docker compose up -d
        Write-Host "更新完成" -ForegroundColor Green
    }
    
    default {
        Write-Host "用法: .\deploy.ps1 -Action <start|stop|restart|build|logs|status|update>" -ForegroundColor Yellow
        Write-Host ""
        Write-Host "  start   - 启动服务"
        Write-Host "  stop    - 停止服务"
        Write-Host "  restart - 重启服务"
        Write-Host "  build   - 构建Docker镜像"
        Write-Host "  logs    - 查看日志"
        Write-Host "  status  - 查看状态"
        Write-Host "  update  - 更新并重启服务"
    }
}
