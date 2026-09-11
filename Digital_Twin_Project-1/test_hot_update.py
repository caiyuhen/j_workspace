"""
测试配置热更新和数据迁移功能
"""
import os
import sys
import asyncio
import httpx
import shutil

# 测试配置
TEST_DATA_DIR = "D:/worksl/clean/Digital_Twin_Project/test_new_data"
LICENSE_SERVICE_URL = "http://127.0.0.1:9006"
GATEWAY_URL = "http://127.0.0.1:9997"

# 全局变量
token = None

async def login():
    """登录获取token"""
    global token
    async with httpx.AsyncClient() as client:
        resp = await client.post(
            f"{GATEWAY_URL}/api/auth/login",
            json={"username": "admin", "password": "admin123"}
        )
        if resp.status_code == 200:
            data = resp.json()
            token = data.get("access_token")
            print(f"登录成功，token获取成功")
            return True
        else:
            print(f"登录失败: {resp.status_code}")
            return False

async def get_system_config():
    """获取当前系统配置"""
    async with httpx.AsyncClient() as client:
        resp = await client.get(
            f"{GATEWAY_URL}/api/system/config",
            headers={"Authorization": f"Bearer {token}"}
        )
        if resp.status_code == 200:
            return resp.json()
        else:
            print(f"获取配置失败: {resp.status_code}")
            return None

async def update_config(new_data_dir):
    """更新数据目录配置"""
    async with httpx.AsyncClient() as client:
        resp = await client.post(
            f"{GATEWAY_URL}/api/system/update-config",
            json={"data_dir": new_data_dir},
            headers={"Authorization": f"Bearer {token}"}
        )
        if resp.status_code == 200:
            return resp.json()
        else:
            print(f"更新配置失败: {resp.status_code} - {resp.text}")
            return None

async def refresh_config():
    """强制刷新配置缓存"""
    async with httpx.AsyncClient() as client:
        resp = await client.post(
            f"{GATEWAY_URL}/api/system/refresh-config",
            headers={"Authorization": f"Bearer {token}"}
        )
        if resp.status_code == 200:
            return resp.json()
        else:
            print(f"刷新配置失败: {resp.status_code} - {resp.text}")
            return None

def create_test_files(old_data_dir):
    """在旧目录创建测试文件"""
    test_files = [
        ("patients/test_patient.json", '{"name": "测试患者", "age": 18}'),
        ("uploads/test_file.txt", "这是一个测试文件"),
        ("logs/app.log", "测试日志内容")
    ]
    
    for rel_path, content in test_files:
        full_path = os.path.join(old_data_dir, rel_path)
        os.makedirs(os.path.dirname(full_path), exist_ok=True)
        with open(full_path, 'w', encoding='utf-8') as f:
            f.write(content)
        print(f"创建测试文件: {full_path}")

def verify_files_copied(old_data_dir, new_data_dir):
    """验证文件是否复制成功"""
    test_files = [
        "patients/test_patient.json",
        "uploads/test_file.txt",
        "logs/app.log"
    ]
    
    copied_count = 0
    missing_count = 0
    
    for rel_path in test_files:
        old_path = os.path.join(old_data_dir, rel_path)
        new_path = os.path.join(new_data_dir, rel_path)
        
        if os.path.exists(new_path):
            # 验证内容一致
            with open(old_path, 'r', encoding='utf-8') as f1:
                old_content = f1.read()
            with open(new_path, 'r', encoding='utf-8') as f2:
                new_content = f2.read()
            
            if old_content == new_content:
                print(f"✓ 文件复制成功: {rel_path}")
                copied_count += 1
            else:
                print(f"✗ 文件内容不一致: {rel_path}")
                missing_count += 1
        else:
            print(f"✗ 文件未复制: {rel_path}")
            missing_count += 1
    
    return copied_count, missing_count

async def main():
    print("=" * 60)
    print("测试配置热更新和数据迁移功能")
    print("=" * 60)
    
    # 1. 登录
    print("\n1. 登录系统...")
    if not await login():
        print("登录失败，退出测试")
        return
    
    # 2. 获取当前配置
    print("\n2. 获取当前系统配置...")
    config = await get_system_config()
    if not config:
        return
    
    old_data_dir = config.get("data_dir", "")
    print(f"当前数据目录: {old_data_dir}")
    
    # 3. 在旧目录创建测试文件
    print("\n3. 在旧目录创建测试文件...")
    create_test_files(old_data_dir)
    
    # 4. 更新配置到新目录
    print(f"\n4. 更新数据目录到: {TEST_DATA_DIR}")
    result = await update_config(TEST_DATA_DIR)
    if not result:
        return
    
    print(f"更新结果: {result}")
    
    if result.get("copied"):
        copied = result["copied"]
        print(f"复制统计: {copied['directories']} 个目录, {copied['files']} 个文件")
        print(f"从: {copied['from']}")
        print(f"到: {copied['to']}")
    
    # 5. 强制刷新配置缓存
    print("\n5. 强制刷新Gateway配置缓存...")
    refresh_result = await refresh_config()
    if refresh_result:
        print(f"刷新成功: {refresh_result}")
    
    # 6. 验证配置已更新
    print("\n6. 验证配置是否已更新...")
    new_config = await get_system_config()
    if new_config:
        print(f"新数据目录: {new_config.get('data_dir')}")
        
        if new_config.get("data_dir") == TEST_DATA_DIR:
            print("✓ 配置已成功更新！")
        else:
            print("✗ 配置更新失败")
            return
    
    # 7. 验证文件复制
    print("\n7. 验证文件复制情况...")
    copied_count, missing_count = verify_files_copied(old_data_dir, TEST_DATA_DIR)
    
    if missing_count == 0:
        print(f"\n✓ 所有 {copied_count} 个文件均已成功复制！")
    else:
        print(f"\n✗ 有 {missing_count} 个文件未复制成功")
    
    # 8. 清理测试目录
    print("\n8. 清理测试目录...")
    if os.path.exists(TEST_DATA_DIR):
        shutil.rmtree(TEST_DATA_DIR)
        print(f"已清理测试目录: {TEST_DATA_DIR}")
    
    print("\n" + "=" * 60)
    print("测试完成！")
    print("=" * 60)

if __name__ == "__main__":
    asyncio.run(main())