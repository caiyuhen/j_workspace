import urllib.request
import urllib.parse
import json
import os

BASE_URL = "http://localhost:9997"

def test_no_name_no_phone():
    print("测试：不填写姓名和手机号是否会创建新用户")
    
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
    
    # 获取初始患者列表
    patients_req = urllib.request.Request(f"{BASE_URL}/patients", headers=headers)
    try:
        with urllib.request.urlopen(patients_req) as response:
            patients_list_before = json.loads(response.read().decode('utf-8'))
            print(f"初始患者数量: {len(patients_list_before)}")
            print(f"初始患者列表: {[p['name'] for p in patients_list_before]}")
    except Exception as e:
        print(f"获取患者列表失败: {e}")
        return
    
    # 准备测试数据 - 使用一张X光图片
    test_image_path = "source_data/10/x光/倪欣然17岁冠状面.PNG"
    
    if not os.path.exists(test_image_path):
        print(f"测试图片不存在: {test_image_path}")
        return
    
    # 调用工作流分析，不填写姓名和手机号
    boundary = '----WebKitFormBoundary7MA4YWxkTrZu0gW'
    with open(test_image_path, 'rb') as f:
        image_data = f.read()
    
    # 构建 multipart/form-data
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
    
    print("\n调用工作流分析（不填写姓名和手机号）...")
    workflow_req = urllib.request.Request(f"{BASE_URL}/workflow/analyze", data=body, headers=workflow_headers, method='POST')
    
    try:
        with urllib.request.urlopen(workflow_req) as response:
            result = json.loads(response.read().decode('utf-8'))
            print("工作流分析成功（预期行为：分析执行但不保存患者）")
            print(f"返回的患者姓名: {result.get('patient_state', {}).get('name', 'None')}")
            print(f"摘要: {result.get('summary', '')}")
    except Exception as e:
        print(f"工作流分析失败: {e}")
    
    # 获取处理后的患者列表
    try:
        with urllib.request.urlopen(patients_req) as response:
            patients_list_after = json.loads(response.read().decode('utf-8'))
            print(f"\n处理后患者数量: {len(patients_list_after)}")
            print(f"处理后患者列表: {[p['name'] for p in patients_list_after]}")
    except Exception as e:
        print(f"获取患者列表失败: {e}")
        return
    
    # 检查是否有新患者被创建
    names_before = {p['name'] for p in patients_list_before}
    names_after = {p['name'] for p in patients_list_after}
    
    new_names = names_after - names_before
    if new_names:
        print(f"\n❌ 发现新创建的患者: {new_names}")
        print("测试失败：不应该创建新患者！")
    else:
        print("\n✅ 没有新患者被创建")
        print("测试通过：不填写姓名和手机号时不会创建新患者")
    
    # 检查是否有 tmp 开头的患者
    tmp_patients = [p['name'] for p in patients_list_after if p['name'] and (p['name'].startswith('tmp') or p['name'].startswith('temp'))]
    if tmp_patients:
        print(f"\n❌ 发现临时患者: {tmp_patients}")
    else:
        print("\n✅ 没有发现临时患者")

if __name__ == "__main__":
    test_no_name_no_phone()