#!/usr/bin/env python3
"""完整的依赖安装和环境配置脚本"""

import os
import subprocess
import sys

def run_command(cmd, cwd=None):
    """执行命令并返回结果"""
    try:
        result = subprocess.run(cmd, shell=True, cwd=cwd, capture_output=True, text=True)
        return result.returncode == 0, result.stdout, result.stderr
    except Exception as e:
        return False, "", str(e)

def install_packages():
    """安装所有依赖包"""
    print("=" * 60)
    print("安装依赖包...")
    print("=" * 60)
    
    packages = [
        "fastapi==0.104.1",
        "uvicorn==0.24.0",
        "pydantic==2.5.2",
        "python-jose[cryptography]==3.3.0",
        "bcrypt",
        "python-multipart==0.0.6",
        "httpx==0.25.2",
        "aiofiles",
        "numpy",
        "pandas",
        "plotly",
        "scipy",
        "pillow",
        "pydicom",
        "pdfplumber",
        "rapidocr_onnxruntime",
        "pymupdf"
    ]
    
    success, stdout, stderr = run_command(f"pip install {' '.join(packages)}")
    if success:
        print("[✓] 依赖包安装成功")
        print(stdout)
    else:
        print("[✗] 依赖包安装失败")
        print(stderr)
        return False
    return True

def create_directories():
    """创建必要的目录"""
    print("\n" + "=" * 60)
    print("创建目录结构...")
    print("=" * 60)
    
    dirs = [
        "data",
        "data/users",
        "data/patients",
        "data/license",
        "data/uploads",
        "data/logs"
    ]
    
    for d in dirs:
        try:
            os.makedirs(d, exist_ok=True)
            print(f"[✓] 创建目录: {d}")
        except Exception as e:
            print(f"[✗] 创建目录失败 {d}: {e}")
            return False
    return True

def create_system_config():
    """创建系统配置文件"""
    print("\n" + "=" * 60)
    print("创建系统配置...")
    print("=" * 60)
    
    import json
    import secrets
    
    config_path = os.path.join("data", "system_config.json")
    
    if os.path.exists(config_path):
        print(f"[⚠] 系统配置已存在: {config_path}")
        return True
    
    config = {
        "jwt_secret": secrets.token_hex(32),
        "system_initialized": False,
        "data_dir": os.path.abspath("data"),
        "created_at": None
    }
    
    try:
        with open(config_path, 'w', encoding='utf-8') as f:
            json.dump(config, f, ensure_ascii=False, indent=2)
        print(f"[✓] 系统配置创建完成: {config_path}")
        return True
    except Exception as e:
        print(f"[✗] 创建系统配置失败: {e}")
        return False

def main():
    """主函数"""
    print("=" * 60)
    print("数字孪生项目 - 完整安装脚本")
    print("=" * 60)
    
    # 步骤1: 安装依赖
    if not install_packages():
        print("\n[✗] 依赖安装失败，请检查网络连接")
        sys.exit(1)
    
    # 步骤2: 创建目录
    if not create_directories():
        print("\n[✗] 目录创建失败")
        sys.exit(1)
    
    # 步骤3: 创建系统配置
    if not create_system_config():
        print("\n[✗] 系统配置创建失败")
        sys.exit(1)
    
    print("\n" + "=" * 60)
    print("✓ 安装完成！")
    print("=" * 60)
    print("\n下一步：")
    print("1. 启动服务: python start_all_services.py")
    print("2. 访问: http://localhost:9997")
    print("3. 登录账号: admin / admin123")

if __name__ == "__main__":
    main()