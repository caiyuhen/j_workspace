# Start all services with correct ports
$services = @(
    @{Name="License Service"; Port=9006; Dir="d:\worksl\clean\Digital_Twin_Project\services\license-service\src"},
    @{Name="Patient Service"; Port=9013; Dir="d:\worksl\clean\Digital_Twin_Project\services\patient-service\src"},
    @{Name="Simulation Service"; Port=9002; Dir="d:\worksl\clean\Digital_Twin_Project\services\simulation-service\src"},
    @{Name="Visualization Service"; Port=9001; Dir="d:\worksl\clean\Digital_Twin_Project\services\visualization-service\src"},
    @{Name="OCR Service"; Port=9004; Dir="d:\worksl\clean\Digital_Twin_Project\services\ocr-service\src"},
    @{Name="X-Ray Service"; Port=9005; Dir="d:\worksl\clean\Digital_Twin_Project\services\xray-analysis-service\src"},
    @{Name="Report Gateway"; Port=9997; Dir="d:\worksl\clean\Digital_Twin_Project\services\report-gateway\src"}
)

Write-Host "Starting all services..." -ForegroundColor Green

foreach ($svc in $services) {
    $name = $svc.Name
    $port = $svc.Port
    $dir = $svc.Dir

    # Check if directory exists
    if (-not (Test-Path $dir)) {
        Write-Host "[SKIP] $name - Directory not found: $dir" -ForegroundColor Yellow
        continue
    }

    # Check if port is already in use
    $conn = Get-NetTCPConnection -LocalPort $port -ErrorAction SilentlyContinue
    if ($conn) {
        Write-Host "[OK] $name already running on port $port" -ForegroundColor Cyan
        continue
    }

    # Start the service
    Write-Host "[START] $name on port $port..." -ForegroundColor White
    Start-Process python -ArgumentList "-m uvicorn main:app --host 0.0.0.0 --port $port" -WorkingDirectory $dir -WindowStyle Hidden
    Start-Sleep -Seconds 2
}

Write-Host "`nDone! Services status:" -ForegroundColor Green
Write-Host "  - Frontend: http://localhost:9997" -ForegroundColor Cyan
Write-Host "  - Admin: http://localhost:9997/admin" -ForegroundColor Cyan
