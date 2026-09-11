import sqlite3
import os

print("=== 修复数据库路径和清理tmp患者 ===\n")

# 1. 清理错误的数据库中的tmp患者
wrong_db = "services/patient-service/src/data/patients/patients.db"
print(f"1. 清理错误数据库: {wrong_db}")
if os.path.exists(wrong_db):
    conn = sqlite3.connect(wrong_db)
    cursor = conn.cursor()
    
    # 查看当前患者
    cursor.execute("SELECT id, name FROM patients ORDER BY id")
    rows = cursor.fetchall()
    print(f"   当前患者数量: {len(rows)}")
    
    # 删除tmp患者
    cursor.execute("DELETE FROM patients WHERE name LIKE 'tmp%' OR name LIKE 'temp%'")
    deleted = cursor.rowcount
    conn.commit()
    print(f"   删除了 {deleted} 个tmp患者")
    
    # 再次查看
    cursor.execute("SELECT COUNT(*) FROM patients")
    count = cursor.fetchone()[0]
    print(f"   清理后患者数量: {count}")
    conn.close()
else:
    print(f"   文件不存在")

# 2. 对比两个数据库
print("\n2. 对比两个数据库:")
correct_db = "services/patient-service/data/patients/patients.db"

for db_path, label in [(correct_db, "正确数据库"), (wrong_db, "错误数据库")]:
    if os.path.exists(db_path):
        conn = sqlite3.connect(db_path)
        cursor = conn.cursor()
        cursor.execute("SELECT id, name, phone FROM patients ORDER BY id")
        rows = cursor.fetchall()
        print(f"\n   {label} ({db_path}):")
        print(f"   患者数量: {len(rows)}")
        for row in rows:
            print(f"     - ID:{row[0]}, 姓名:{row[1]}, 手机号:{row[2]}")
        conn.close()