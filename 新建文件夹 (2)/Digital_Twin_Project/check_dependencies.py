#!/usr/bin/env python3
"""检查所有依赖是否安装正确"""

import sys
import subprocess

def check_sqlite3():
    """检查SQLite3是否可用"""
    try:
        import sqlite3
        print("[✓] SQLite3 模块可用")
        
        # 测试连接
        conn = sqlite3.connect(":memory:")
        cursor = conn.cursor()
        cursor.execute("CREATE TABLE test (id INTEGER)")
        cursor.execute("INSERT INTO test VALUES (1)")
        conn.commit()
        print("[✓] SQLite3 连接测试通过")
        conn.close()
        return True
    except ImportError as e:
        print(f"[✗] SQLite3 模块缺失: {e}")
        return False
    except Exception as e:
        print(f"[✗] SQLite3 测试失败: {e}")
        return False

def check_python_version():
    """检查Python版本"""
    version = sys.version_info
    if version >= (3, 9):
        print(f"[✓] Python 版本: {version.major}.{version.minor}.{version.micro}")
        return True
    else:
        print(f"[✗] Python 版本过低: {version.major}.{version.minor}.{version.micro} (需要 >= 3.9)")
        return False

def check_required_packages():
    """检查必需的包"""
    required = [
        'fastapi', 'uvicorn', 'pydantic', 'jose', 
        'bcrypt', 'httpx', 'aiofiles'
    ]
    
    missing = []
    for pkg in required:
        try:
            __import__(pkg)
            print(f"[✓] {pkg}")
        except ImportError:
            missing.append(pkg)
            print(f"[✗] {pkg} 缺失")
    
    return missing

def check_optional_packages():
    """检查可选包"""
    optional = [
        'numpy', 'pandas', 'plotly', 'scipy',
        'pillow', 'pydicom', 'pdfplumber',
        'rapidocr_onnxruntime', 'pymupdf'
    ]
    
    missing = []
    for pkg in optional:
        try:
            __import__(pkg)
            print(f"[✓] {pkg}")
        except ImportError:
            missing.append(pkg)
            print(f"[⚠] {pkg} 缺失 (某些服务可能无法运行)")
    
    return missing

if __name__ == "__main__":
    print("=" * 60)
    print("数字孪生项目 - 依赖检查工具")
    print("=" * 60)
    print()
    
    print("1. Python 版本检查:")
    check_python_version()
    print()
    
    print("2. SQLite3 检查:")
    check_sqlite3()
    print()
    
    print("3. 必需包检查:")
    required_missing = check_required_packages()
    print()
    
    print("4. 可选包检查:")
    optional_missing = check_optional_packages()
    print()
    
    print("=" * 60)
    if required_missing:
        print(f"需要安装的必需包: {', '.join(required_missing)}")
        print(f"运行: pip install {' '.join(required_missing)}")
    else:
        print("✓ 所有必需依赖已安装")
    
    if optional_missing:
        print(f"\n可选包缺失: {', '.join(optional_missing)}")
        print(f"运行: pip install {' '.join(optional_missing)}")
    
    print("=" * 60)