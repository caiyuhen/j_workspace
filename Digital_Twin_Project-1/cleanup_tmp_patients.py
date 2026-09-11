import urllib.request
import json

BASE_URL = "http://localhost:9997"

def cleanup_tmp_patients():
    print("清理临时患者...")
    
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
    
    # 获取患者列表
    patients_req = urllib.request.Request(f"{BASE_URL}/patients", headers=headers)
    try:
        with urllib.request.urlopen(patients_req) as response:
            patients = json.loads(response.read().decode('utf-8'))
            print(f"当前患者数量: {len(patients)}")
    except Exception as e:
        print(f"获取患者列表失败: {e}")
        return
    
    # 找出所有临时患者
    tmp_patients = [p for p in patients if p['name'] and (p['name'].startswith('tmp') or p['name'].startswith('temp'))]
    print(f"找到 {len(tmp_patients)} 个临时患者: {[p['name'] for p in tmp_patients]}")
    
    # 删除临时患者
    deleted_count = 0
    for patient in tmp_patients:
        name = patient['name']
        delete_req = urllib.request.Request(f"{BASE_URL}/patients/{name}", headers=headers, method='DELETE')
        try:
            with urllib.request.urlopen(delete_req):
                print(f"已删除临时患者: {name}")
                deleted_count += 1
        except Exception as e:
            print(f"删除患者 {name} 失败: {e}")
    
    print(f"\n共删除 {deleted_count} 个临时患者")
    
    # 获取更新后的患者列表
    try:
        with urllib.request.urlopen(patients_req) as response:
            patients_after = json.loads(response.read().decode('utf-8'))
            print(f"清理后患者数量: {len(patients_after)}")
            print(f"剩余患者列表: {[p['name'] for p in patients_after]}")
    except Exception as e:
        print(f"获取患者列表失败: {e}")

if __name__ == "__main__":
    cleanup_tmp_patients()