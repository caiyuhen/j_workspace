# Start X-Ray service
Start-Process python -ArgumentList "-m uvicorn main:app --host 127.0.0.1 --port 9004" -WorkingDirectory "d:\worksl\clean\Digital_Twin_Project\services\xray-analysis-service\src" -WindowStyle Hidden -RedirectStandardOutput "d:\worksl\clean\Digital_Twin_Project\xray.log" -RedirectStandardError "d:\worksl\clean\Digital_Twin_Project\xray_err.log"
Write-Host "X-Ray service starting..."
