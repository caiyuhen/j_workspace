# 启动 Report Gateway (前端入口)
$process = Get-NetTCPConnection -LocalPort 9007 -ErrorAction SilentlyContinue | Select-Object -ExpandProperty OwningProcess
if ($process) {
    Stop-Process -Id $process -Force -ErrorAction SilentlyContinue
    Start-Sleep -Seconds 1
}
Write-Host "启动 Report Gateway..."
Set-Location "d:\worksl\clean\Digital_Twin_Project\services\report-gateway\src"
python -m uvicorn main:app --host 127.0.0.1 --port 9007
