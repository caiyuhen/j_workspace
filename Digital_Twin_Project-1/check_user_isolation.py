import urllib.request
import json

BASE_URL = "http://localhost:9997"

print("=== 检查用户隔离问题 ===\n")

# 1. 登录获取token
login_data = json.dumps({"username": "admin", "password": "admin123"}).encode('utf-8')
login_req = urllib.request.Request(f"{BASE_URL}/api/auth/login", data=login_data, headers={'Content-Type': 'application/json'}, method='POST')

with urllib.request.urlopen(login_req) as response:
    login_result = json.loads(response.read().decode('utf-8'))
    token = login_result["access_token"]

headers = {'Authorization': f'Bearer {token}'}

# 2. 检查用户信息
print("1. 当前用户信息:")
req = urllib.request.Request("http://localhost:9006/auth/me", headers=headers)
with urllib.request.urlopen(req) as response:
    user_info = json.loads(response.read().decode('utf-8'))
    print(f"   用户ID: {user_info.get('user_id')}")
    print(f"   用户名: {user_info.get('username')}")
    print(f"   角色: {user_info.get('role')}")

# 3. 通过Report Gateway获取患者列表
print("\n2. 通过Report Gateway获取患者列表:")
req = urllib.request.Request(f"{BASE_URL}/patients", headers=headers)
with urllib.request.urlopen(req) as response:
    patients = json.loads(response.read().decode('utf-8'))
    print(f"   患者数量: {len(patients)}")
    print(f"   患者列表:")
    for p in patients:
        print(f"     - {p['name']} (手机号: {p['phone']})")

# 4. 直接调用Patient Service的patients/all接口
print("\n3. 直接调用Patient Service /patients/all:")
req = urllib.request.Request("http://localhost:9013/patients/all", headers=headers)
with urllib.request.urlopen(req) as response:
    patients = json.loads(response.read().decode('utf-8'))
    print(f"   患者数量: {len(patients)}")
    print(f"   患者列表:")
    for p in patients:
        print(f"     - {p['name']} (手机号: {p['phone']})")

# 5. 检查数据库内容
print("\n4. 检查数据库内容:")
import sqlite3
db_path = "services/patient-service/data/patients/patients.db"
conn = sqlite3.connect(db_path)
cursor = conn.cursor()
cursor.execute("SELECT name, phone, user_id FROM patients ORDER BY user_id, name")
rows = cursor.fetchall()
print(f"   数据库患者数量: {len(rows)}")
print(f"   患者列表:")
for row in rows:
    print(f"     - {row[0]} (手机号: {row[2]}, 用户ID: {row[2]})")
conn.close()