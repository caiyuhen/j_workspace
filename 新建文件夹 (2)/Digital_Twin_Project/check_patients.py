import urllib.request
import json
import time

time.sleep(5)

print('=== 服务状态检查 ===')
try:
    resp = urllib.request.urlopen('http://localhost:9997/health', timeout=5)
    health = json.loads(resp.read().decode('utf-8'))
    print(f'Report Gateway: OK {health}')
except Exception as e:
    print(f'Report Gateway: Error {e}')

try:
    resp = urllib.request.urlopen('http://localhost:9013/health', timeout=5)
    health = json.loads(resp.read().decode('utf-8'))
    print(f'Patient Service: OK {health}')
except Exception as e:
    print(f'Patient Service: Error {e}')

print('\n=== 患者列表检查 ===')
try:
    login_data = json.dumps({'username': 'admin', 'password': 'admin123'}).encode('utf-8')
    login_req = urllib.request.Request('http://localhost:9997/api/auth/login', data=login_data, headers={'Content-Type': 'application/json'}, method='POST')
    with urllib.request.urlopen(login_req) as response:
        token = json.loads(response.read().decode('utf-8'))['access_token']
    
    headers = {'Authorization': f'Bearer {token}'}
    req = urllib.request.Request('http://localhost:9997/patients', headers=headers)
    with urllib.request.urlopen(req) as response:
        patients = json.loads(response.read().decode('utf-8'))
        print(f'患者数量: {len(patients)}')
        names = [p.get('name', '') for p in patients]
        print(f'患者列表: {names}')
except Exception as e:
    print(f'获取患者列表失败: {e}')