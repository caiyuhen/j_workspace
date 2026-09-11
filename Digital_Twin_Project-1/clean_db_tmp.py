import sqlite3
import os

# 找到数据库文件
db_path = os.path.join("services", "patient-service", "data", "patients", "patients.db")
if not os.path.exists(db_path):
    db_path = os.path.join("services", "patient-service", "src", "data", "patients", "patients.db")
if not os.path.exists(db_path):
    db_path = os.path.join("services", "patient-service", "src", "patients.db")

print(f"数据库路径: {db_path}")

if not os.path.exists(db_path):
    print("数据库文件不存在！")
    exit(1)

conn = sqlite3.connect(db_path)
cursor = conn.cursor()

# 查询所有患者
cursor.execute("SELECT id, name, phone FROM patients ORDER BY name")
rows = cursor.fetchall()
print(f"\n当前数据库中共有 {len(rows)} 个患者:")
for row in rows:
    print(f"  ID: {row[0]}, 姓名: {row[1]}, 手机号: {row[2]}")

# 找出临时患者
cursor.execute("SELECT id, name FROM patients WHERE name LIKE 'tmp%' OR name LIKE 'temp%'")
tmp_rows = cursor.fetchall()
print(f"\n找到 {len(tmp_rows)} 个临时患者:")
for row in tmp_rows:
    print(f"  ID: {row[0]}, 姓名: {row[1]}")

if tmp_rows:
    confirm = input("\n确定要删除这些临时患者吗？(y/n): ")
    if confirm.lower() == 'y':
        deleted_count = 0
        for row in tmp_rows:
            patient_id = row[0]
            patient_name = row[1]
            cursor.execute("DELETE FROM patients WHERE id = ?", (patient_id,))
            print(f"已删除: {patient_name}")
            deleted_count += 1
        conn.commit()
        print(f"\n共删除 {deleted_count} 个临时患者")
        
        # 再次查询确认
        cursor.execute("SELECT id, name FROM patients ORDER BY name")
        rows_after = cursor.fetchall()
        print(f"\n清理后数据库中共有 {len(rows_after)} 个患者:")
        for row in rows_after:
            print(f"  ID: {row[0]}, 姓名: {row[1]}")
    else:
        print("取消删除")

conn.close()