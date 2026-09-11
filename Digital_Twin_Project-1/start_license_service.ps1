$env:LICENSE_SERVICE_DB_PATH = "d:\worksl\clean\Digital_Twin_Project\data\users\users.db"
$env:LICENSE_SERVICE_LICENSE_PATH = "d:\worksl\clean\Digital_Twin_Project\data\license\license.lic"
$env:PYTHONPATH = "d:\worksl\clean\Digital_Twin_Project\services\license-service\src"
cd "d:\worksl\clean\Digital_Twin_Project\services\license-service\src"
python -m uvicorn main:app --host 127.0.0.1 --port 9006
