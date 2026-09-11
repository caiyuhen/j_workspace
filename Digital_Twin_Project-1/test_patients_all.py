import urllib.request
import json

print('=== 测试 /patients/all 接口（内部接口）===')
try:
    resp = urllib.request.urlopen('http://localhost:9013/patients/all', timeout=10)
    data = json.loads(resp.read().decode('utf-8'))
    print('成功! 患者数量:', len(data))
    for p in data:
        print('  -', p['name'], '(phone:', p.get('phone', ''), ')')
except urllib.error.HTTPError as e:
    print('HTTP错误', e.code)
    error_body = e.read().decode('utf-8')
    print('错误详情:', error_body)
except Exception as e:
    print('失败:', type(e).__name__, str(e))
