import urllib.request
import json

# 使用用户提供的token
token = 'eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJ1c2VyX2lkIjozLCJ1c2VybmFtZSI6IjE4OTExNjIyNzExIiwicmVhbF9uYW1lIjoiXHU1ZjIwXHU1OTI3XHU1OTJiIiwicm9sZSI6ImRvY3RvciIsImV4cCI6MTc4MTc2NjY3MX0.jckOcfzO5CNTMGC1N0GDbZGrP9xPnkrEIR3v4LUMIXg'

print('=== 测试 /patients 接口 ===')
try:
    req = urllib.request.Request('http://localhost:9997/patients', headers={
        'Authorization': f'Bearer {token}'
    })
    resp = urllib.request.urlopen(req, timeout=10)
    data = json.loads(resp.read().decode('utf-8'))
    print('成功! 患者数量:', len(data))
    for p in data:
        print('  -', p['name'], '(phone:', p.get('phone', ''), ')')
except urllib.error.HTTPError as e:
    print('HTTP错误', e.code)
    error_body = e.read().decode('utf-8')
    print('错误详情:', error_body)
except Exception as e:
    print('失败:', e)
