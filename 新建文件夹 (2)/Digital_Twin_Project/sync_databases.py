import sqlite3
import os

print("=== 同步两个数据库 ===\n")

correct_db = "services/patient-service/data/patients/patients.db"
wrong_db = "services/patient-service/src/data/patients/patients.db"

# 读取正确数据库的所有患者
conn_correct = sqlite3.connect(correct_db)
cursor_correct = conn_correct.cursor()
cursor_correct.execute("SELECT id, name, phone, patient_id, age, gender, diagnosis, data, cobb_angle, user_id FROM patients ORDER BY id")
correct_rows = cursor_correct.fetchall()
conn_correct.close()

print(f"正确数据库患者数量: {len(correct_rows)}")

# 检查错误数据库的表结构
conn_wrong = sqlite3.connect(wrong_db)
cursor_wrong = conn_wrong.cursor()
cursor_wrong.execute("PRAGMA table_info(patients)")
columns = cursor_wrong.fetchall()
print(f"错误数据库的列: {[c[1] for c in columns]}")

# 清空错误数据库并重新插入正确数据
cursor_wrong.execute("DELETE FROM patients")
cursor_wrong.execute("DELETE FROM sqlite_sequence WHERE name='patients'")

# 重新插入数据
for row in correct_rows:
    # row: (id, name, phone, patient_id, age, gender, diagnosis, data, cobb_angle, user_id)
    cursor_wrong.execute('''
        INSERT INTO patients (user_id, name, phone, patient_id, age, gender, diagnosis, data, cobb_angle)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
    ''', (row[9], row[1], row[2], row[3], row[4], row[5], row[6], row[7], row[8]))

conn_wrong.commit()
print(f"已同步 {len(correct_rows)} 个患者到错误数据库")

# 验证
cursor_wrong.execute("SELECT COUNT(*) FROM patients")
count = cursor_wrong.fetchone()[0]
print(f"错误数据库当前患者数量: {count}")

cursor_wrong.execute("SELECT name FROM patients WHERE name LIKE 'tmp%' OR name LIKE 'temp%'")
tmp = cursor_wrong.fetchall()
if tmp:
    print(f"⚠️  仍有tmp患者: {[r[0] for r in tmp]}")
else:
    print("✅ 无tmp患者")

conn_wrong.close()