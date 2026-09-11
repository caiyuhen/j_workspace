#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
Import OMOP CDM vocabulary CSV (tab-separated) files into PostgreSQL.
Target: postgres:postgres@localhost:5432/omop_cdm_54, schema omop_cdm_54
"""

import psycopg2
import sys
import os
import time

DB_CONFIG = {
    'host': 'localhost',
    'port': 5432,
    'dbname': 'omop_cdm_54',
    'user': 'postgres',
    'password': 'postgres',
}

DATA_DIR = r'D:\d\sql'

# Mapping: csv_filename -> (table_name, column_list_from_csv, needs_table_creation, create_sql)
TABLES = [
    {
        'csv': 'CONCEPT.csv',
        'table': 'concept',
        'columns': ['concept_id', 'concept_name', 'domain_id', 'vocabulary_id',
                     'concept_class_id', 'standard_concept', 'concept_code',
                     'valid_start_date', 'valid_end_date', 'invalid_reason'],
        'create_sql': None,  # table already exists
    },
    {
        'csv': 'CONCEPT_ANCESTOR.csv',
        'table': 'concept_ancestor',
        'columns': ['ancestor_concept_id', 'descendant_concept_id',
                     'min_levels_of_separation', 'max_levels_of_separation'],
        'create_sql': None,
    },
    {
        'csv': 'CONCEPT_CLASS.csv',
        'table': 'concept_class',
        'columns': ['concept_class_id', 'concept_class_name', 'concept_class_concept_id'],
        'create_sql': None,
    },
    {
        'csv': 'CONCEPT_CPT4.csv',
        'table': 'concept_cpt4',
        'columns': ['concept_id', 'concept_name', 'domain_id', 'vocabulary_id',
                     'concept_class_id', 'standard_concept', 'concept_code',
                     'valid_start_date', 'valid_end_date', 'invalid_reason'],
        'create_sql': None,
    },
    {
        'csv': 'CONCEPT_RELATIONSHIP.csv',
        'table': 'concept_relationship',
        'columns': ['concept_id_1', 'concept_id_2', 'relationship_id',
                     'valid_start_date', 'valid_end_date', 'invalid_reason'],
        'create_sql': None,
    },
    {
        'csv': 'CONCEPT_SYNONYM.csv',
        'table': 'concept_synonym',
        'columns': ['concept_id', 'concept_synonym_name', 'language_concept_id'],
        'create_sql': None,
    },
    {
        'csv': 'DRUG_STRENGTH.csv',
        'table': 'drug_strength',
        'columns': ['drug_concept_id', 'ingredient_concept_id', 'amount_value',
                     'amount_unit_concept_id', 'numerator_value', 'numerator_unit_concept_id',
                     'denominator_value', 'denominator_unit_concept_id', 'box_size',
                     'valid_start_date', 'valid_end_date', 'invalid_reason'],
        'create_sql': """CREATE TABLE IF NOT EXISTS omop_cdm_54.drug_strength (
            drug_concept_id           INTEGER   NOT NULL,
            ingredient_concept_id     INTEGER   NOT NULL,
            amount_value              NUMERIC,
            amount_unit_concept_id    INTEGER,
            numerator_value           NUMERIC,
            numerator_unit_concept_id INTEGER,
            denominator_value         NUMERIC,
            denominator_unit_concept_id INTEGER,
            box_size                  NUMERIC,
            valid_start_date          DATE      NOT NULL,
            valid_end_date            DATE      NOT NULL,
            invalid_reason            VARCHAR(1)
        )""",
    },
]


def format_size(size_bytes):
    if size_bytes < 1024:
        return f"{size_bytes} B"
    elif size_bytes < 1024**2:
        return f"{size_bytes/1024:.1f} KB"
    elif size_bytes < 1024**3:
        return f"{size_bytes/1024**2:.1f} MB"
    else:
        return f"{size_bytes/1024**3:.2f} GB"


def import_table(conn, table_info):
    csv_path = os.path.join(DATA_DIR, table_info['csv'])
    table_name = table_info['table']
    columns = table_info['columns']
    full_table = f'omop_cdm_54.{table_name}'

    file_size = os.path.getsize(csv_path)
    print(f"\n{'='*60}")
    print(f"  Table: {full_table}")
    print(f"  File:  {table_info['csv']} ({format_size(file_size)})")
    print(f"  Cols:  {', '.join(columns)}")
    print(f"{'='*60}")

    cur = conn.cursor()

    # Create table if needed
    if table_info['create_sql']:
        print(f"  Creating table {full_table}...")
        cur.execute(table_info['create_sql'])
        conn.commit()
        print(f"  Table created.")

    # Truncate
    print(f"  Truncating {full_table}...")
    cur.execute(f"TRUNCATE TABLE {full_table}")
    conn.commit()

    # Build COPY command
    col_list = ', '.join(columns)
    copy_sql = f"""COPY {full_table} ({col_list}) FROM STDIN WITH (
        FORMAT text,
        DELIMITER E'\\t',
        HEADER true,
        NULL ''
    )"""

    print(f"  Importing data...")
    start = time.time()

    with open(csv_path, 'r', encoding='utf-8', errors='replace') as f:
        cur.copy_expert(copy_sql, f)

    conn.commit()
    elapsed = time.time() - start

    # Verify
    cur.execute(f"SELECT count(*) FROM {full_table}")
    row_count = cur.fetchone()[0]

    speed = file_size / elapsed if elapsed > 0 else 0
    print(f"  Done: {row_count:,} rows in {elapsed:.1f}s ({format_size(speed)}/s)")

    cur.close()
    return row_count, elapsed


def main():
    print("Connecting to PostgreSQL...")
    conn = psycopg2.connect(**DB_CONFIG)
    conn.autocommit = False
    print(f"Connected to {DB_CONFIG['host']}:{DB_CONFIG['port']}/{DB_CONFIG['dbname']}")

    total_start = time.time()
    results = []

    for table_info in TABLES:
        csv_path = os.path.join(DATA_DIR, table_info['csv'])
        if not os.path.exists(csv_path):
            print(f"  SKIP: {table_info['csv']} not found")
            continue
        try:
            rows, elapsed = import_table(conn, table_info)
            results.append((table_info['table'], rows, elapsed, 'OK'))
        except Exception as e:
            conn.rollback()
            print(f"  ERROR: {e}")
            results.append((table_info['table'], 0, 0, str(e)))

    conn.close()
    total_elapsed = time.time() - total_start

    print(f"\n{'='*60}")
    print(f"  IMPORT SUMMARY")
    print(f"{'='*60}")
    print(f"  {'Table':<30s} {'Rows':>15s} {'Time':>10s}  Status")
    print(f"  {'-'*30} {'-'*15} {'-'*10}  {'-'*10}")
    for table, rows, elapsed, status in results:
        print(f"  {table:<30s} {rows:>15,} {elapsed:>8.1f}s  {status}")
    print(f"\n  Total time: {total_elapsed:.1f}s")
    print(f"{'='*60}")


if __name__ == '__main__':
    main()
