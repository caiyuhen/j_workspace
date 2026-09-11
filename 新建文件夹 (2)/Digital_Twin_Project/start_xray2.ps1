# Start X-Ray service
Set-Location "d:\worksl\clean\Digital_Twin_Project\services\xray-analysis-service\src"
python -m uvicorn main:app --host 127.0.0.1 --port 9004
