# Start all microservices in separate background processes (Alt Ports: 9000-9006)
$ProjectRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $ProjectRoot

Write-Host "==========================================" -ForegroundColor Cyan
Write-Host " Starting Services (Alt Ports: 9000-9006)" -ForegroundColor Cyan
Write-Host "==========================================" -ForegroundColor Cyan

# ========== 创建数据目录 ==========
$DataDirs = @(
    "data\license",
    "data\users",
    "data\patients",
    "data\extracted_data",
    "data\output",
    "data\logs"
)
foreach ($Dir in $DataDirs) {
    if (-not (Test-Path $Dir)) {
        New-Item -ItemType Directory -Path $Dir -Force | Out-Null
    }
}

# ========== 创建默认 License 文件 ==========
$LicenseFile = "data\license\license.lic"
if (-not (Test-Path $LicenseFile)) {
    $DefaultLicense = @{
        version = "1.0"
        license_id = "LOCAL-DEV-$(Get-Date -Format 'yyyyMMdd')-0001"
        license_type = "local-dev"
        hospital_info = @{name = "本地开发环境"; contact = "Developer"; phone = ""}
        authorization = @{
            max_users = 10
            valid_from = (Get-Date -Format "yyyy-MM-dd")
            valid_until = "2099-12-31"
            features = @("ocr", "xray", "simulation", "visualization")
        }
        signature = "local-dev"
    }
    $DefaultLicense | ConvertTo-Json -Depth 10 | Out-File -FilePath $LicenseFile -Encoding utf8
    Write-Host "Created default license: $LicenseFile" -ForegroundColor Green
}

# ========== 环境变量设置 ==========
$JwtSecret = "local-dev-secret-key-$(Get-Date -Format 'yyyyMMdd')"
$Env:JWT_SECRET = $JwtSecret
# 清除可能冲突的环境变量
Remove-Item Env:DB_PATH -ErrorAction SilentlyContinue
# 服务地址
$Env:LICENSE_SERVICE_URL = "http://127.0.0.1:9006"
$Env:PATIENT_SERVICE_URL = "http://127.0.0.1:9003"
$Env:SIMULATION_SERVICE_URL = "http://127.0.0.1:9001"
$Env:VISUALIZATION_SERVICE_URL = "http://127.0.0.1:9002"
$Env:OCR_SERVICE_URL = "http://127.0.0.1:9004"
$Env:XRAY_SERVICE_URL = "http://127.0.0.1:9005"

# ========== 启动函数 ==========
function Start-ServiceInstance {
    param(
        [string]$Name, [string]$SrcDir, [int]$Port)
    $PythonPath = (Get-Command python -ErrorAction SilentlyContinue | Select-Object -ExpandProperty Source
    if (-not $PythonPath) { $PythonPath = "python" }
    $Process = Start-Process -FilePath $PythonPath `
        -ArgumentList @("-m", "uvicorn", "main:app", "--host", "127.0.0.1", "--port", $Port, "--port", $Port) `
        -WindowStyle Hidden `
        -WorkingDirectory $SrcDir -PassThru
    Write-Host " [$Name] port $Port (PID: $($Process.Id))" -ForegroundColor Green
    return $Process
}

# ========== 启动各服务 ==========
$Services = @()

Write-Host ""
Write-Host "Starting services..." -ForegroundColor Cyan
$Services += Start-ServiceInstance -Name "License" -SrcDir "$ProjectRoot\services\license-service\src" -Port 9006
Start-Sleep -Seconds 1
$Services += Start-ServiceInstance -Name "Patient" -SrcDir "$ProjectRoot\services\patient-service\src" -Port 9003
Start-Sleep -Seconds 1
$Services += Start-ServiceInstance -Name "Simulation" -SrcDir "$ProjectRoot\services\simulation-service\src" -Port 9001
Start-Sleep -Seconds 1
$Services += Start-ServiceInstance -Name "Visualization" -SrcDir "$ProjectRoot\services\visualization-service\src" -Port 9002
Start-Sleep -Seconds 1
$Services += Start-ServiceInstance -Name "OCR" -SrcDir "$ProjectRoot\services\ocr-service\src" -Port 9004
Start-Sleep -Seconds 1
$Services += Start-ServiceInstance -Name "X-Ray" -SrcDir "$ProjectRoot\services\xray-analysis-service\src" -Port 9005
Start-Sleep -Seconds 2
$Services += Start-ServiceInstance -Name "Gateway" -SrcDir "$ProjectRoot\services\report-gateway\src" -Port 9000

# ========== 健康检查 ==========
Write-Host ""
Write-Host "Waiting for services to be ready..." -ForegroundColor Cyan
Start-Sleep -Seconds 3

$AllOk = $true
$URls = @{
    "Gateway" = "http://127.0.0.1:9000/health"
    "License" = "http://127.0.0.1:9006/health"
    "Patient" = "http://127.0.0.1:9003/health"
    "Simulation" = "http://127.0.0.1:9001/health"
    "Visualization" = "http://127.0.0.1:9002/health"
    "OCR" = "http://127.0.0.1:9004/health"
    "X-Ray" = "http://127.0.0.1:9005/health"
}
foreach ($Key in $URls.Keys) {
    $Ok = $false
    for ($i = 0; $i -lt 5; $i++) {
        try {
            $r = Invoke-WebRequest -Uri $URls[$Key] -TimeoutSec 3 -UseBasicParsing
            if ($r.StatusCode -eq 200) { $Ok = $true; break }
        } catch { }
        Start-Sleep -Seconds 1
    }
    $Status = if ($Ok) { "OK" } else { "FAIL"; $AllOk = $false }
    Write-Host "  [$Status] $($Key + ":" + $URls[$Key])" -ForegroundColor $(if ($Ok) { "Green" } else { "Red" }
}

Write-Host ""
Write-Host "==========================================" -ForegroundColor Cyan
Write-Host " Main Gateway:  http://127.0.0.1:9000/ -ForegroundColor White
Write-Host " Login Page:    http://127.0.0.1:9000/login" -ForegroundColor White
Write-Host " Admin Console: http://127.0.0.1:9000/admin" -ForegroundColor White
Write-Host ""
Write-Host " Default Admin: admin / admin123" -ForegroundColor Yellow
Write-Host " (Change password on first login." -ForegroundColor Gray
Write-Host "==========================================" -ForegroundColor Cyan
Write-Host ""
if (-not $AllOk) {
    Write-Host "WARNING: Some services failed to start." -ForegroundColor Red
}
Write-Host "Press Ctrl+C to stop all services." -ForegroundColor Gray

# 保持运行
try {
    while ($true) { Start-Sleep -Seconds 60 }
} finally {
    Write-Host "Stopping all services..." -ForegroundColor Cyan
    foreach ($Svc in $Services) {
        if (-not $Svc.HasExited) {
            Stop-Process -Id $Svc.Id -Force -ErrorAction SilentlyContinue
        }
    }
    Write-Host "All services stopped." -ForegroundColor Green
}
