# 彻底重启所有服务
$ports = @(9001, 9002, 9003, 9004, 9005, 9006, 9007)
foreach ($port in $ports) {
    $conn = Get-NetTCPConnection -LocalPort $port -ErrorAction SilentlyContinue
    if ($conn) {
        Stop-Process -Id $conn.OwningProcess -Force -ErrorAction SilentlyContinue
        Write-Host "已停止端口 $port 的进程"
    }
}
Start-Sleep -Seconds 2
Write-Host "启动 License Service..."
Set-Location "d:\worksl\clean\Digital_Twin_Project\services\license-service\src"
Start-Process python -ArgumentList "-m uvicorn main:app --host 127.0.0.1 --port 9006" -WindowStyle Hidden
Start-Sleep -Seconds 2
Write-Host "启动 Report Gateway..."
Set-Location "d:\worksl\clean\Digital_Twin_Project\services\report-gateway\src"
Start-Process python -ArgumentList "-m uvicorn main:app --host 127.0.0.1 --port 9007" -WindowStyle Hidden
Write-Host "所有服务已启动"
