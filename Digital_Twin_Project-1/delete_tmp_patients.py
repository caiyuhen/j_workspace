import sqlite3

db_path = 'd:/worksl/clean/Digital_Twin_Project/data/patients/patients.db'
conn = sqlite3.connect(db_path)
cursor = conn.cursor()

# 删除所有tmp患者
cursor.execute("DELETE FROM patients WHERE name LIKE 'tmp%' OR name LIKE 'temp%'")
deleted_count = cursor.rowcount
conn.commit()

print(f'已删除 {deleted_count} 个tmp患者')

# 验证删除结果
cursor.execute('SELECT name, phone, user_id FROM patients ORDER BY created_at DESC')
rows = cursor.fetchall()
print()
print('=== 删除后的患者列表 ===')
print(f'总数: {len(rows)}')
for row in rows:
    print(f'  - {row[0]} (phone: {row[1]}, user_id: {row[2]})')

conn.close()
