import urllib.request
import json
import sqlite3
import os

BASE_URL = "http://localhost:9997"

print("=== 检查tmp患者创建来源 ===\n")

# 1. 登录获取token
login_data = json.dumps({"username": "admin", "password": "admin123"}).encode('utf-8')
login_req = urllib.request.Request(f"{BASE_URL}/api/auth/login", data=login_data, headers={'Content-Type': 'application/json'}, method='POST')

try:
    with urllib.request.urlopen(login_req) as response:
        login_result = json.loads(response.read().decode('utf-8'))
        token = login_result["access_token"]
        print(f"✅ 登录成功")
except Exception as e:
    print(f"❌ 登录失败: {e}")
    exit(1)

headers = {'Authorization': f'Bearer {token}'}

# 2. 检查API返回的患者列表
print("\n1. API返回的患者列表:")
try:
    req = urllib.request.Request(f"{BASE_URL}/patients", headers=headers)
    with urllib.request.urlopen(req) as response:
        patients = json.loads(response.read().decode('utf-8'))
        print(f"   患者数量: {len(patients)}")
        for p in patients:
            marker = " ⚠️" if p['name'] and p['name'].startswith('tmp') else ""
            print(f"   - {p['name']}{marker}")
except Exception as e:
    print(f"   ❌ 获取失败: {e}")

# 3. 直接检查两个数据库
print("\n2. 数据库检查:")
db_files = [
    "services/patient-service/data/patients/patients.db",
    "services/patient-service/src/data/patients/patients.db",
]

for db_path in db_files:
    if os.path.exists(db_path):
        conn = sqlite3.connect(db_path)
        cursor = conn.cursor()
        cursor.execute("SELECT COUNT(*) FROM patients")
        count = cursor.fetchone()[0]
        cursor.execute("SELECT name FROM patients WHERE name LIKE 'tmp%'")
        tmp_patients = [r[0] for r in cursor.fetchall()]
        conn.close()
        print(f"\n   {db_path}:")
        print(f"     患者数量: {count}")
        if tmp_patients:
            print(f"     ⚠️  tmp患者: {tmp_patients}")
        else:
            print(f"     ✅ 无tmp患者")

# 4. 直接调用 Patient Service API
print("\n3. 直接调用 Patient Service (9013):")
try:
    req = urllib.request.Request("http://localhost:9013/patients/all", headers=headers)
    with urllib.request.urlopen(req) as response:
        patients = json.loads(response.read().decode('utf-8'))
        print(f"   患者数量: {len(patients)}")
        for p in patients:
            marker = " ⚠️" if p['name'] and p['name'].startswith('tmp') else ""
            print(f"   - {p['name']}{marker}")
except Exception as e:
    print(f"   ❌ 获取失败: {e}")