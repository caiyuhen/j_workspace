#!/usr/bin/env python
"""
OMOP CDM Data Migration (Python COPY)
Source: localhost:5432 / omop_cdm_54.omop_cdm_54
Target: 192.168.0.214:5432 / omop_cdm_54.omop_cdm_54
"""
import psycopg2
import subprocess
import os
import time
import sys
import tempfile

SRC = dict(host="localhost", port=5432, dbname="omop_cdm_54", user="postgres", password="postgres")
DST = dict(host="192.168.0.214", port=5432, dbname="omop_cdm_54", user="postgres", password="postgres")
SCHEMA = "omop_cdm_54"
PG_DUMP = r"D:\Program Files\PostgreSQL\18\bin\pg_dump.exe"
PSQL = r"D:\Program Files\PostgreSQL\18\bin\psql.exe"

TABLES = [
    "concept_class",
    "concept_cpt4",
    "drug_strength",
    "concept",
    "concept_synonym",
    "concept_relationship",
    "concept_ancestor",
]

LOG_FILE = r"D:\d\sql\migrate_progress.log"

def log(msg):
    ts = time.strftime("%Y-%m-%d %H:%M:%S")
    line = f"[{ts}] {msg}"
    print(line, flush=True)
    with open(LOG_FILE, "a", encoding="utf-8") as f:
        f.write(line + "\n")

def get_columns(conn, table):
    cur = conn.cursor()
    cur.execute("""
        SELECT column_name FROM information_schema.columns
        WHERE table_schema = %s AND table_name = %s
        ORDER BY ordinal_position
    """, (SCHEMA, table))
    return [r[0] for r in cur.fetchall()]

def create_schema_and_tables():
    """Use pg_dump for DDL, filter incompatible params, apply via psql."""
    log("Step 1: Creating schema and tables on target")

    env = os.environ.copy()
    env["PGPASSWORD"] = SRC["password"]

    # Dump schema only
    schema_file = r"D:\d\sql\omop_schema.sql"
    cmd = [
        PG_DUMP, "-h", SRC["host"], "-p", str(SRC["port"]),
        "-U", SRC["user"], "-d", SRC["dbname"],
        "-n", SCHEMA, "--schema-only", "--no-owner", "--no-privileges",
        "-f", schema_file
    ]
    r = subprocess.run(cmd, capture_output=True, text=True, env=env)
    if r.returncode != 0:
        log(f"  pg_dump failed: {r.stderr}")
        return False

    # Filter out PG17+ params not supported by PG15
    skip = ["transaction_timeout", "row_security", "default_table_access_method"]
    with open(schema_file, "r", encoding="utf-8") as f:
        lines = f.readlines()
    filtered = [l for l in lines if not any(s in l.lower() for s in skip)]

    filtered_file = r"D:\d\sql\omop_schema_filtered.sql"
    with open(filtered_file, "w", encoding="utf-8") as f:
        f.writelines(filtered)
    log(f"  Schema dumped and filtered ({len(filtered)} lines)")

    # Apply to target
    env_dst = os.environ.copy()
    env_dst["PGPASSWORD"] = DST["password"]
    cmd = [
        PSQL, "-h", DST["host"], "-p", str(DST["port"]),
        "-U", DST["user"], "-d", DST["dbname"],
        "-f", filtered_file
    ]
    r = subprocess.run(cmd, capture_output=True, text=True, env=env_dst)
    # Errors about "already exists" are OK
    if r.stderr:
        errs = [l for l in r.stderr.split("\n") if l.strip() and "already exists" not in l]
        if errs:
            log(f"  psql errors: {'; '.join(errs[:3])}")

    # Verify tables exist
    conn = psycopg2.connect(**DST)
    cur = conn.cursor()
    cur.execute("""
        SELECT count(*) FROM information_schema.tables
        WHERE table_schema = %s AND table_type = 'BASE TABLE'
    """, (SCHEMA,))
    count = cur.fetchone()[0]
    conn.close()
    log(f"  {count} tables created on target")
    return count > 0

def migrate_table(src_conn, dst_conn, table):
    """Copy a table: COPY TO STDOUT (file) -> COPY FROM STDIN."""
    cols = get_columns(src_conn, table)
    col_list = ", ".join('"' + c + '"' for c in cols)

    src_cur = src_conn.cursor()
    dst_cur = dst_conn.cursor()

    src_cur.execute(f"SELECT count(*) FROM {SCHEMA}.{table}")
    src_count = src_cur.fetchone()[0]
    if src_count == 0:
        log(f"  {table}: empty, skipping")
        return True

    tmp_path = os.path.join(tempfile.gettempdir(), f"omop_{table}.tsv")

    # Export
    t0 = time.time()
    log(f"  Exporting {table} ({src_count:,} rows)...")
    with open(tmp_path, "wb") as f:
        src_cur.copy_expert(
            f"COPY (SELECT {col_list} FROM {SCHEMA}.{table}) TO STDOUT WITH (FORMAT text, DELIMITER E'\\t')",
            f
        )
    fsize = os.path.getsize(tmp_path)
    t_exp = time.time() - t0
    log(f"  Exported {fsize/1024/1024:.1f} MB in {t_exp:.1f}s")

    # Import
    t1 = time.time()
    log(f"  Importing {table} to target...")
    # Truncate target first (in case of re-run)
    dst_cur.execute(f"TRUNCATE TABLE {SCHEMA}.{table}")
    with open(tmp_path, "rb") as f:
        dst_cur.copy_expert(
            f"COPY {SCHEMA}.{table} ({col_list}) FROM STDIN WITH (FORMAT text, DELIMITER E'\\t')",
            f
        )
    dst_conn.commit()
    t_imp = time.time() - t1

    # Verify
    dst_cur.execute(f"SELECT count(*) FROM {SCHEMA}.{table}")
    dst_count = dst_cur.fetchone()[0]

    elapsed = time.time() - t0
    match = "OK" if src_count == dst_count else "MISMATCH"
    log(f"  {table}: {src_count:,} -> {dst_count:,} [{match}] export={t_exp:.1f}s import={t_imp:.1f}s total={elapsed:.1f}s")

    try:
        os.remove(tmp_path)
    except:
        pass
    return src_count == dst_count

def main():
    log("=" * 60)
    log("OMOP CDM Data Migration (Python COPY)")
    log(f"  Source: {SRC['host']}:{SRC['port']}/{SRC['dbname']}.{SCHEMA}")
    log(f"  Target: {DST['host']}:{DST['port']}/{DST['dbname']}.{SCHEMA}")

    if not create_schema_and_tables():
        log("FATAL: Failed to create tables")
        sys.exit(1)

    log("\n" + "=" * 60)
    log("Step 2: Migrating data table by table")

    src_conn = psycopg2.connect(**SRC)
    dst_conn = psycopg2.connect(**DST)

    total_start = time.time()
    results = {}

    for i, table in enumerate(TABLES):
        log(f"\n--- [{i+1}/{len(TABLES)}] {table} ---")
        try:
            results[table] = migrate_table(src_conn, dst_conn, table)
        except Exception as e:
            log(f"  ERROR: {e}")
            dst_conn.rollback()
            results[table] = False

    total = time.time() - total_start
    log(f"\n{'=' * 60}")
    log(f"Done in {total:.1f}s ({total/60:.1f} min)")
    for t, ok in results.items():
        log(f"  {t:30s} {'OK' if ok else 'FAILED'}")

    src_conn.close()
    dst_conn.close()

if __name__ == "__main__":
    main()
