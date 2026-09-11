# 彻底重启所有服务
$ProjectRoot = Split-Path -Parent $MyInvocation.MyCommand.Path

$services = @(
    @{Name="License Service"; Port=9006; Dir="$ProjectRoot\services\license-service\src"},
    @{Name="Patient Service"; Port=9013; Dir="$ProjectRoot\services\patient-service\src"},
    @{Name="Simulation Service"; Port=9002; Dir="$ProjectRoot\services\simulation-service\src"},
    @{Name="Visualization Service"; Port=9001; Dir="$ProjectRoot\services\visualization-service\src"},
    @{Name="OCR Service"; Port=9005; Dir="$ProjectRoot\services\ocr-service\src"},
    @{Name="X-Ray Service"; Port=9004; Dir="$ProjectRoot\services\xray-analysis-service\src"},
    @{Name="Report Gateway"; Port=9997; Dir="$ProjectRoot\services\report-gateway\src"}
)

Write-Host "Stopping all services..." -ForegroundColor Red
foreach ($svc in $services) {
    $port = $svc.Port
    $conn = Get-NetTCPConnection -LocalPort $port -ErrorAction SilentlyContinue
    if ($conn) {
        Stop-Process -Id $conn.OwningProcess -Force -ErrorAction SilentlyContinue
        Write-Host "  Stopped port $port"
    }
}

Start-Sleep -Seconds 2

Write-Host "`nStarting all services..." -ForegroundColor Green
foreach ($svc in $services) {
    $name = $svc.Name
    $port = $svc.Port
    $dir = $svc.Dir

    if (-not (Test-Path $dir)) {
        Write-Host "[SKIP] $name - Directory not found: $dir" -ForegroundColor Yellow
        continue
    }

    Write-Host "[START] $name on port $port..." -ForegroundColor White
    Start-Process python -ArgumentList "-m uvicorn main:app --host 127.0.0.1 --port $port" -WorkingDirectory $dir -WindowStyle Hidden
    Start-Sleep -Seconds 2
}

Write-Host "`nDone! All services restarted." -ForegroundColor Green
Write-Host "  Frontend: http://localhost:9997" -ForegroundColor Cyan
Write-Host "  Admin: http://localhost:9997/admin" -ForegroundColor Cyan
