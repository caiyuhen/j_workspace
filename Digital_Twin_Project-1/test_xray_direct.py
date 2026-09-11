import urllib.request
import json

# 用户的token
token = 'eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJ1c2VyX2lkIjoyLCJ1c2VybmFtZSI6InRlc3R1c2VyIiwicmVhbF9uYW1lIjoiXHU2ZDRiXHU4YmQ1XHU3NTI4XHU2MjM3Iiwicm9sZSI6ImRvY3RvciIsImV4cCI6MTc4MTg0ODIyMX0.mNbd4dwpeyn1GMjQNa3wHB-x9vjmNjGUNgsABejYwUc'

# 准备multipart form data
boundary = '----TestBoundary12345'
body_lines = [
    f'--{boundary}',
    'Content-Disposition: form-data; name="file"; filename="test.png"',
    'Content-Type: image/png',
    '',
    '\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x06\x00\x00\x00\x1f\x15\xc4\x89\x00\x00\x00\nIDATx\x9cc\xfa\xcf\x00\x00\x00\x02\x00\x01\xe2!\xbc3\x00\x00\x00\x00IEND\xaeB`\x82',
    f'--{boundary}--',
    '',
]

body = '\r\n'.join(body_lines).encode('utf-8')

print('=== 直接测试 X-Ray 服务 /xray/analyze ===')
try:
    req = urllib.request.Request(
        'http://127.0.0.1:8005/xray/analyze',
        data=body,
        method='POST'
    )
    req.add_header('Content-Type', f'multipart/form-data; boundary={boundary}')
    req.add_header('Authorization', f'Bearer {token}')
    
    resp = urllib.request.urlopen(req, timeout=30)
    print(f'状态码: {resp.status}')
    result = json.loads(resp.read().decode('utf-8'))
    print('响应:', json.dumps(result, indent=2, ensure_ascii=False)[:500])
except urllib.error.HTTPError as e:
    print(f'HTTP错误: {e.code}')
    error_body = e.read().decode('utf-8')
    print('错误详情:', error_body[:2000])
except Exception as e:
    print(f'其他错误: {type(e).__name__}: {e}')

print()
print('=== 测试不带token ===')
try:
    req = urllib.request.Request(
        'http://127.0.0.1:8005/xray/analyze',
        data=body,
        method='POST'
    )
    req.add_header('Content-Type', f'multipart/form-data; boundary={boundary}')
    
    resp = urllib.request.urlopen(req, timeout=30)
    print(f'状态码: {resp.status}')
    result = json.loads(resp.read().decode('utf-8'))
    print('响应:', json.dumps(result, indent=2, ensure_ascii=False)[:500])
except urllib.error.HTTPError as e:
    print(f'HTTP错误: {e.code}')
    error_body = e.read().decode('utf-8')
    print('错误详情:', error_body[:2000])
except Exception as e:
    print(f'其他错误: {type(e).__name__}: {e}')
