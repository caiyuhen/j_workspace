import urllib.request
import json

print('=== 直接测试Patient Service ===')

# 直接调用Patient Service的健康检查
try:
    resp = urllib.request.urlopen('http://localhost:9013/health', timeout=5)
    health = json.loads(resp.read().decode('utf-8'))
    print(f'健康检查: OK {health}')
except Exception as e:
    print(f'健康检查: Error {e}')

# 直接调用Patient Service的患者列表接口（不带认证）
print('\n1. 测试 /patients/all 接口:')
try:
    resp = urllib.request.urlopen('http://localhost:9013/patients/all', timeout=5)
    patients = json.loads(resp.read().decode('utf-8'))
    print(f'成功! 患者数量: {len(patients)}')
    names = [p.get('name', '') for p in patients]
    print(f'患者列表: {names}')
except Exception as e:
    print(f'失败: {e}')

# 测试 /patients 接口
print('\n2. 测试 /patients 接口:')
try:
    resp = urllib.request.urlopen('http://localhost:9013/patients', timeout=5)
    patients = json.loads(resp.read().decode('utf-8'))
    print(f'成功! 患者数量: {len(patients)}')
except Exception as e:
    print(f'失败: {e}')

# 检查数据库是否存在并有数据
print('\n3. 检查数据库内容:')
import sqlite3
db_path = 'data/patients/patients.db'
try:
    conn = sqlite3.connect(db_path)
    cursor = conn.cursor()
    cursor.execute('SELECT COUNT(*) FROM patients')
    count = cursor.fetchone()[0]
    print(f'数据库患者数量: {count}')
    
    cursor.execute('SELECT name FROM patients ORDER BY name')
    names = [r[0] for r in cursor.fetchall()]
    print(f'患者姓名: {names}')
    conn.close()
except Exception as e:
    print(f'数据库错误: {e}')