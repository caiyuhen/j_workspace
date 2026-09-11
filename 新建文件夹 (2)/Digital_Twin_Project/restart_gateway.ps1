# Restart Gateway
$ProjectRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
$GatewayDir = "$ProjectRoot\services\report-gateway\src"
$GatewayPort = 9997

$conn = Get-NetTCPConnection -LocalPort $GatewayPort -ErrorAction SilentlyContinue
if ($conn) {
    Stop-Process -Id $conn.OwningProcess -Force -ErrorAction SilentlyContinue
    Write-Host "Stopped Gateway on port $GatewayPort"
}

Start-Sleep -Seconds 2

Start-Process python -ArgumentList "-m uvicorn main:app --host 127.0.0.1 --port $GatewayPort" -WorkingDirectory $GatewayDir -WindowStyle Hidden
Write-Host "Gateway restarted on port $GatewayPort"
