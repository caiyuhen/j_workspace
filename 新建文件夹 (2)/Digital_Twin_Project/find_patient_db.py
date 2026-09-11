import os

# 检查所有可能的数据库路径
possible_paths = [
    "services/patient-service/data/patients/patients.db",
    "services/patient-service/src/data/patients/patients.db",
    "services/patient-service/src/patients.db",
    "data/patients/patients.db",
]

print("=== 查找 Patient Service 数据库 ===")

for path in possible_paths:
    if os.path.exists(path):
        print(f"\n找到数据库: {path}")
        print(f"  文件大小: {os.path.getsize(path)} bytes")
        
        # 检查数据库内容
        import sqlite3
        conn = sqlite3.connect(path)
        cursor = conn.cursor()
        
        # 表结构
        cursor.execute("SELECT name FROM sqlite_master WHERE type='table'")
        tables = cursor.fetchall()
        print(f"  表: {[t[0] for t in tables]}")
        
        # 患者数量
        cursor.execute("SELECT COUNT(*) FROM patients")
        count = cursor.fetchone()[0]
        print(f"  患者数量: {count}")
        
        # 患者列表
        cursor.execute("SELECT id, name FROM patients ORDER BY created_at DESC")
        rows = cursor.fetchall()
        print(f"  患者列表: {[r[1] for r in rows]}")
        
        # 是否有tmp患者
        cursor.execute("SELECT name FROM patients WHERE name LIKE 'tmp%'")
        tmp_rows = cursor.fetchall()
        if tmp_rows:
            print(f"  ⚠️  tmp患者: {[r[0] for r in tmp_rows]}")
        else:
            print("  ✅ 没有tmp患者")
        
        conn.close()
    else:
        print(f"\n不存在: {path}")