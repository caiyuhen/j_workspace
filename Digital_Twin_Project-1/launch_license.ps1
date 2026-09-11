# 停止占用9006端口的进程
$process = Get-NetTCPConnection -LocalPort 9006 -ErrorAction SilentlyContinue | Select-Object -ExpandProperty OwningProcess
if ($process) {
    Stop-Process -Id $process -Force -ErrorAction SilentlyContinue
    Start-Sleep -Seconds 1
}
Write-Host "启动License Service..."
Set-Location "d:\worksl\clean\Digital_Twin_Project\services\license-service\src"
python -m uvicorn main:app --host 127.0.0.1 --port 9006
