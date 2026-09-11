import sqlite3
import os

# 找到正确的数据库路径
db_path = "services/patient-service/src/data/patients/patients.db"

print(f"清理数据库: {db_path}")
print("=" * 50)

if not os.path.exists(db_path):
    print("数据库文件不存在！")
    exit(1)

conn = sqlite3.connect(db_path)
cursor = conn.cursor()

# 查询所有患者
cursor.execute("SELECT id, name, phone FROM patients ORDER BY id")
rows = cursor.fetchall()
print(f"当前患者数量: {len(rows)}")
print("患者列表:")
for row in rows:
    print(f"  ID:{row[0]}, 姓名:{row[1]}, 手机号:{row[2]}")

# 找出tmp患者
cursor.execute("SELECT id, name FROM patients WHERE name LIKE 'tmp%'")
tmp_rows = cursor.fetchall()
print(f"\n找到 {len(tmp_rows)} 个tmp患者:")
for row in tmp_rows:
    print(f"  ID:{row[0]}, 姓名:{row[1]}")

# 删除tmp患者
if tmp_rows:
    print("\n删除tmp患者...")
    deleted_count = 0
    for row in tmp_rows:
        patient_id = row[0]
        patient_name = row[1]
        cursor.execute("DELETE FROM patients WHERE id = ?", (patient_id,))
        print(f"  已删除: {patient_name}")
        deleted_count += 1
    
    conn.commit()
    print(f"\n共删除 {deleted_count} 个tmp患者")

# 再次查询确认
cursor.execute("SELECT id, name FROM patients ORDER BY id")
rows_after = cursor.fetchall()
print(f"\n清理后患者数量: {len(rows_after)}")
print("剩余患者:")
for row in rows_after:
    print(f"  ID:{row[0]}, 姓名:{row[1]}")

# 检查是否还有tmp患者
cursor.execute("SELECT name FROM patients WHERE name LIKE 'tmp%'")
remaining_tmp = cursor.fetchall()
if remaining_tmp:
    print(f"\n⚠️  仍有tmp患者: {[r[0] for r in remaining_tmp]}")
else:
    print("\n✅ 所有tmp患者已清理")

conn.close()

print("\n现在重启服务后，tmp患者应该消失了")