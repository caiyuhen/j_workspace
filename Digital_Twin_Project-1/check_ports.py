import urllib.request
import json

# Report Gateway配置的默认端口 vs 实际服务端口
config = {
    'LICENSE_SERVICE_URL': 'http://127.0.0.1:9006',
    'PATIENT_SERVICE_URL': 'http://127.0.0.1:9013',
    'SIMULATION_SERVICE_URL': 'http://127.0.0.1:9002',
    'VISUALIZATION_SERVICE_URL': 'http://127.0.0.1:9001',
    'OCR_SERVICE_URL': 'http://127.0.0.1:9004',
    'XRAY_SERVICE_URL': 'http://127.0.0.1:9005',
}

# 检查配置的端口
print('=== 检查Report Gateway配置的端口是否可访问 ===')
for name, url in config.items():
    try:
        resp = urllib.request.urlopen(f"{url}/health", timeout=3)
        data = json.loads(resp.read().decode('utf-8'))
        print(f'✓ {name} ({url}): 可访问')
    except Exception as e:
        print(f'✗ {name} ({url}): 不可访问 ({type(e).__name__})')

print()
print('=== 检查实际运行的端口 ===')
actual_ports = {
    'License Service': 8006,
    'Patient Service': 9013,
    'Simulation Service': 8001,
    'Visualization Service': 8002,
    'OCR Service': 8004,
    'X-Ray Service': 8005,
}
for name, port in actual_ports.items():
    try:
        resp = urllib.request.urlopen(f"http://localhost:{port}/health", timeout=3)
        data = json.loads(resp.read().decode('utf-8'))
        print(f'✓ {name} (port {port}): 运行正常')
    except Exception as e:
        print(f'✗ {name} (port {port}): 不可访问')
