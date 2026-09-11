import urllib.request
import json

# 直接查询 Patient Service 的配置
try:
    # Patient Service 的 /debug/config 端点（如果存在）
    resp = urllib.request.urlopen("http://localhost:9003/debug/config", timeout=5)
    print("Patient Service config:", resp.read().decode('utf-8'))
except Exception as e:
    print(f"无法获取 Patient Service 配置: {e}")

# 检查 Patient Service 的 /patients/all 端点
try:
    # 使用默认token（临时）
    login_data = json.dumps({"username": "admin", "password": "admin123"}).encode('utf-8')
    login_req = urllib.request.Request("http://localhost:9997/api/auth/login", data=login_data, headers={'Content-Type': 'application/json'}, method='POST')
    with urllib.request.urlopen(login_req) as response:
        token = json.loads(response.read().decode('utf-8'))["access_token"]
    
    headers = {'Authorization': f'Bearer {token}'}
    
    # 直接调用 Patient Service
    req = urllib.request.Request("http://localhost:9003/patients/all", headers=headers)
    with urllib.request.urlopen(req) as response:
        patients = json.loads(response.read().decode('utf-8'))
        print(f"\nPatient Service 返回患者数量: {len(patients)}")
        print(f"患者列表: {[p['name'] for p in patients]}")
except Exception as e:
    print(f"调用失败: {e}")