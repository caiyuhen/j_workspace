import importlib.util
import sqlite3
from pathlib import Path


def load_module(module_path: str, module_name: str):
    spec = importlib.util.spec_from_file_location(module_name, module_path)
    module = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    spec.loader.exec_module(module)
    return module


def test_get_user_by_username_maps_columns_with_phone_field(tmp_path: Path):
    module = load_module("services/license-service/src/main.py", "license_service_user_mapping")
    db_path = tmp_path / "users.db"

    conn = sqlite3.connect(db_path)
    cursor = conn.cursor()
    cursor.execute(
        """
        CREATE TABLE users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username VARCHAR(50) UNIQUE NOT NULL,
            phone VARCHAR(20) UNIQUE,
            password_hash VARCHAR(256) NOT NULL,
            salt VARCHAR(64) NOT NULL,
            real_name VARCHAR(50),
            role VARCHAR(20) DEFAULT 'doctor',
            status VARCHAR(20) DEFAULT 'active',
            must_change_password INTEGER DEFAULT 0,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            last_login TIMESTAMP
        )
        """
    )
    cursor.execute(
        """
        INSERT INTO users (username, phone, password_hash, salt, real_name, role, status, must_change_password)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        ("admin", "13800138000", "hash-value", "salt-value", "系统管理员", "admin", "active", 1),
    )
    conn.commit()
    conn.close()

    module.DB_PATH = str(db_path)
    user = module.UserManager.get_user_by_username("admin")

    assert user is not None
    assert user["phone"] == "13800138000"
    assert user["password_hash"] == "hash-value"
    assert user["salt"] == "salt-value"
    assert user["status"] == "active"
    assert user["must_change_password"] == 1
