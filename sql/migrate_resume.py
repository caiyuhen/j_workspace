#!/usr/bin/env python
"""
OMOP CDM concept_ancestor 断点续传脚本
- 不 TRUNCATE 目标表
- 检查目标已有行数，从源表对应位置继续导入
"""
import psycopg2
import io
import time
import sys
import os

SRC = dict(host="localhost", port=5432, dbname="omop_cdm_54", user="postgres", password="postgres")
DST = dict(host="192.168.0.214", port=5432, dbname="omop_cdm_54", user="postgres", password="postgres")
SCHEMA = "omop_cdm_54"

TABLE = "concept_ancestor"
BATCH_SIZE = 200000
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

def main():
    log("=" * 60)
    log(f"Resuming migration for {TABLE}")

    src_conn = psycopg2.connect(**SRC)
    dst_conn = psycopg2.connect(**DST)

    cols = get_columns(src_conn, TABLE)
    col_list = ", ".join('"' + c + '"' for c in cols)

    # Get source total
    src_cur = src_conn.cursor()
    src_cur.execute(f"SELECT count(*) FROM {SCHEMA}.{TABLE}")
    total = src_cur.fetchone()[0]
    log(f"  Source total: {total:,} rows")

    # Get destination existing count (resume point)
    dst_cur = dst_conn.cursor()
    dst_cur.execute(f"SELECT count(*) FROM {SCHEMA}.{TABLE}")
    existing = dst_cur.fetchone()[0]
    log(f"  Destination existing: {existing:,} rows ({existing*100/total:.1f}%)")

    if existing >= total:
        log(f"  Already complete! Skipping.")
        return

    # Use server-side cursor with OFFSET to skip already imported rows
    offset = existing
    log(f"  Resuming from offset {offset:,}")

    cursor_name = "resume_cursor"
    src_cur2 = src_conn.cursor(cursor_name)
    src_cur2.itersize = BATCH_SIZE
    # Use OFFSET to skip already imported rows
    src_cur2.execute(f"SELECT {col_list} FROM {SCHEMA}.{TABLE} OFFSET {offset}")

    batch_num = 0
    total_done = existing
    t_start = time.time()

    while True:
        try:
            rows = src_cur2.fetchmany(BATCH_SIZE)
        except Exception as e:
            log(f"  Fetch error at batch {batch_num}: {e}")
            # Try to reconnect
            try:
                src_conn.close()
            except:
                pass
            src_conn = psycopg2.connect(**SRC)
            src_cur2 = src_conn.cursor(cursor_name)
            src_cur2.itersize = BATCH_SIZE
            src_cur2.execute(f"SELECT {col_list} FROM {SCHEMA}.{TABLE} OFFSET {total_done}")
            rows = src_cur2.fetchmany(BATCH_SIZE)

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

        # Copy to remote
        t_batch = time.time()
        try:
            dst_cur = dst_conn.cursor()
            copy_sql = f"COPY {SCHEMA}.{TABLE} ({col_list}) FROM STDIN WITH (FORMAT text, DELIMITER E'\\t')"
            dst_cur.copy_expert(copy_sql, buf)
            dst_conn.commit()
        except Exception as e:
            log(f"  Batch {batch_num}: COPY ERROR - {e}")
            dst_conn.rollback()
            # Reconnect destination
            try:
                dst_conn.close()
            except:
                pass
            dst_conn = psycopg2.connect(**DST)
            # Retry
            buf.seek(0)
            dst_cur = dst_conn.cursor()
            dst_cur.copy_expert(copy_sql, buf)
            dst_conn.commit()

        batch_elapsed = time.time() - t_batch
        total_elapsed = time.time() - t_start
        rate = (total_done - existing) / total_elapsed if total_elapsed > 0 else 0
        eta = (total - total_done) / rate if rate > 0 else 0

        if batch_num % 10 == 0 or total_done >= total:
            log(f"  Batch {batch_num}: +{batch_count:,} | Total: {total_done:,}/{total:,} ({total_done*100/total:.1f}%) | rate={rate:.0f}/s | ETA={eta/60:.0f}min")

    src_cur2.close()

    # Verify
    dst_cur = dst_conn.cursor()
    dst_cur.execute(f"SELECT count(*) FROM {SCHEMA}.{TABLE}")
    dst_count = dst_cur.fetchone()[0]

    elapsed = time.time() - t_start
    match = "OK" if dst_count == total else "MISMATCH"
    log(f"  {TABLE}: {total:,} -> {dst_count:,} [{match}] in {elapsed:.0f}s ({elapsed/60:.1f}min)")

    # Verify all tables
    log("\n  Final verification - all tables:")
    tables = ['concept_class', 'concept_cpt4', 'drug_strength', 'concept', 'concept_synonym', 'concept_relationship', 'concept_ancestor']
    for t in tables:
        src_cur.execute(f"SELECT count(*) FROM {SCHEMA}.{t}")
        s = src_cur.fetchone()[0]
        dst_cur.execute(f"SELECT count(*) FROM {SCHEMA}.{t}")
        d = dst_cur.fetchone()[0]
        status = "OK" if s == d else "MISMATCH"
        log(f"    {t:30s} src={s:>12,}  dst={d:>12,}  [{status}]")

    src_conn.close()
    dst_conn.close()
    log("Done!")

if __name__ == "__main__":
    main()
