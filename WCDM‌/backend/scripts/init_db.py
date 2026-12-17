"""初始化数据库：创建业务库与测试库（幂等）。

用法：python scripts/init_db.py
"""
from __future__ import annotations

import os

import psycopg

PG_DSN = os.environ.get(
    "PG_MAINTENANCE_DSN",
    "host=127.0.0.1 port=5432 user=postgres password=postgres dbname=postgres",
)
TARGET_DBS = ["wcdm", "wcdm_test"]


def main() -> None:
    with psycopg.connect(PG_DSN, autocommit=True) as conn:
        for db in TARGET_DBS:
            exists = conn.execute(
                "SELECT 1 FROM pg_database WHERE datname = %s", (db,)
            ).fetchone()
            if exists:
                print(f"[skip] database {db} already exists")
                continue
            conn.execute(f'CREATE DATABASE "{db}"')
            print(f"[ok] created database {db}")


if __name__ == "__main__":
    main()
