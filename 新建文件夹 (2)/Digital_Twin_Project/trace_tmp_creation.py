import urllib.request
import json
import os
import time

BASE_URL = "http://localhost:9997"

print("=== 追踪tmp患者创建流程 ===\n")

# 1. 登录获取token
login_data = json.dumps({"username": "admin", "password": "admin123"}).encode('utf-8')
login_req = urllib.request.Request(f"{BASE_URL}/api/auth/login", data=login_data, headers={'Content-Type': 'application/json'}, method='POST')

with urllib.request.urlopen(login_req) as response:
    login_result = json.loads(response.read().decode('utf-8'))
    token = login_result["access_token"]

headers = {'Authorization': f'Bearer {token}'}

# 2. 调用工作流分析（不填写姓名和手机号）
print("1. 调用工作流分析（不填写姓名和手机号）:")

test_image_path = "source_data/10/x光/倪欣然17岁冠状面.PNG"
if not os.path.exists(test_image_path):
    print(f"   测试图片不存在: {test_image_path}")
    exit(1)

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

try:
    with urllib.request.urlopen(workflow_req) as response:
        result = json.loads(response.read().decode('utf-8'))
        print(f"   ✅ 工作流调用成功")
        print(f"   返回的患者姓名: {result.get('patient_state', {}).get('name', 'None')}")
        print(f"   摘要: {result.get('summary', '')}")
except Exception as e:
    print(f"   ❌ 工作流调用失败: {e}")
    exit(1)

# 等待一下让服务处理完成
time.sleep(2)

# 3. 检查所有可能的位置
print("\n2. 检查所有可能的位置:")

# 2.1 Report Gateway API
print("\n   2.1 Report Gateway API (9997):")
try:
    req = urllib.request.Request(f"{BASE_URL}/patients", headers=headers)
    with urllib.request.urlopen(req) as response:
        patients = json.loads(response.read().decode('utf-8'))
        print(f"      患者数量: {len(patients)}")
        for p in patients:
            marker = " ⚠️" if p['name'] and p['name'].startswith('tmp') else ""
            print(f"      - {p['name']}{marker}")
except Exception as e:
    print(f"      ❌ 获取失败: {e}")

# 2.2 Patient Service API
print("\n   2.2 Patient Service API (9013):")
try:
    req = urllib.request.Request("http://localhost:9013/patients/all", headers=headers)
    with urllib.request.urlopen(req) as response:
        patients = json.loads(response.read().decode('utf-8'))
        print(f"      患者数量: {len(patients)}")
        for p in patients:
            marker = " ⚠️" if p['name'] and p['name'].startswith('tmp') else ""
            print(f"      - {p['name']}{marker}")
except Exception as e:
    print(f"      ❌ 获取失败: {e}")

# 2.3 检查所有数据库文件
print("\n   2.3 所有数据库文件:")
db_files = [
    "data/patients/patients.db",
    "services/patient-service/data/patients/patients.db",
    "services/patient-service/src/data/patients/patients.db",
]

import sqlite3
for db_path in db_files:
    if os.path.exists(db_path):
        conn = sqlite3.connect(db_path)
        cursor = conn.cursor()
        cursor.execute("SELECT COUNT(*) FROM patients")
        count = cursor.fetchone()[0]
        cursor.execute("SELECT name FROM patients WHERE name LIKE 'tmp%'")
        tmp_patients = [r[0] for r in cursor.fetchall()]
        conn.close()
        size = os.path.getsize(db_path)
        print(f"      {db_path} ({size} bytes):")
        print(f"        患者数量: {count}")
        if tmp_patients:
            print(f"        ⚠️  tmp患者: {tmp_patients}")
        else:
            print(f"        ✅ 无tmp患者")