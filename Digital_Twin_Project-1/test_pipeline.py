import urllib.request
import json
import httpx
import asyncio
from PIL import Image
import io

# 生成测试图片
img = Image.new('RGB', (200, 300), color='gray')
for y in range(300):
    for x in range(200):
        # 模拟X光图像
        val = 128 + int(60 * (1 if abs(x - 100) < 20 else 0.2) - abs(y - 150) / 10)
        img.putpixel((x, y), (val, val, val))
img_bytes = io.BytesIO()
img.save(img_bytes, format='PNG')
png_data = img_bytes.getvalue()

# 用户的token
token = 'eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJ1c2VyX2lkIjoyLCJ1c2VybmFtZSI6InRlc3R1c2VyIiwicmVhbF9uYW1lIjoiXHU2ZDRiXHU4YmQ1XHU3NTI4XHU2MjM3Iiwicm9sZSI6ImRvY3RvciIsImV4cCI6MTc4MTg0ODIyMX0.mNbd4dwpeyn1GMjQNa3wHB-x9vjmNjGUNgsABejYwUc'

async def test_xray_service():
    print('=== 1. 测试 X-Ray 服务 ===')
    async with httpx.AsyncClient(timeout=30.0) as client:
        files = {
            "file": ("test_xray.png", png_data, "image/png"),
        }
        resp = await client.post(
            "http://127.0.0.1:8005/xray/analyze",
            files=files,
            headers={"Authorization": f"Bearer {token}"}
        )
        print(f'状态码: {resp.status_code}')
        if resp.status_code == 200:
            result = resp.json()
            print(f'✓ X-Ray 成功!')
            print(f'  patient_state keys: {list(result["patient_state"].keys())[:5]}')
            return result["patient_state"]
        else:
            print(f'✗ 错误: {resp.text[:500]}')
            return None

async def test_simulation_service(patient_state):
    print('\n=== 2. 测试 Simulation 服务 ===')
    if not patient_state:
        print('跳过 - patient_state 为空')
        return None
    
    simulation_payload = {
        "patient_name": patient_state.get("name"),
        "initial_state": {
            "metrics": patient_state["metrics"],
            "curve_data": patient_state["curve_data"],
        },
        "treatment_plan": {
            "type": "Brace",
            "duration": 24,
            "compliance": 0.9,
        },
    }
    print(f'Simulation payload: {json.dumps(simulation_payload, indent=2, ensure_ascii=False)[:200]}')
    
    async with httpx.AsyncClient(timeout=30.0) as client:
        resp = await client.post(
            "http://127.0.0.1:8001/simulate",
            json=simulation_payload,
            headers={"Authorization": f"Bearer {token}"}
        )
        print(f'状态码: {resp.status_code}')
        if resp.status_code == 200:
            result = resp.json()
            print(f'✓ Simulation 成功!')
            print(f'  keys: {list(result.keys())[:10]}')
            return result
        else:
            print(f'✗ 错误: {resp.text[:1000]}')
            return None

async def test_visualization_service(simulation_result):
    print('\n=== 3. 测试 Visualization 服务 ===')
    if not simulation_result:
        print('跳过 - simulation_result 为空')
        return None
    
    print(f'Simulation result keys: {list(simulation_result.keys())}')
    
    async with httpx.AsyncClient(timeout=30.0) as client:
        resp = await client.post(
            "http://127.0.0.1:8002/render/evolution",
            json=simulation_result,
            headers={"Authorization": f"Bearer {token}"}
        )
        print(f'状态码: {resp.status_code}')
        if resp.status_code == 200:
            result = resp.json()
            print(f'✓ Visualization 成功!')
            print(f'  keys: {list(result.keys())}')
            return result
        else:
            print(f'✗ 错误: {resp.text[:1000]}')
            return None

async def test_full_pipeline():
    print('=' * 60)
    print('测试完整 pipeline')
    print('=' * 60)
    
    # 1. X-Ray
    patient_state = await test_xray_service()
    
    # 2. Simulation
    simulation_result = await test_simulation_service(patient_state)
    
    # 3. Visualization
    visualization_result = await test_visualization_service(simulation_result)
    
    print('\n' + '=' * 60)
    if patient_state and simulation_result and visualization_result:
        print('✓ 所有服务调用成功!')
    else:
        print('✗ Pipeline 中有失败的步骤')

if __name__ == "__main__":
    asyncio.run(test_full_pipeline())
