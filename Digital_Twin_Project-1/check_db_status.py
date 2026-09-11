import sqlite3

db_path = 'd:/worksl/clean/Digital_Twin_Project/data/patients/patients.db'
conn = sqlite3.connect(db_path)
cursor = conn.cursor()

cursor.execute('SELECT COUNT(*) FROM patients')
total = cursor.fetchone()[0]

cursor.execute("SELECT COUNT(*) FROM patients WHERE name LIKE 'tmp%' OR name LIKE 'temp%'")
tmp_count = cursor.fetchone()[0]

cursor.execute('SELECT name, phone, user_id FROM patients ORDER BY user_id, name')
rows = cursor.fetchall()

print('=== 数据库状态 ===')
print(f'总患者数: {total}')
print(f'tmp患者数: {tmp_count}')
print()
print('患者列表:')
for row in rows:
    marker = ' [tmp]' if row[0].startswith('tmp') or row[0].startswith('temp') else ''
    print(f'  - {row[0]} (phone: {row[1]}, user_id: {row[2]}){marker}')

conn.close()
