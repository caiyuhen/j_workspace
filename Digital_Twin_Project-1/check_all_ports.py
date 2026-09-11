import urllib.request
import json
import sqlite3
import os

print("=== 检查所有相关端口 ===\n")

ports_to_check = [9000, 9001, 9002, 9003, 9004, 9005, 9006, 9013, 9997]

for port in ports_to_check:
    try:
        resp = urllib.request.urlopen(f"http://localhost:{port}/health", timeout=2)
        health = json.loads(resp.read().decode('utf-8'))
        service_name = health.get('service', 'unknown')
        print(f"端口 {port}: ✅ {service_name}")
    except Exception as e:
        print(f"端口 {port}: ❌ 无服务 ({type(e).__name__})")

print("\n=== Report Gateway 配置 ===")
with open("services/report-gateway/src/main.py", "r", encoding="utf-8") as f:
    content = f.read()
    import re
    matches = re.findall(r'(\w+_SERVICE_URL) = os\.getenv\("[^"]+",\s*"([^"]+)"\)', content)
    for name, url in matches:
        print(f"  {name}: {url}")

print("\n=== start_all.py 启动配置 ===")
with open("start_all.py", "r", encoding="utf-8") as f:
    content = f.read()
    import re
    services = re.findall(r'\("(\w+)",\s*"([^"]+)",\s*(\d+)\)', content)
    for name, path, port in services:
        print(f"  {name}: 端口 {port}")

print("\n=== 可能的数据库位置 ===")
possible_dbs = [
    "data/patients/patients.db",
    "services/patient-service/data/patients/patients.db",
    "services/patient-service/src/data/patients/patients.db",
]
for db_path in possible_dbs:
    if os.path.exists(db_path):
        size = os.path.getsize(db_path)
        conn = sqlite3.connect(db_path)
        cursor = conn.cursor()
        cursor.execute("SELECT COUNT(*) FROM patients")
        count = cursor.fetchone()[0]
        conn.close()
        print(f"  ✅ {db_path} ({count} 患者, {size} bytes)")
    else:
        print(f"  ❌ {db_path}")