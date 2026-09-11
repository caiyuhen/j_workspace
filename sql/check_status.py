import psycopg2
from datetime import datetime

conn = psycopg2.connect(
    host="localhost",
    port=5432,
    dbname="omop_cdm_54",
    user="postgres",
    password="postgres"
)
cur = conn.cursor()
cur.execute("SELECT COUNT(*) AS total, COUNT(concept_name_cn) AS translated FROM omop_cdm_54.concept")
row = cur.fetchone()
total, translated = row[0], row[1]
percent = (translated / total * 100) if total > 0 else 0
print(f"Total: {total:,}")
print(f"Translated: {translated:,}")
print(f"Progress: {percent:.2f}%")
cur.close()
conn.close()
