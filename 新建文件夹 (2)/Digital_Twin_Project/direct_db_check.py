import sqlite3
import os

# 检查两个数据库
db_paths = [
    "services/patient-service/data/patients/patients.db",
    "services/patient-service/src/data/patients/patients.db",
]

for db_path in db_paths:
    if not os.path.exists(db_path):
        print(f"\n不存在: {db_path}")
        continue
    
    print(f"\n{'='*60}")
    print(f"数据库: {db_path}")
    print(f"{'='*60}")
    
    conn = sqlite3.connect(db_path)
    cursor = conn.cursor()
    
    # 查询所有患者
    cursor.execute("SELECT id, name, phone FROM patients ORDER BY id")
    rows = cursor.fetchall()
    print(f"患者数量: {len(rows)}")
    print("患者列表:")
    for row in rows:
        marker = " ⚠️" if row[1] and row[1].startswith('tmp') else ""
        print(f"  ID:{row[0]}, 姓名:{row[1]}, 手机号:{row[2]}{marker}")
    
    # 查找tmp患者
    cursor.execute("SELECT name FROM patients WHERE name LIKE 'tmp%'")
    tmp_rows = cursor.fetchall()
    print(f"\ntmp患者: {[r[0] for r in tmp_rows]}")
    
    conn.close()