import urllib.request
import json
import os
import time
import sqlite3

BASE_URL = "http://localhost:9997"

print("=== 重现tmp患者问题 ===\n")

# 1. 登录获取token
login_data = json.dumps({"username": "admin", "password": "admin123"}).encode('utf-8')
login_req = urllib.request.Request(f"{BASE_URL}/api/auth/login", data=login_data, headers={'Content-Type': 'application/json'}, method='POST')

with urllib.request.urlopen(login_req) as response:
    login_result = json.loads(response.read().decode('utf-8'))
    token = login_result["access_token"]

headers = {'Authorization': f'Bearer {token}'}

# 2. 获取初始患者列表
print("1. 初始患者列表:")
req = urllib.request.Request(f"{BASE_URL}/patients", headers=headers)
with urllib.request.urlopen(req) as response:
    patients = json.loads(response.read().decode('utf-8'))
    print(f"   患者数量: {len(patients)}")
    initial_count = len(patients)
    initial_names = set(p['name'] for p in patients)

# 3. 调用工作流分析（不填写姓名和手机号）
print("\n2. 调用工作流分析（不填写姓名和手机号）:")

test_image_path = "source_data/10/x光/倪欣然17岁冠状面.PNG"
boundary = '----WebKitFormBoundary7MA4YWxkTrZu0gW'
with open(test_image_path, 'rb') as f:
    image_data = f.read()

body = (
    f'--{boundary}\r\n'
    'Content-Disposition: form-data; name="workflow_type"\r\n\r\n'
    'xray_only\r\n'
    f'--{boundary}\r\n'
    'Content-Disposition: form-data; name="treatment_type"\r\n\r\n'
    'Brace\r\n'
    f'--{boundary}\r\n'
    'Content-Disposition: form-data; name="duration"\r\n\r\n'
    '24\r\n'
    f'--{boundary}\r\n'
    'Content-Disposition: form-data; name="compliance"\r\n\r\n'
    '0.8\r\n'
    f'--{boundary}\r\n'
    f'Content-Disposition: form-data; name="coronal_xray_file"; filename="coronal.png"\r\n'
    'Content-Type: image/png\r\n\r\n'
).encode('utf-8') + image_data + (
    f'\r\n--{boundary}\r\n'
    f'Content-Disposition: form-data; name="sagittal_xray_file"; filename="sagittal.png"\r\n'
    'Content-Type: image/png\r\n\r\n'
).encode('utf-8') + image_data + f'\r\n--{boundary}--\r\n'.encode('utf-8')

workflow_headers = headers.copy()
workflow_headers['Content-Type'] = f'multipart/form-data; boundary={boundary}'

workflow_req = urllib.request.Request(f"{BASE_URL}/workflow/analyze", data=body, headers=workflow_headers, method='POST')

with urllib.request.urlopen(workflow_req) as response:
    result = json.loads(response.read().decode('utf-8'))
    print(f"   ✅ 工作流调用成功")
    print(f"   返回的患者姓名: {result.get('patient_state', {}).get('name', 'None')}")

time.sleep(1)

# 4. 再次获取患者列表
print("\n3. 调用后的患者列表:")
req = urllib.request.Request(f"{BASE_URL}/patients", headers=headers)
with urllib.request.urlopen(req) as response:
    patients_after = json.loads(response.read().decode('utf-8'))
    print(f"   患者数量: {len(patients_after)}")
    after_count = len(patients_after)
    after_names = set(p['name'] for p in patients_after)
    
    new_patients = after_names - initial_names
    if new_patients:
        print(f"   ⚠️  新增患者: {new_patients}")
    else:
        print(f"   ✅ 没有新增患者")

# 5. 检查所有数据库
print("\n4. 检查所有数据库:")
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
        print(f"   {db_path}: {count} 患者, tmp: {tmp_patients}")