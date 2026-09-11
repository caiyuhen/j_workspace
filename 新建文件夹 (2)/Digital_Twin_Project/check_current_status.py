import urllib.request
import json
import sqlite3
import os

print("=== 检查当前服务状态 ===\n")

# 1. 检查 Report Gateway 端口
print("1. Report Gateway (9997):")
try:
    resp = urllib.request.urlopen("http://localhost:9997/health", timeout=5)
    health = json.loads(resp.read().decode('utf-8'))
    print(f"   ✅ 健康状态: {health['status']}")
except Exception as e:
    print(f"   ❌ 无法连接: {e}")

# 2. 登录并获取患者列表
print("\n2. 获取患者列表:")
try:
    login_data = json.dumps({"username": "admin", "password": "admin123"}).encode('utf-8')
    login_req = urllib.request.Request("http://localhost:9997/api/auth/login", data=login_data, headers={'Content-Type': 'application/json'}, method='POST')
    with urllib.request.urlopen(login_req) as response:
        token = json.loads(response.read().decode('utf-8'))["access_token"]
    
    headers = {'Authorization': f'Bearer {token}'}
    
    # 通过 Report Gateway 获取
    req = urllib.request.Request("http://localhost:9997/patients", headers=headers)
    with urllib.request.urlopen(req) as response:
        patients = json.loads(response.read().decode('utf-8'))
        print(f"   通过 Report Gateway (9997) 获取患者数量: {len(patients)}")
        print(f"   患者列表: {[p['name'] for p in patients]}")
except Exception as e:
    print(f"   ❌ 获取失败: {e}")

# 3. 检查数据库
print("\n3. 数据库患者:")
db_path = "data/patients/patients.db"
if os.path.exists(db_path):
    conn = sqlite3.connect(db_path)
    cursor = conn.cursor()
    cursor.execute("SELECT id, name, phone FROM patients ORDER BY id")
    rows = cursor.fetchall()
    print(f"   数据库患者数量: {len(rows)}")
    for row in rows:
        phone_str = f"手机号:{row[2]}" if row[2] else ""
        print(f"     - {row[1]} {phone_str}")
    conn.close()
else:
    print(f"   ❌ 数据库不存在: {db_path}")

# 4. 检查 start_all.py 的端口配置
print("\n4. start_all.py 配置的服务端口:")
with open("start_all.py", "r", encoding="utf-8") as f:
    content = f.read()
    if "9003" in content:
        print("   ⚠️  Patient Service 使用端口 9003")
    if "9013" in content:
        print("   ⚠️  Patient Service 使用端口 9013")
    # 提取服务配置
    import re
    services = re.findall(r'\("(\w+)",\s*"([^"]+)",\s*(\d+)\)', content)
    for name, path, port in services:
        print(f"   - {name}: {port}")

# 5. 检查 Report Gateway 的 Patient Service URL 配置
print("\n5. Report Gateway 的 Patient Service URL:")
with open("services/report-gateway/src/main.py", "r", encoding="utf-8") as f:
    content = f.read()
    import re
    match = re.search(r'PATIENT_SERVICE_URL = os\.getenv\("PATIENT_SERVICE_URL",\s*"([^"]+)"\)', content)
    if match:
        print(f"   配置的 URL: {match.group(1)}")