import urllib.request
import json
import os

BASE_URL = "http://localhost:9997"

def debug_patient_creation():
    print("=== 详细调试：追踪患者创建流程 ===")
    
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
    
    # 1. 获取初始患者列表（数据库中的）
    print("\n1. 获取初始患者列表（通过API）:")
    patients_req = urllib.request.Request(f"{BASE_URL}/patients", headers=headers)
    try:
        with urllib.request.urlopen(patients_req) as response:
            patients_list = json.loads(response.read().decode('utf-8'))
            print(f"   当前患者数量: {len(patients_list)}")
            print(f"   患者列表: {[p['name'] for p in patients_list]}")
    except Exception as e:
        print(f"   获取患者列表失败: {e}")
        return
    
    # 2. 检查数据库中实际的患者
    print("\n2. 检查数据库中实际患者:")
    db_path = os.path.join("services", "patient-service", "data", "patients", "patients.db")
    if os.path.exists(db_path):
        import sqlite3
        conn = sqlite3.connect(db_path)
        cursor = conn.cursor()
        cursor.execute("SELECT id, name, phone FROM patients ORDER BY id")
        rows = cursor.fetchall()
        print(f"   数据库中患者数量: {len(rows)}")
        for row in rows:
            print(f"     ID:{row[0]}, 姓名:{row[1]}, 手机号:{row[2]}")
        conn.close()
    else:
        print(f"   数据库文件不存在: {db_path}")
    
    # 3. 检查 extracted_data 目录中是否有临时文件
    print("\n3. 检查 extracted_data 目录:")
    extracted_dir = "extracted_data"
    if os.path.exists(extracted_dir):
        json_files = [f for f in os.listdir(extracted_dir) if f.endswith('.json')]
        print(f"   JSON文件数量: {len(json_files)}")
        for f in json_files:
            if f.startswith('tmp') or f.startswith('temp'):
                print(f"     ⚠️  发现临时文件: {f}")
            else:
                print(f"     {f}")
    else:
        print(f"   目录不存在: {extracted_dir}")
    
    # 4. 测试：不填写姓名和手机号调用工作流
    print("\n4. 测试：不填写姓名和手机号调用工作流")
    test_image_path = "source_data/10/x光/倪欣然17岁冠状面.PNG"
    
    if not os.path.exists(test_image_path):
        print(f"   测试图片不存在: {test_image_path}")
        return
    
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
            print("   工作流调用成功")
            print(f"   返回的患者姓名: {result.get('patient_state', {}).get('name', 'None')}")
            print(f"   摘要: {result.get('summary', '')}")
    except Exception as e:
        print(f"   工作流调用失败: {e}")
    
    # 5. 再次检查患者列表
    print("\n5. 再次检查患者列表（调用后）:")
    try:
        with urllib.request.urlopen(patients_req) as response:
            patients_list_after = json.loads(response.read().decode('utf-8'))
            print(f"   患者数量: {len(patients_list_after)}")
            print(f"   患者列表: {[p['name'] for p in patients_list_after]}")
            
            # 检查新增患者
            names_before = {p['name'] for p in patients_list}
            names_after = {p['name'] for p in patients_list_after}
            new_names = names_after - names_before
            if new_names:
                print(f"   ⚠️  发现新增患者: {new_names}")
            else:
                print("   ✅ 没有新增患者")
    except Exception as e:
        print(f"   获取患者列表失败: {e}")
    
    # 6. 检查数据库变化
    print("\n6. 检查数据库变化:")
    if os.path.exists(db_path):
        import sqlite3
        conn = sqlite3.connect(db_path)
        cursor = conn.cursor()
        cursor.execute("SELECT id, name, phone FROM patients ORDER BY id")
        rows = cursor.fetchall()
        print(f"   数据库中患者数量: {len(rows)}")
        
        # 查找tmp开头的患者
        cursor.execute("SELECT id, name FROM patients WHERE name LIKE 'tmp%'")
        tmp_rows = cursor.fetchall()
        if tmp_rows:
            print(f"   ⚠️  数据库中tmp患者: {[r[1] for r in tmp_rows]}")
        else:
            print("   ✅ 数据库中没有tmp患者")
        conn.close()

if __name__ == "__main__":
    debug_patient_creation()