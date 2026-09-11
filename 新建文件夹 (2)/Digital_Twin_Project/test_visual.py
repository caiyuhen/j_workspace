import urllib.request
import json

# 测试 Visualization 服务的 render/evolution 接口
payload = {
    "patient_name": None,  # 这里传 null 会导致 422
    "treatment_plan": {"type": "Brace", "duration": 24, "compliance": 0.9},
    "timeline": [
        {"month": 0, "metrics": {"cobb_angle": 22.9}},
        {"month": 6, "metrics": {"cobb_angle": 18.5}},
        {"month": 12, "metrics": {"cobb_angle": 15.2}}
    ]
}

print('=== 测试 Visualization 服务 (传 null patient_name) ===')
try:
    req = urllib.request.Request(
        'http://localhost:9001/render/evolution',
        data=json.dumps(payload).encode('utf-8'),
        method='POST'
    )
    req.add_header('Content-Type', 'application/json')
    resp = urllib.request.urlopen(req, timeout=10)
    print(f'状态码: {resp.status}')
    result = json.loads(resp.read().decode('utf-8'))
    print('响应:', result)
except urllib.error.HTTPError as e:
    print(f'HTTP错误: {e.code}')
    print('错误详情:', e.read().decode('utf-8'))
except Exception as e:
    print(f'错误: {type(e).__name__}: {e}')

print()
print('=== 测试 Visualization 服务 (传空字符串 patient_name) ===')
payload["patient_name"] = ""
try:
    req = urllib.request.Request(
        'http://localhost:9001/render/evolution',
        data=json.dumps(payload).encode('utf-8'),
        method='POST'
    )
    req.add_header('Content-Type', 'application/json')
    resp = urllib.request.urlopen(req, timeout=10)
    print(f'状态码: {resp.status}')
    result = json.loads(resp.read().decode('utf-8'))
    print('响应: OK')
except urllib.error.HTTPError as e:
    print(f'HTTP错误: {e.code}')
    print('错误详情:', e.read().decode('utf-8'))
except Exception as e:
    print(f'错误: {type(e).__name__}: {e}')
