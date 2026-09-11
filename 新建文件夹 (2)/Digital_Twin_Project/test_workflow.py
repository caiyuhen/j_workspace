import urllib.request
import json
import base64

# 用户的token
token = 'eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJ1c2VyX2lkIjoyLCJ1c2VybmFtZSI6InRlc3R1c2VyIiwicmVhbF9uYW1lIjoiXHU2ZDRiXHU4YmQ1XHU3NTI4XHU2MjM3Iiwicm9sZSI6ImRvY3RvciIsImV4cCI6MTc4MTg0ODIyMX0.mNbd4dwpeyn1GMjQNa3wHB-x9vjmNjGUNgsABejYwUc'

# 准备multipart form data
boundary = '----TestBoundary12345'
body_lines = [
    f'--{boundary}',
    'Content-Disposition: form-data; name="workflow_type"',
    '',
    'xray_only',
    f'--{boundary}',
    'Content-Disposition: form-data; name="treatment_type"',
    '',
    'Brace',
    f'--{boundary}',
    'Content-Disposition: form-data; name="duration"',
    '',
    '24',
    f'--{boundary}',
    'Content-Disposition: form-data; name="compliance"',
    '',
    '0.9',
    f'--{boundary}',
    'Content-Disposition: form-data; name="coronal_xray_file"; filename="coronal_xray.png"',
    'Content-Type: image/png',
    '',
    # 简单的PNG文件占位符
    '\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x06\x00\x00\x00\x1f\x15\xc4\x89\x00\x00\x00\nIDATx\x9cc\xfa\xcf\x00\x00\x00\x02\x00\x01\xe2!\xbc3\x00\x00\x00\x00IEND\xaeB`\x82',
    f'--{boundary}',
    'Content-Disposition: form-data; name="sagittal_xray_file"; filename="sagittal_xray.png"',
    'Content-Type: image/png',
    '',
    # 简单的PNG文件占位符
    '\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x06\x00\x00\x00\x1f\x15\xc4\x89\x00\x00\x00\nIDATx\x9cc\xfa\xcf\x00\x00\x00\x02\x00\x01\xe2!\xbc3\x00\x00\x00\x00IEND\xaeB`\x82',
    f'--{boundary}--',
    '',
]

body = '\r\n'.join(body_lines).encode('utf-8')

print('=== 测试 /workflow/analyze 接口 ===')
print(f'请求体长度: {len(body)} bytes')
print()

try:
    req = urllib.request.Request(
        'http://localhost:9997/workflow/analyze',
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
    print('错误详情:', error_body[:1000])
except urllib.error.URLError as e:
    print(f'URL错误: {e.reason}')
except Exception as e:
    print(f'其他错误: {type(e).__name__}: {e}')
