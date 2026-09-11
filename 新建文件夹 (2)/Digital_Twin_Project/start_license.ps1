$env:LICENSE_SERVICE_DB_PATH = "d:\worksl\clean\Digital_Twin_Project\data\users\users.db"
$env:LICENSE_SERVICE_LICENSE_PATH = "d:\worksl\clean\Digital_Twin_Project\data\license\license.lic"
Start-Process python -ArgumentList "-m uvicorn main:app --host 127.0.0.1 --port 9006" -WorkingDirectory "d:\worksl\clean\Digital_Twin_Project\services\license-service\src"
