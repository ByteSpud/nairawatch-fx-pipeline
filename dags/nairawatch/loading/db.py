"""Database helpers: engine, schema bootstrap and a generic idempotent upsert."""
from __future__ import annotations

import logging
import math
from datetime import date, datetime
from typing import Iterable

from sqlalchemy import MetaData, Table, create_engine, func
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.engine import Engine

from nairawatch import config

logger = logging.getLogger(__name__)


def get_engine() -> Engine:
    return create_engine(config.db_url(), pool_pre_ping=True, future=True)


def ensure_schema(engine: Engine) -> None:
    """Run schema.sql (all IF NOT EXISTS) so the load never fails on a fresh DB."""
    sql = config.schema_file().read_text()
    # A raw DBAPI cursor runs a multi-statement script as-is (no bind-parameter
    # handling), and behaves the same on SQLAlchemy 1.4 (Airflow) and 2.x.
    raw = engine.raw_connection()
    try:
        cursor = raw.cursor()
        cursor.execute(sql)
        cursor.close()
        raw.commit()
    finally:
        raw.close()
    logger.info("Schema ensured from %s", config.schema_file())


def python_value(value):
    """Turn numpy/pandas scalars and NaN into plain Python values psycopg2 understands."""
    if value is None:
        return None
    if hasattr(value, "to_pydatetime"):           # pandas Timestamp
        return value.date() if value.hour == value.minute == value.second == 0 else value.to_pydatetime()
    if hasattr(value, "item"):                    # numpy scalar
        value = value.item()
    if isinstance(value, float) and math.isnan(value):
        return None
    if isinstance(value, (date, datetime)):
        return value
    return value


def upsert(
    engine: Engine,
    schema: str,
    table_name: str,
    rows: Iterable[dict],
    conflict_cols: list[str],
    update_cols: list[str],
    touch_col: str | None = None,
    chunk_size: int = 500,
) -> int:
    """INSERT ... ON CONFLICT (key) DO UPDATE - the heart of safe re-runs.

    Running the same rows twice updates them in place and never adds duplicates.
    """
    rows = [{k: python_value(v) for k, v in row.items()} for row in rows]
    if not rows:
        return 0
    table = Table(table_name, MetaData(), schema=schema, autoload_with=engine)
    with engine.begin() as conn:                   # one transaction: all rows or none
        for start in range(0, len(rows), chunk_size):
            stmt = insert(table)
            set_ = {col: stmt.excluded[col] for col in update_cols}
            if touch_col:
                set_[touch_col] = func.now()
            stmt = stmt.on_conflict_do_update(index_elements=conflict_cols, set_=set_)
            conn.execute(stmt, rows[start:start + chunk_size])
    return len(rows)
