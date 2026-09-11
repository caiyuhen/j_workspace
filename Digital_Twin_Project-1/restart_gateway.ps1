# Stop Gateway
$conn = Get-NetTCPConnection -LocalPort 9007 -ErrorAction SilentlyContinue
if ($conn) {
    Stop-Process -Id $conn.OwningProcess -Force -ErrorAction SilentlyContinue
}
Start-Sleep -Seconds 2
# Start Gateway
Start-Process python -ArgumentList "-m uvicorn main:app --host 127.0.0.1 --port 9007" -WorkingDirectory "d:\worksl\clean\Digital_Twin_Project\services\report-gateway\src" -WindowStyle Hidden
Write-Host "Gateway restarted"
