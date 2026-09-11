"""Quick progress check"""
import psycopg2

conn = psycopg2.connect(
    host='localhost',
    port=5432,
    dbname='omop_cdm_54',
    user='postgres',
    password='postgres'
)
cur = conn.cursor()
cur.execute('SELECT COUNT(*) AS total, COUNT(concept_name_cn) AS translated FROM omop_cdm_54.concept')
result = cur.fetchone()
translated = result[1] or 0
total = result[0] or 1
pct = (translated / total) * 100
print(f'Total: {total:,}')
print(f'Translated: {translated:,}')
print(f'Progress: {pct:.2f}%')
cur.close()
conn.close()
