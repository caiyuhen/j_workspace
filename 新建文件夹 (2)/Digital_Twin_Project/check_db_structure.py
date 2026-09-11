import sqlite3

conn = sqlite3.connect('data/patients/patients.db')
cursor = conn.cursor()

# 检查表结构
cursor.execute('PRAGMA table_info(patients)')
columns = cursor.fetchall()
print('表结构:')
for col in columns:
    print(f'  {col[1]} ({col[2]})')

# 检查是否有created_at列
has_created_at = any(col[1] == 'created_at' for col in columns)
print(f'\n是否有created_at列: {has_created_at}')

# 尝试查询数据
print('\n查询数据:')
try:
    cursor.execute('SELECT id, name, phone FROM patients LIMIT 3')
    rows = cursor.fetchall()
    print(f'前3条数据: {rows}')
except Exception as e:
    print(f'查询错误: {e}')

conn.close()