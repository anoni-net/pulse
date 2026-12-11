"""PostgreSQL helpers."""

from __future__ import annotations

import logging
import os
from typing import Self

import psycopg

logger = logging.getLogger(__name__)


def getenv(name: str, default: str | None = None) -> str | None:
    """讀環境變數，去掉前後空白，空字串當成沒有設定。"""
    value = os.getenv(name, default)
    if value is None:
        return None
    value = value.strip()
    return value or None


PG_CONN = getenv("PG_CONN")


class PGConn:
    """PG DB Conn"""

    def __init__(self) -> None:
        if not PG_CONN:
            raise RuntimeError(
                "PG connection string is not configured. "
                'Set environment variable "PG_CONN" (see .env.sample).'
            )

        self.conn = psycopg.connect(PG_CONN)
        self.cur = self.conn.cursor()

    def __enter__(self) -> Self:
        return self

    def __exit__(self, exc_type, exc_value, exc_traceback) -> None:
        try:
            if exc_type is None:
                self.conn.commit()
            else:
                self.conn.rollback()
                logger.error(
                    "DB transaction rolled back due to error",
                    exc_info=(exc_type, exc_value, exc_traceback),
                )
        finally:
            try:
                self.cur.close()
            finally:
                self.conn.close()
