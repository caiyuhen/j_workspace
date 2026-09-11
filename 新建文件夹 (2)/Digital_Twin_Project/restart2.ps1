# Restart all services
$ports = @(9001, 9002, 9003, 9004, 9005, 9006, 9007)
foreach ($port in $ports) {
    $conn = Get-NetTCPConnection -LocalPort $port -ErrorAction SilentlyContinue
    if ($conn) {
        Stop-Process -Id $conn.OwningProcess -Force -ErrorAction SilentlyContinue
    }
}
Start-Sleep -Seconds 2
Start-Process python -ArgumentList "-m uvicorn main:app --host 127.0.0.1 --port 9006" -WorkingDirectory "d:\worksl\clean\Digital_Twin_Project\services\license-service\src" -WindowStyle Hidden
Start-Sleep -Seconds 2
Start-Process python -ArgumentList "-m uvicorn main:app --host 127.0.0.1 --port 9007" -WorkingDirectory "d:\worksl\clean\Digital_Twin_Project\services\report-gateway\src" -WindowStyle Hidden
