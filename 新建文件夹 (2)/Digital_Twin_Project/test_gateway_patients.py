import urllib.request
import json
import time

time.sleep(10)

print('=== 通过Report Gateway测试患者列表 ===')

# 1. 登录
try:
    login_data = json.dumps({'username': 'admin', 'password': 'admin123'}).encode('utf-8')
    login_req = urllib.request.Request('http://localhost:9997/api/auth/login', data=login_data, headers={'Content-Type': 'application/json'}, method='POST')
    with urllib.request.urlopen(login_req) as response:
        login_result = json.loads(response.read().decode('utf-8'))
        token = login_result['access_token']
        print('✅ 登录成功')
except Exception as e:
    print(f'❌ 登录失败: {e}')
    exit(1)

headers = {'Authorization': f'Bearer {token}'}

# 2. 获取用户信息
print('\n2. 用户信息:')
try:
    req = urllib.request.Request('http://localhost:9006/auth/me', headers=headers)
    with urllib.request.urlopen(req) as response:
        user_info = json.loads(response.read().decode('utf-8'))
        print(f'用户ID: {user_info.get("user_id")}')
        print(f'用户名: {user_info.get("username")}')
except Exception as e:
    print(f'获取用户信息失败: {e}')

# 3. 通过Report Gateway获取患者列表
print('\n3. 通过Report Gateway获取患者列表:')
try:
    req = urllib.request.Request('http://localhost:9997/patients', headers=headers)
    with urllib.request.urlopen(req) as response:
        patients = json.loads(response.read().decode('utf-8'))
        print(f'患者数量: {len(patients)}')
        print(f'患者列表:')
        for p in patients:
            print(f'  - {p.get("name")} (手机号: {p.get("phone")})')
except Exception as e:
    print(f'获取患者列表失败: {e}')

# 4. 直接调用Patient Service的/patients接口（需要认证）
print('\n4. 直接调用Patient Service /patients接口:')
try:
    req = urllib.request.Request('http://localhost:9013/patients', headers=headers)
    with urllib.request.urlopen(req) as response:
        patients = json.loads(response.read().decode('utf-8'))
        print(f'患者数量: {len(patients)}')
except Exception as e:
    print(f'失败: {e}')