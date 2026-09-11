import urllib.request
import json

services = [
    ('License Service', 'http://localhost:8006/health'),
    ('Patient Service', 'http://localhost:9013/health'),
    ('Simulation Service', 'http://localhost:8001/health'),
    ('Visualization Service', 'http://localhost:8002/health'),
    ('OCR Service', 'http://localhost:8004/health'),
    ('X-Ray Service', 'http://localhost:8005/health'),
    ('Report Gateway', 'http://localhost:9997/health'),
]

print('=== 所有服务健康检查 ===')
print()
for name, url in services:
    try:
        resp = urllib.request.urlopen(url, timeout=3)
        data = json.loads(resp.read().decode('utf-8'))
        print(f'✓ {name}: 运行正常')
    except Exception as e:
        print(f'✗ {name}: 不可访问 ({type(e).__name__})')

print()
print('=== 检查Report Gateway的health接口返回的服务状态 ===')
try:
    resp = urllib.request.urlopen('http://localhost:9997/health', timeout=5)
    data = json.loads(resp.read().decode('utf-8'))
    print(json.dumps(data, indent=2, ensure_ascii=False))
except Exception as e:
    print(f'错误: {e}')
