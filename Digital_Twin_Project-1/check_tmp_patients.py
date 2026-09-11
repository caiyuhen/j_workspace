import sqlite3

db_path = 'd:/worksl/clean/Digital_Twin_Project/data/patients/patients.db'
conn = sqlite3.connect(db_path)
cursor = conn.cursor()

# 检查所有患者
cursor.execute('SELECT name, phone, user_id FROM patients ORDER BY created_at DESC')
rows = cursor.fetchall()
print('=== 当前数据库中的患者列表 ===')
print(f'总数: {len(rows)}')
print()
for row in rows:
    print(f'  - {row[0]} (phone: {row[1]}, user_id: {row[2]})')

# 检查是否有tmp患者
cursor.execute("SELECT COUNT(*) FROM patients WHERE name LIKE 'tmp%' OR name LIKE 'temp%'")
tmp_count = cursor.fetchone()[0]
print()
print(f'tmp/temp患者数量: {tmp_count}')

conn.close()
