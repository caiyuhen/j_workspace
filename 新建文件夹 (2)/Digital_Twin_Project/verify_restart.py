import urllib.request
import json

print('=== 验证Report Gateway健康状态 ===')
try:
    resp = urllib.request.urlopen('http://localhost:9997/health', timeout=5)
    data = json.loads(resp.read().decode('utf-8'))
    print(f'Report Gateway: {data["status"]}')
    for svc, info in data["services"].items():
        if isinstance(info, dict):
            print(f'  - {svc}: {info.get("status", "unknown")}')
        else:
            print(f'  - {svc}: {info}')
except Exception as e:
    print(f'错误: {e}')

print()
print('=== 直接测试各服务端口 ===')
ports = [8006, 9013, 8001, 8002, 8004, 8005]
for port in ports:
    try:
        resp = urllib.request.urlopen(f'http://localhost:{port}/health', timeout=3)
        data = json.loads(resp.read().decode('utf-8'))
        print(f'✓ Port {port}: OK')
    except Exception as e:
        print(f'✗ Port {port}: {type(e).__name__}')
