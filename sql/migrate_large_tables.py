#!/usr/bin/env python
"""
OMOP CDM 大表分批迁移脚本
对 concept_relationship (39M) 和 concept_ancestor (145M) 使用分批 COPY
"""
import psycopg2
import io
import time
import sys
import os

SRC = dict(host="localhost", port=5432, dbname="omop_cdm_54", user="postgres", password="postgres")
DST = dict(host="192.168.0.214", port=5432, dbname="omop_cdm_54", user="postgres", password="postgres")
SCHEMA = "omop_cdm_54"

# 只迁移剩余的大表
TABLES = [
    "concept_relationship",
    "concept_ancestor",
]

BATCH_SIZE = 200000  # 每批 20万行，约 10-15MB，远程服务器可承受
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

def migrate_table_batched(src_conn, dst_conn, table, batch_size=BATCH_SIZE):
    """Migrate a large table in batches using server-side cursor."""
    cols = get_columns(src_conn, table)
    col_list = ", ".join('"' + c + '"' for c in cols)
    col_count = len(cols)

    src_cur = src_conn.cursor()
    src_cur.execute(f"SELECT count(*) FROM {SCHEMA}.{table}")
    total = src_cur.fetchone()[0]
    log(f"  Total: {total:,} rows, batch_size={batch_size:,}")

    # Truncate target
    dst_cur = dst_conn.cursor()
    dst_cur.execute(f"TRUNCATE TABLE {SCHEMA}.{table}")
    dst_conn.commit()

    # Use server-side cursor to read in batches
    cursor_name = f"batch_{table[:20]}"
    src_cur2 = src_conn.cursor(cursor_name)
    src_cur2.itersize = batch_size
    src_cur2.execute(f"SELECT {col_list} FROM {SCHEMA}.{table}")

    batch_num = 0
    total_done = 0
    t_start = time.time()

    while True:
        rows = src_cur2.fetchmany(batch_size)
        if not rows:
            break

        batch_num += 1
        batch_count = len(rows)
        total_done += batch_count

        # Write rows to StringIO as TSV
        buf = io.StringIO()
        for row in rows:
            line = "\t".join(
                "" if v is None else str(v).replace("\t", " ").replace("\n", " ").replace("\r", "")
                for v in row
            )
            buf.write(line + "\n")
        buf.seek(0)

        # Copy to remote using copy_expert with schema-qualified name
        t_batch = time.time()
        dst_cur = dst_conn.cursor()
        copy_sql = f"COPY {SCHEMA}.{table} ({col_list}) FROM STDIN WITH (FORMAT text, DELIMITER E'\\t')"
        try:
            dst_cur.copy_expert(copy_sql, buf)
            dst_conn.commit()
        except Exception as e:
            log(f"  Batch {batch_num}: ERROR - {e}")
            dst_conn.rollback()

        batch_elapsed = time.time() - t_batch
        total_elapsed = time.time() - t_start
        rate = total_done / total_elapsed if total_elapsed > 0 else 0
        eta = (total - total_done) / rate if rate > 0 else 0

        if batch_num % 10 == 0 or total_done >= total:
            log(f"  Batch {batch_num}: +{batch_count:,} | Total: {total_done:,}/{total:,} ({total_done*100/total:.1f}%) | rate={rate:.0f}/s | ETA={eta/60:.0f}min")

    src_cur2.close()

    # Verify
    dst_cur = dst_conn.cursor()
    dst_cur.execute(f"SELECT count(*) FROM {SCHEMA}.{table}")
    dst_count = dst_cur.fetchone()[0]

    elapsed = time.time() - t_start
    match = "OK" if dst_count == total else "MISMATCH"
    log(f"  {table}: {total:,} -> {dst_count:,} [{match}] in {elapsed:.0f}s ({elapsed/60:.1f}min)")
    return dst_count == total

def main():
    log("=" * 60)
    log("Batched migration for large tables")

    src_conn = psycopg2.connect(**SRC)
    dst_conn = psycopg2.connect(**DST)

    results = {}
    for i, table in enumerate(TABLES):
        log(f"\n--- [{i+1}/{len(TABLES)}] {table} ---")
        try:
            results[table] = migrate_table_batched(src_conn, dst_conn, table)
        except Exception as e:
            log(f"  FATAL: {e}")
            import traceback
            traceback.print_exc()
            dst_conn.rollback()
            results[table] = False

    log(f"\n{'=' * 60}")
    log("Summary:")
    for t, ok in results.items():
        log(f"  {t:30s} {'OK' if ok else 'FAILED'}")

    src_conn.close()
    dst_conn.close()

if __name__ == "__main__":
    main()
