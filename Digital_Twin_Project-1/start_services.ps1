# Start all microservices in separate background processes (Standard Ports)
# 适配新架构: 包含 license-service、用户认证、多用户数据隔离

$ProjectRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $ProjectRoot

# ========== 1. 创建必要的数据目录 ==========
Write-Host "Preparing data directories..." -ForegroundColor Yellow

$DataDirs = @(
    "data\license",
    "data\users",
    "data\patients",
    "data\extracted_data",
    "data\output",
    "data\timeseries_output",
    "data\source_data",
    "data\logs"
)

foreach ($Dir in $DataDirs) {
    if (-not (Test-Path $Dir)) {
        New-Item -ItemType Directory -Path $Dir -Force | Out-Null
        Write-Host "  Created: $Dir" -ForegroundColor Gray
    }
}

# ========== 2. 创建默认 License 文件 ==========
$LicenseFile = "data\license\license.lic"
if (-not (Test-Path $LicenseFile)) {
    Write-Host "Creating default license file..." -ForegroundColor Yellow

    $DefaultLicense = @{
        version = "1.0"
        license_id = "LOCAL-$(Get-Date -Format 'yyyyMMdd')-000001"
        license_type = "local-dev"
        hospital_info = @{
            name = "本地开发环境"
            contact = "Developer"
            phone = ""
        }
        authorization = @{
            max_users = 10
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
            created_by = "local-dev-setup"
            checksum = "local-dev"
        }
        signature = "local-dev-signature"
    }

    $DefaultLicense | ConvertTo-Json -Depth 10 | Out-File -FilePath $LicenseFile -Encoding utf8
    Write-Host "  Created: $LicenseFile" -ForegroundColor Gray
}

# ========== 3. 设置 JWT 密钥 ==========
$EnvFile = ".env"
$JwtSecret = "local-dev-secret-key-change-in-production-please-0123456789"

if (-not (Test-Path $EnvFile)) {
    Write-Host "Creating .env file..." -ForegroundColor Yellow
    @"
JWT_SECRET=$JwtSecret
"@ | Out-File -FilePath $EnvFile -Encoding utf8
    Write-Host "  Created: $EnvFile" -ForegroundColor Gray
} else {
    $EnvContent = Get-Content $EnvFile -Raw
    if ($EnvContent -match 'JWT_SECRET\s*=\s*(.+)') {
        $JwtSecret = $Matches[1].Trim()
    }
}

# ========== 4. 启动各服务（标准端口 8000 系列） ==========
$LicenseServiceUrl = "http://127.0.0.1:8006"
$PatientServiceUrl = "http://127.0.0.1:8003"
$SimulationServiceUrl = "http://127.0.0.1:8001"
$VisualizationServiceUrl = "http://127.0.0.1:8002"
$OcrServiceUrl = "http://127.0.0.1:8004"
$XrayServiceUrl = "http://127.0.0.1:8005"

$ServicesRoot = Join-Path $ProjectRoot "services"

Write-Host "Starting License Service on port 8006..." -ForegroundColor Green
$LicenseDir = Join-Path $ServicesRoot "license-service\src"
Start-Process -FilePath "powershell" -WindowStyle Minimized -ArgumentList @(
    "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command",
    "Set-Location '$LicenseDir'; `$env:JWT_SECRET='$JwtSecret'; `$env:LICENSE_PATH='$(Join-Path $ProjectRoot "data\license\license.lic")'; `$env:DB_PATH='$(Join-Path $ProjectRoot "data\users\users.db")'; python -m uvicorn main:app --host 127.0.0.1 --port 8006 --reload"
)

Write-Host "Starting Patient Service on port 8003..." -ForegroundColor Green
$PatientDir = Join-Path $ServicesRoot "patient-service\src"
Start-Process -FilePath "powershell" -WindowStyle Minimized -ArgumentList @(
    "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command",
    "Set-Location '$PatientDir'; `$env:LICENSE_SERVICE_URL='$LicenseServiceUrl'; `$env:JWT_SECRET='$JwtSecret'; `$env:DB_PATH='$(Join-Path $ProjectRoot "data\patients\patients.db")'; `$env:DATA_DIR_PATH='$(Join-Path $ProjectRoot "extracted_data")'; python -m uvicorn main:app --host 127.0.0.1 --port 8003 --reload"
)

Write-Host "Starting Simulation Service on port 8001..." -ForegroundColor Green
$SimDir = Join-Path $ServicesRoot "simulation-service\src"
Start-Process -FilePath "python" -ArgumentList "-m", "uvicorn", "main:app", "--host", "127.0.0.1", "--port", "8001", "--reload" -WorkingDirectory $SimDir -WindowStyle Minimized

Write-Host "Starting Visualization Service on port 8002..." -ForegroundColor Green
$VizDir = Join-Path $ServicesRoot "visualization-service\src"
Start-Process -FilePath "python" -ArgumentList "-m", "uvicorn", "main:app", "--host", "127.0.0.1", "--port", "8002", "--reload" -WorkingDirectory $VizDir -WindowStyle Minimized

Write-Host "Starting OCR Service on port 8004..." -ForegroundColor Green
$OcrDir = Join-Path $ServicesRoot "ocr-service\src"
Start-Process -FilePath "python" -ArgumentList "-m", "uvicorn", "main:app", "--host", "127.0.0.1", "--port", "8004", "--reload" -WorkingDirectory $OcrDir -WindowStyle Minimized

Write-Host "Starting X-Ray Service on port 8005..." -ForegroundColor Green
$XrayDir = Join-Path $ServicesRoot "xray-analysis-service\src"
Start-Process -FilePath "python" -ArgumentList "-m", "uvicorn", "main:app", "--host", "127.0.0.1", "--port", "8005", "--reload" -WorkingDirectory $XrayDir -WindowStyle Minimized

Write-Host "Starting Report Gateway on port 8000..." -ForegroundColor Green
$GatewayDir = Join-Path $ServicesRoot "report-gateway\src"
Start-Process -FilePath "powershell" -WindowStyle Normal -ArgumentList @(
    "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command",
    "Set-Location '$GatewayDir'; `$env:LICENSE_SERVICE_URL='$LicenseServiceUrl'; `$env:PATIENT_SERVICE_URL='$PatientServiceUrl'; `$env:SIMULATION_SERVICE_URL='$SimulationServiceUrl'; `$env:VISUALIZATION_SERVICE_URL='$VisualizationServiceUrl'; `$env:OCR_SERVICE_URL='$OcrServiceUrl'; `$env:XRAY_SERVICE_URL='$XrayServiceUrl'; `$env:JWT_SECRET='$JwtSecret'; python -m uvicorn main:app --host 127.0.0.1 --port 8000 --reload"
)

Write-Host ""
Write-Host "All services started!" -ForegroundColor Cyan
Write-Host "  Report Gateway:   http://127.0.0.1:8000/" -ForegroundColor White
Write-Host "  Login Page:       http://127.0.0.1:8000/login" -ForegroundColor White
Write-Host "  Admin Console:    http://127.0.0.1:8000/admin" -ForegroundColor White
Write-Host "  Gateway Health:   http://127.0.0.1:8000/health" -ForegroundColor White
Write-Host ""
Write-Host "Default Admin: admin / admin123 (change on first login)" -ForegroundColor Yellow
