import urllib.request
import json

BASE_URL = "http://localhost:9997"

def check_patient_source():
    print("=== 检查患者列表来源 ===")
    
    # 登录获取token
    login_data = json.dumps({"username": "admin", "password": "admin123"}).encode('utf-8')
    login_req = urllib.request.Request(f"{BASE_URL}/api/auth/login", data=login_data, headers={'Content-Type': 'application/json'}, method='POST')
    
    try:
        with urllib.request.urlopen(login_req) as response:
            login_result = json.loads(response.read().decode('utf-8'))
            token = login_result["access_token"]
    except Exception as e:
        print(f"登录失败: {e}")
        return
    
    headers = {'Authorization': f'Bearer {token}'}
    
    # 1. 直接调用 Patient Service 的 /patients/all 端点
    print("\n1. 直接调用 Patient Service /patients/all:")
    try:
        req = urllib.request.Request("http://localhost:9013/patients/all", headers=headers)
        with urllib.request.urlopen(req) as response:
            data = json.loads(response.read().decode('utf-8'))
            print(f"   患者数量: {len(data)}")
            print(f"   患者列表: {[p['name'] for p in data]}")
    except Exception as e:
        print(f"   调用失败: {e}")
    
    # 2. 直接调用 Patient Service 的 /patients 端点
    print("\n2. 直接调用 Patient Service /patients:")
    try:
        req = urllib.request.Request("http://localhost:9013/patients", headers=headers)
        with urllib.request.urlopen(req) as response:
            data = json.loads(response.read().decode('utf-8'))
            print(f"   患者数量: {len(data)}")
            print(f"   患者列表: {[p['name'] for p in data]}")
    except Exception as e:
        print(f"   调用失败: {e}")
    
    # 3. 调用 Report Gateway 的 /patients 端点
    print("\n3. 调用 Report Gateway /patients:")
    try:
        req = urllib.request.Request(f"{BASE_URL}/patients", headers=headers)
        with urllib.request.urlopen(req) as response:
            data = json.loads(response.read().decode('utf-8'))
            print(f"   患者数量: {len(data)}")
            print(f"   患者列表: {[p['name'] for p in data]}")
    except Exception as e:
        print(f"   调用失败: {e}")
    
    # 4. 检查用户信息
    print("\n4. 检查当前用户信息:")
    try:
        req = urllib.request.Request("http://localhost:9006/auth/me", headers=headers)
        with urllib.request.urlopen(req) as response:
            data = json.loads(response.read().decode('utf-8'))
            print(f"   用户ID: {data.get('user_id')}")
            print(f"   用户名: {data.get('username')}")
            print(f"   角色: {data.get('role')}")
    except Exception as e:
        print(f"   调用失败: {e}")

if __name__ == "__main__":
    check_patient_source()