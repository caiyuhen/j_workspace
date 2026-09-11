import urllib.request
import json
from PIL import Image
import io

# 生成一个简单的测试图片
img = Image.new('RGB', (100, 100), color='gray')
img_bytes = io.BytesIO()
img.save(img_bytes, format='PNG')
png_data = img_bytes.getvalue()

# 用户的token
token = 'eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJ1c2VyX2lkIjoyLCJ1c2VybmFtZSI6InRlc3R1c2VyIiwicmVhbF9uYW1lIjoiXHU2ZDRiXHU4YmQ1XHU3NTI4XHU2MjM3Iiwicm9sZSI6ImRvY3RvciIsImV4cCI6MTc4MTg0ODIyMX0.mNbd4dwpeyn1GMjQNa3wHB-x9vjmNjGUNgsABejYwUc'

# 准备multipart form data
boundary = '----TestBoundaryRealPNG'
body_parts = [
    f'--{boundary}'.encode('utf-8'),
    b'Content-Disposition: form-data; name="workflow_type"',
    b'',
    b'xray_only',
    f'--{boundary}'.encode('utf-8'),
    b'Content-Disposition: form-data; name="treatment_type"',
    b'',
    b'Brace',
    f'--{boundary}'.encode('utf-8'),
    b'Content-Disposition: form-data; name="duration"',
    b'',
    b'24',
    f'--{boundary}'.encode('utf-8'),
    b'Content-Disposition: form-data; name="compliance"',
    b'',
    b'0.9',
    f'--{boundary}'.encode('utf-8'),
    b'Content-Disposition: form-data; name="coronal_xray_file"; filename="coronal_xray.png"',
    b'Content-Type: image/png',
    b'',
    png_data,
    f'--{boundary}'.encode('utf-8'),
    b'Content-Disposition: form-data; name="sagittal_xray_file"; filename="sagittal_xray.png"',
    b'Content-Type: image/png',
    b'',
    png_data,
    f'--{boundary}--'.encode('utf-8'),
    b'',
]

body = b'\r\n'.join(body_parts)

print(f'PNG文件大小: {len(png_data)} bytes')
print(f'请求体大小: {len(body)} bytes')
print()
print('=== 通过 Report Gateway 测试 ===')

try:
    req = urllib.request.Request(
        'http://localhost:9997/workflow/analyze',
        data=body,
        method='POST'
    )
    req.add_header('Content-Type', f'multipart/form-data; boundary={boundary}')
    req.add_header('Authorization', f'Bearer {token}')
    
    resp = urllib.request.urlopen(req, timeout=60)
    print(f'✓ 状态码: {resp.status}')
    result = json.loads(resp.read().decode('utf-8'))
    print('✓ 响应成功! patient_state:', list(result.get('patient_state', {}).keys())[:5])
except urllib.error.HTTPError as e:
    print(f'✗ HTTP错误: {e.code}')
    error_body = e.read().decode('utf-8')
    print('错误详情:', error_body[:1000])
except Exception as e:
    print(f'✗ 其他错误: {type(e).__name__}: {e}')

print()
print('=== 直接测试 X-Ray 服务 ===')

# 测试X-Ray服务
xray_parts = [
    f'--{boundary}'.encode('utf-8'),
    b'Content-Disposition: form-data; name="coronal_file"; filename="coronal_xray.png"',
    b'Content-Type: image/png',
    b'',
    png_data,
    f'--{boundary}'.encode('utf-8'),
    b'Content-Disposition: form-data; name="sagittal_file"; filename="sagittal_xray.png"',
    b'Content-Type: image/png',
    b'',
    png_data,
    f'--{boundary}--'.encode('utf-8'),
    b'',
]
xray_body = b'\r\n'.join(xray_parts)

try:
    req = urllib.request.Request(
        'http://127.0.0.1:8005/xray/analyze',
        data=xray_body,
        method='POST'
    )
    req.add_header('Content-Type', f'multipart/form-data; boundary={boundary}')
    
    resp = urllib.request.urlopen(req, timeout=60)
    print(f'✓ 状态码: {resp.status}')
    result = json.loads(resp.read().decode('utf-8'))
    print('✓ 响应成功!')
    print('  patient_state 字段:', list(result.get('patient_state', {}).keys()))
except urllib.error.HTTPError as e:
    print(f'✗ HTTP错误: {e.code}')
    error_body = e.read().decode('utf-8')
    print('错误详情:', error_body[:1000])
except Exception as e:
    print(f'✗ 其他错误: {type(e).__name__}: {e}')
