from __future__ import annotations
import os
from typing import Optional
from sqlalchemy import create_engine
from sqlalchemy.engine import URL
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import QueuePool


def get_database_url() -> str:
    user = os.getenv("MARIADB_USER", "antiplag_user").strip() or "antiplag_user"
    password = os.getenv("MARIADB_PASSWORD", "antiplag_pass")
    host = os.getenv("MARIADB_HOST", "127.0.0.1").strip() or "127.0.0.1"
    port = int((os.getenv("MARIADB_PORT", "3306").strip() or "3306"))
    db_name = os.getenv("MARIADB_DATABASE", "antiplag_test").strip() or "antiplag_test"

    return URL.create(
        drivername="mysql+pymysql",
        username=user,
        password=password,
        host=host,
        port=port,
        database=db_name,
        query={"charset": "utf8mb4"},
    ).render_as_string(hide_password=False)


def create_session_factory(database_url: Optional[str] = None, echo: Optional[bool] = None) -> sessionmaker:
    if echo is None:
        echo = os.getenv("SQL_ECHO", "true").lower() == "true"

    engine = create_engine(
        database_url or get_database_url(),
        poolclass=QueuePool,
        pool_size=10,
        max_overflow=20,
        pool_pre_ping=True,
        future=True,
        echo=echo,
    )
    return sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)