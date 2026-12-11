"""
Vega-Lite Router for Tor Relay Statistics

This module provides FastAPI endpoints that return Tor relay observational data
formatted for visualization with Vega-Lite. It queries the PostgreSQL database
for relay statistics filtered by country and returns time-series data across
multiple dimensions: running status, version, ASN, node type, and flags.
"""

from datetime import datetime, timedelta
from enum import Enum
from threading import Lock

from cachetools import TTLCache, cached
from fastapi import APIRouter, Depends, Query, Response, status
from pydantic import BaseModel, Field

from countries import COUNTRIES
from pgdb import PGConn

CACHE_TTL_SECONDS = 300

# limit 的上限。每個端點對每個國家只查一次 MAX_LIMIT 筆（或天），請求的 limit 從快取的結果裡切，
# 換不同的 limit 不會繞過快取再查一次資料庫。端點是一般的 def，在執行緒池裡執行，快取要加鎖
MAX_LIMIT = 90

_cache: TTLCache = TTLCache(maxsize=128, ttl=CACHE_TTL_SECONDS)
_lock = Lock()

Limit = Query(45, ge=1, le=MAX_LIMIT)


def cache_headers(response: Response) -> None:
    """
    Advertise the same TTL the in-process cache uses.

    Without a Cache-Control header the CDN falls back to the zone default,
    which is measured in hours. The collector writes hourly, so an edge copy
    that old shows stale charts long after the data is back.
    """
    response.headers["Cache-Control"] = f"public, max-age={CACHE_TTL_SECONDS}"


router = APIRouter(
    prefix="/vega",
    tags=[
        "vega",
    ],
    dependencies=[Depends(cache_headers)],
    responses={status.HTTP_404_NOT_FOUND: {"description": "Not found"}},
)


# 跟收集的國家同一份清單（countries.py），新增國家只改那裡
Country = Enum("Country", {code.upper(): code for code in COUNTRIES}, type=str)
Country.__doc__ = "Country code for Tor relay queries, one of the collected countries."


class NodeType(Enum):
    """
    Node type enum for Tor relays.

    Relay roles in Tor network:
    - GUARD: Entry point nodes
    - MIDDLE: Intermediate relay nodes
    - EXIT: Exit nodes that connect to destination servers
    """

    GUARD = "guard"
    MIDDLE = "middle"
    EXIT = "exit"


class RelaysRunning(BaseModel):
    """
    Tor relays running status data.

    Attributes:
        created_at: Date of observation
        count: Number of distinct relays
        running: Whether relays are currently active
        observed_bandwidth: Average bandwidth in bytes per second
    """

    created_at: datetime
    count: int
    running: bool = Field(default=False)
    observed_bandwidth: float = Field(default=0)


class RelaysVersion(BaseModel):
    """
    Tor relays version data.

    Attributes:
        created_at: Date of observation
        count: Number of distinct relays
        version: Tor software version
    """

    created_at: datetime
    count: int
    version: str = Field(default="")


class RelaysASN(BaseModel):
    """
    Tor relays ASN data.

    Attributes:
        created_at: Date of observation
        count: Number of distinct relays
        asn: Autonomous System Number
        as_name: Autonomous System name
    """

    created_at: datetime
    count: int
    asn: str
    as_name: str = Field(default="")


class RelaysNodeType(BaseModel):
    """
    Tor relays node type data.

    Attributes:
        created_at: Date of observation
        count: Number of relays with this node type
        node: Type of relay node (guard, middle, or exit)
    """

    created_at: datetime
    count: int
    node: NodeType


class RelaysFlags(BaseModel):
    """
    Tor relays flags data.

    Attributes:
        created_at: Date of observation
        count: Number of relays with this flag
        flag: Relay flag designation (e.g., "Fast", "Stable", "Valid")
    """

    created_at: datetime
    count: int
    flag: str


def _by_days(rows: list, limit: int) -> list:
    """留下最新一天往回 limit 天的資料，跟原本 SQL 裡的 max_dt - (limit - 1) 天相同。"""
    if not rows:
        return rows
    since = max(r.created_at for r in rows) - timedelta(days=limit - 1)
    return [r for r in rows if r.created_at >= since]


@cached(_cache, key=lambda country: ("running", country), lock=_lock)
def _running(country: str) -> list[RelaysRunning]:
    with PGConn() as pg_conn:
        rows = pg_conn.cur.execute(
            """
            select date(created_at) as dt,
               count(DISTINCT fingerprint),
               running,
               round(sum(observed_bandwidth)/count(date(created_at))*count(DISTINCT fingerprint), 4)
            from relay_details
            where country=%s
            group by dt, running
            order by dt desc, running
            limit %s
            ;""",
            (country, MAX_LIMIT),
        ).fetchall()
    return [
        RelaysRunning(created_at=r[0], count=r[1], running=r[2], observed_bandwidth=r[3] or 0)
        for r in rows
    ]


@router.get("/tor/relays/running")
def tor_relays_running(country: Country, limit: int = Limit) -> list[RelaysRunning]:
    """
    Get Tor relays running status by country.

    Returns daily counts of running vs offline relays for a specific country,
    along with average observed bandwidth.

    Args:
        country: Country code, one of the collected countries
        limit: Maximum number of records to return (1 to 90, default: 45)

    Returns:
        List of RelaysRunning objects with daily statistics
    """
    return _running(country.value)[:limit]


@cached(_cache, key=lambda country: ("version", country), lock=_lock)
def _version(country: str) -> list[RelaysVersion]:
    with PGConn() as pg_conn:
        rows = pg_conn.cur.execute(
            """
            select date(created_at) as dt,
                   count(DISTINCT fingerprint),
                   version
            from relay_details
            where country=%s
            group by dt, version
            order by dt desc, version desc
            limit %s
            ;""",
            (country, MAX_LIMIT),
        ).fetchall()
    return [RelaysVersion(created_at=r[0], count=r[1], version=r[2] or "") for r in rows]


@router.get("/tor/relays/version")
def tor_relays_version(country: Country, limit: int = Limit) -> list[RelaysVersion]:
    """
    Get Tor relays by software version by country.

    Returns daily counts of relays grouped by Tor software version.

    Args:
        country: Country code, one of the collected countries
        limit: Maximum number of records to return (1 to 90, default: 45)

    Returns:
        List of RelaysVersion objects with version distribution
    """
    return _version(country.value)[:limit]


@cached(_cache, key=lambda country: ("asn", country), lock=_lock)
def _asn(country: str) -> list[RelaysASN]:
    with PGConn() as pg_conn:
        rows = pg_conn.cur.execute(
            """
            select date(created_at) as dt,
                   count(DISTINCT fingerprint),
                   asn,
                   max(as_name) as as_name
            from relay_details
            where country=%s
            group by dt, asn
            order by dt desc, asn
            limit %s
            ;""",
            (country, MAX_LIMIT),
        ).fetchall()
    return [RelaysASN(created_at=r[0], count=r[1], asn=r[2], as_name=r[3] or "") for r in rows]


@router.get("/tor/relays/asn")
def tor_relays_asn(country: Country, limit: int = Limit) -> list[RelaysASN]:
    """
    Get Tor relays by Autonomous System Number (ASN) by country.

    Returns daily counts of relays grouped by their hosting ASN.

    Args:
        country: Country code, one of the collected countries
        limit: Maximum number of records to return (1 to 90, default: 45)

    Returns:
        List of RelaysASN objects with ASN distribution
    """
    return _asn(country.value)[:limit]


@cached(_cache, key=lambda country: ("node_type", country), lock=_lock)
def _node_type(country: str) -> list[RelaysNodeType]:
    datas = []
    with PGConn() as pg_conn:
        for row in pg_conn.cur.execute(
            """
            WITH max_dt AS (
                SELECT max(date(created_at)) AS max_dt
                FROM relay_details
                WHERE country = %s AND running = true
            ),
            by_fingerprint AS (
                SELECT
                    date(created_at) AS dt,
                    fingerprint,
                    MAX(CASE WHEN guard_probability > 0 THEN 1 ELSE 0 END) AS guard,
                    MAX(CASE WHEN middle_probability > 0 THEN 1 ELSE 0 END) AS middle,
                    MAX(CASE WHEN exit_probability > 0 THEN 1 ELSE 0 END) AS exit
                FROM
                    relay_details
                WHERE
                    country = %s
                    AND running = true
                    AND date(created_at)
                        >= (SELECT max_dt FROM max_dt)
                        - (%s::int - 1) * interval '1 day'
                GROUP BY
                    dt, fingerprint
            )
            SELECT
                dt,
                SUM(guard) AS guard,
                SUM(middle) AS middle,
                SUM(exit) AS exit
            FROM
                by_fingerprint
            GROUP BY
                dt
            ORDER BY
                dt desc
            ;""",
            (country, country, MAX_LIMIT),
        ):
            datas.append(RelaysNodeType(created_at=row[0], count=row[1], node=NodeType.GUARD))
            datas.append(RelaysNodeType(created_at=row[0], count=row[2], node=NodeType.MIDDLE))
            datas.append(RelaysNodeType(created_at=row[0], count=row[3], node=NodeType.EXIT))
    return datas


@router.get("/tor/relays/node_type")
def tor_relays_node_type(country: Country, limit: int = Limit) -> list[RelaysNodeType]:
    """
    Get Tor relays by node type (guard, middle, exit) by country.

    Returns daily counts of relays categorized by their Tor network role.
    Only includes running relays with non-zero probability for their role.

    Args:
        country: Country code, one of the collected countries
        limit: Number of recent days to return (1 to 90, default: 45)

    Returns:
        List of RelaysNodeType objects with role distribution
    """
    return _by_days(_node_type(country.value), limit)


@cached(_cache, key=lambda country: ("flags", country), lock=_lock)
def _flags(country: str) -> list[RelaysFlags]:
    with PGConn() as pg_conn:
        rows = pg_conn.cur.execute(
            """
            WITH max_dt AS (
                SELECT max(date(created_at)) AS max_dt
                FROM relay_details
                WHERE country = %s AND running = true
            ),
            by_flags AS (
                SELECT
                    date(created_at) AS dt, ele, fingerprint
                FROM
                    relay_details, UNNEST(flags) AS ele
                WHERE
                    country = %s
                    AND running = true
                    AND date(created_at)
                        >= (SELECT max_dt FROM max_dt)
                        - (%s::int - 1) * interval '1 day'
                GROUP BY
                    dt, ele, fingerprint
            )
            SELECT
                dt, ele, COUNT(*)
            FROM
                by_flags
            GROUP BY
                dt, ele
            ORDER BY
                ele, dt desc
            ;""",
            (country, country, MAX_LIMIT),
        ).fetchall()
    return [RelaysFlags(created_at=r[0], count=r[2], flag=r[1]) for r in rows]


@router.get("/tor/relays/flags")
def tor_relays_flags(country: Country, limit: int = Limit) -> list[RelaysFlags]:
    """
    Get Tor relays by flags by country.

    Returns daily counts of relays grouped by their assigned flags
    (e.g., Fast, Stable, Valid, Guard, Exit). Only includes running relays.

    Args:
        country: Country code, one of the collected countries
        limit: Number of recent days to return (1 to 90, default: 45)

    Returns:
        List of RelaysFlags objects with flag distribution
    """
    return _by_days(_flags(country.value), limit)
