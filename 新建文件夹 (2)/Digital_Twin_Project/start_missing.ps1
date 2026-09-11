# Start missing services
Start-Process python -ArgumentList "-m uvicorn main:app --host 127.0.0.1 --port 9003" -WorkingDirectory "d:\worksl\clean\Digital_Twin_Project\services\visualization-service\src" -WindowStyle Hidden
Start-Process python -ArgumentList "-m uvicorn main:app --host 127.0.0.1 --port 9005" -WorkingDirectory "d:\worksl\clean\Digital_Twin_Project\services\ocr-service\src" -WindowStyle Hidden
Start-Process python -ArgumentList "-m uvicorn main:app --host 127.0.0.1 --port 9004" -WorkingDirectory "d:\worksl\clean\Digital_Twin_Project\services\xray-analysis-service\src" -WindowStyle Hidden
Start-Process python -ArgumentList "-m uvicorn main:app --host 127.0.0.1 --port 9007" -WorkingDirectory "d:\worksl\clean\Digital_Twin_Project\services\report-gateway\src" -WindowStyle Hidden
Write-Host "Services started"
