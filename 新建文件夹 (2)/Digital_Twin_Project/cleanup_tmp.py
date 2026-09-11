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
cursor.execute('SELECT COUNT(*) FROM patients')
total = cursor.fetchone()[0]
print(f'剩余患者数: {total}')

conn.close()
