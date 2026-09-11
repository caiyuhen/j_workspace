"""
数据库连接模块
- 创建 SQLAlchemy 引擎与会话工厂
- 提供 get_db() 依赖注入函数
- 开发环境使用 SQLite
"""
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from backend.config import settings

# ============================================================
# 引擎与会话工厂
# ============================================================
# SQLite 默认只允许同一线程访问，FastAPI 多线程场景需关闭该限制
connect_args = {}
if settings.DATABASE_URL.startswith("sqlite"):
    connect_args["check_same_thread"] = False

# 创建数据库引擎
engine = create_engine(
    settings.DATABASE_URL,
    connect_args=connect_args,
    echo=False,  # 设为 True 可打印 SQL 日志，便于调试
    pool_pre_ping=True,
)

# 会话工厂：所有数据库操作均通过会话进行
SessionLocal = sessionmaker(
    bind=engine,
    autoflush=False,
    autocommit=False,
    expire_on_commit=False,
)


# ============================================================
# 依赖注入
# ============================================================
def get_db():
    """
    FastAPI 依赖注入：获取数据库会话
    用法：
        @app.get("/items")
        def list_items(db: Session = Depends(get_db)):
            ...
    """
    db = SessionLocal()
    try:
        yield db
    finally:
        # 无论是否发生异常都关闭会话，防止连接泄漏
        db.close()
