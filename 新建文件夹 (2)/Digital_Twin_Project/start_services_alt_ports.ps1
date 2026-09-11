param(
    [switch]$NoHealthCheck
)

$ProjectRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $ProjectRoot

$ErrorActionPreference = "Stop"
$ServicesRoot = Join-Path $ProjectRoot "services"
$JwtSecret = "local-dev-secret-key"
$LicenseFile = Join-Path $ProjectRoot "data\license\license.lic"
$LicenseDb = Join-Path $ProjectRoot "data\users\users.db"
$PatientDb = Join-Path $ProjectRoot "data\patients\patients.db"
$ExtractedDataDir = Join-Path $ProjectRoot "extracted_data"
$Processes = @()

function Ensure-Directory {
    param([string]$Path)

    if (-not (Test-Path $Path)) {
        New-Item -ItemType Directory -Path $Path -Force | Out-Null
    }
}

function Ensure-DefaultLicense {
    param([string]$Path)

    if (Test-Path $Path) {
        return
    }

    $defaultLicense = @{
        version = "1.0"
        license_id = "LOCAL-DEV-$(Get-Date -Format 'yyyyMMdd')-0001"
        license_type = "local-dev"
        hospital_info = @{
            name = "Local Development"
            contact = "Developer"
            phone = ""
        }
        authorization = @{
            max_users = 10
            valid_from = (Get-Date -Format "yyyy-MM-dd")
            valid_until = "2099-12-31"
            features = @("ocr", "xray", "simulation", "visualization")
        }
        signature = "local-dev"
    }
    $defaultLicense | ConvertTo-Json -Depth 10 | Set-Content -Path $Path -Encoding UTF8
}

function Start-ServiceInstance {
    param(
        [string]$Name,
        [string]$SrcDir,
        [int]$Port,
        [hashtable]$EnvVars
    )

    $listeningProcess = Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue |
        Select-Object -First 1 -ExpandProperty OwningProcess
    if ($listeningProcess) {
        Write-Host "  [SKIP] $Name already listening on $Port (PID: $listeningProcess)" -ForegroundColor Yellow
        return $null
    }

    $commands = @("Set-Location '$SrcDir'")
    foreach ($key in $EnvVars.Keys) {
        $value = [string]$EnvVars[$key]
        $escapedValue = $value.Replace("'", "''")
        $commands += "Set-Item -Path Env:$key -Value '$escapedValue'"
    }
    $commands += "python -m uvicorn main:app --host 127.0.0.1 --port $Port"

    $proc = Start-Process -FilePath "powershell" -WindowStyle Hidden -ArgumentList @(
        "-NoProfile",
        "-ExecutionPolicy",
        "Bypass",
        "-Command",
        ([string]::Join("; ", $commands))
    ) -PassThru

    Write-Host "  [START] $Name on port $Port (PID: $($proc.Id))" -ForegroundColor Green
    return $proc
}

function Test-ServiceHealth {
    param(
        [string]$Name,
        [string]$Url
    )

    for ($attempt = 1; $attempt -le 8; $attempt++) {
        try {
            $response = Invoke-WebRequest -Uri $Url -UseBasicParsing -TimeoutSec 5
            if ($response.StatusCode -eq 200) {
                Write-Host "  [OK] $Name -> $Url" -ForegroundColor Green
                return $true
            }
        }
        catch {
            Start-Sleep -Seconds 1
        }
    }

    Write-Host "  [FAIL] $Name -> $Url" -ForegroundColor Red
    return $false
}

Write-Host "==========================================" -ForegroundColor Cyan
Write-Host " Starting Services (Alt Ports: 9000-9006)" -ForegroundColor Cyan
Write-Host "==========================================" -ForegroundColor Cyan

@(
    (Join-Path $ProjectRoot "data\license"),
    (Join-Path $ProjectRoot "data\users"),
    (Join-Path $ProjectRoot "data\patients"),
    (Join-Path $ProjectRoot "data\extracted_data"),
    (Join-Path $ProjectRoot "data\output"),
    (Join-Path $ProjectRoot "data\logs"),
    $ExtractedDataDir
) | ForEach-Object { Ensure-Directory -Path $_ }

Ensure-DefaultLicense -Path $LicenseFile

$licenseServiceUrl = "http://127.0.0.1:9006"
$patientServiceUrl = "http://127.0.0.1:9003"
$simulationServiceUrl = "http://127.0.0.1:9001"
$visualizationServiceUrl = "http://127.0.0.1:9002"
$ocrServiceUrl = "http://127.0.0.1:9005"
$xrayServiceUrl = "http://127.0.0.1:9004"

Write-Host ""
Write-Host "Starting services..." -ForegroundColor Cyan
$proc = Start-ServiceInstance -Name "License Service" -SrcDir (Join-Path $ServicesRoot "license-service\src") -Port 9006 -EnvVars @{
    JWT_SECRET = $JwtSecret
    LICENSE_SERVICE_DB_PATH = $LicenseDb
    LICENSE_SERVICE_LICENSE_PATH = $LicenseFile
}
if ($proc) { $Processes += $proc }
Start-Sleep -Seconds 1

$proc = Start-ServiceInstance -Name "Patient Service" -SrcDir (Join-Path $ServicesRoot "patient-service\src") -Port 9003 -EnvVars @{
    LICENSE_SERVICE_URL = $licenseServiceUrl
    JWT_SECRET = $JwtSecret
    PATIENT_SERVICE_DB_PATH = $PatientDb
    DATA_DIR_PATH = $ExtractedDataDir
}
if ($proc) { $Processes += $proc }
Start-Sleep -Seconds 1

$proc = Start-ServiceInstance -Name "Simulation Service" -SrcDir (Join-Path $ServicesRoot "simulation-service\src") -Port 9001 -EnvVars @{}
if ($proc) { $Processes += $proc }
Start-Sleep -Seconds 1

$proc = Start-ServiceInstance -Name "Visualization Service" -SrcDir (Join-Path $ServicesRoot "visualization-service\src") -Port 9002 -EnvVars @{}
if ($proc) { $Processes += $proc }
Start-Sleep -Seconds 1

$proc = Start-ServiceInstance -Name "OCR Service" -SrcDir (Join-Path $ServicesRoot "ocr-service\src") -Port 9005 -EnvVars @{}
if ($proc) { $Processes += $proc }
Start-Sleep -Seconds 1

$proc = Start-ServiceInstance -Name "X-Ray Service" -SrcDir (Join-Path $ServicesRoot "xray-analysis-service\src") -Port 9004 -EnvVars @{}
if ($proc) { $Processes += $proc }
Start-Sleep -Seconds 1

$proc = Start-ServiceInstance -Name "Gateway" -SrcDir (Join-Path $ServicesRoot "report-gateway\src") -Port 9000 -EnvVars @{
    LICENSE_SERVICE_URL = $licenseServiceUrl
    PATIENT_SERVICE_URL = $patientServiceUrl
    SIMULATION_SERVICE_URL = $simulationServiceUrl
    VISUALIZATION_SERVICE_URL = $visualizationServiceUrl
    OCR_SERVICE_URL = $ocrServiceUrl
    XRAY_SERVICE_URL = $xrayServiceUrl
    JWT_SECRET = $JwtSecret
}
if ($proc) { $Processes += $proc }

$allHealthy = $true
if (-not $NoHealthCheck) {
    Write-Host ""
    Write-Host "Running health checks..." -ForegroundColor Cyan
    $healthTargets = [ordered]@{
        "Gateway" = "http://127.0.0.1:9000/health"
        "License" = "http://127.0.0.1:9006/health"
        "Patient" = "http://127.0.0.1:9003/health"
        "Simulation" = "http://127.0.0.1:9001/health"
        "Visualization" = "http://127.0.0.1:9002/health"
        "OCR" = "http://127.0.0.1:9005/health"
        "X-Ray" = "http://127.0.0.1:9004/health"
    }

    foreach ($entry in $healthTargets.GetEnumerator()) {
        if (-not (Test-ServiceHealth -Name $entry.Key -Url $entry.Value)) {
            $allHealthy = $false
        }
    }
}

Write-Host ""
Write-Host "Main Gateway:  http://127.0.0.1:9000/" -ForegroundColor White
Write-Host "Login Page:    http://127.0.0.1:9000/login" -ForegroundColor White
Write-Host "Admin Console: http://127.0.0.1:9000/admin" -ForegroundColor White
Write-Host "Default Admin: admin / admin123" -ForegroundColor Yellow

if (-not $allHealthy) {
    Write-Warning "Some services did not report healthy status."
}

Write-Host "Press Ctrl+C to stop all services." -ForegroundColor Gray

try {
    while ($true) {
        Start-Sleep -Seconds 60
    }
}
finally {
    Write-Host "Stopping all services..." -ForegroundColor Cyan
    foreach ($proc in $Processes) {
        if ($proc -and -not $proc.HasExited) {
            Stop-Process -Id $proc.Id -Force -ErrorAction SilentlyContinue
        }
    }
    Write-Host "All services stopped." -ForegroundColor Green
}
