import urllib.request
import json
import os

# 检查各服务源码中定义的端口
services_sources = {
    'license': (r'd:\worksl\clean\Digital_Twin_Project\services\license-service\src\main.py', 'License Service'),
    'patient': (r'd:\worksl\clean\Digital_Twin_Project\services\patient-service\src\main.py', 'Patient Service'),
    'simulation': (r'd:\worksl\clean\Digital_Twin_Project\services\simulation-service\src\main.py', 'Simulation Service'),
    'visualization': (r'd:\worksl\clean\Digital_Twin_Project\services\visualization-service\src\main.py', 'Visualization Service'),
    'ocr': (r'd:\worksl\clean\Digital_Twin_Project\services\ocr-service\src\main.py', 'OCR Service'),
    'xray': (r'd:\worksl\clean\Digital_Twin_Project\services\xray-analysis-service\src\main.py', 'X-Ray Service'),
}

print('=== 检查各服务源码中的端口定义 ===')
for key, (path, name) in services_sources.items():
    try:
        with open(path, 'r', encoding='utf-8') as f:
            content = f.read()
        # 查找端口定义
        import re
        port_matches = re.findall(r'port\s*[:=]\s*(\d+)', content, re.IGNORECASE)
        env_port = re.findall(r'os\.getenv.*?(\d{4})', content)
        default_port = re.findall(r'DEFAULT.*?PORT|DEFAULT_PORT.*?(\d{4})', content)
        print(f'  {name}:')
        print(f'    port关键词匹配: {port_matches}')
        print(f'    os.getenv中的端口: {env_port}')
    except Exception as e:
        print(f'  {name}: 读取失败 - {e}')

print()
print('=== 检查当前所有端口监听 ===')
import subprocess
result = subprocess.run(['netstat', '-ano'], capture_output=True, text=True)
lines = result.stdout.split('\n')
ports_to_check = ['8001', '8002', '8004', '8005', '8006', '9001', '9002', '9004', '9005', '9006', '9013', '9997']
for line in lines:
    for port in ports_to_check:
        if f':{port}' in line and 'LISTENING' in line:
            print(f'  LISTENING: {line.strip()}')

print()
print('=== 健康检查测试 ===')
health_checks = {
    'License 8006': 'http://localhost:8006/health',
    'License 9006': 'http://localhost:9006/health',
    'Patient 9013': 'http://localhost:9013/health',
    'Simulation 8001': 'http://localhost:8001/health',
    'Simulation 9002': 'http://localhost:9002/health',
    'Visualization 8002': 'http://localhost:8002/health',
    'Visualization 9001': 'http://localhost:9001/health',
    'OCR 8004': 'http://localhost:8004/health',
    'OCR 9004': 'http://localhost:9004/health',
    'X-Ray 8005': 'http://localhost:8005/health',
    'X-Ray 9005': 'http://localhost:9005/health',
    'Report Gateway 9997': 'http://localhost:9997/health',
}
for name, url in health_checks.items():
    try:
        resp = urllib.request.urlopen(url, timeout=2)
        data = json.loads(resp.read().decode('utf-8'))
        print(f'  ✓ {name}: OK')
    except Exception as e:
        print(f'  ✗ {name}: {type(e).__name__}')
