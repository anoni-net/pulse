"""API 與收集器接上真的 PostgreSQL 的測試。

CI 的 api job 用 PostgreSQL 服務容器執行，PG_CONN 指向一個空的資料庫：

    PG_CONN=postgresql://postgres:postgres@localhost:5432/pulse uv run python test_api.py

內容：
- vega 端點每個國家只查一次、從快取切出請求的 limit，結果要跟原本每個 limit 各查一次的 SQL 相同
- limit 超過上限回 422
- summary、readyz、freshness 回得出來
- 多個執行緒同時打端點，共用的快取不出錯
- 收集器整批寫入，同一份快照重複寫入不會多出列
- 每天收一份的國家，當天已經有快照時不再收
"""

import os
import random
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta

import psycopg
from fastapi.testclient import TestClient

PG_CONN = os.environ["PG_CONN"]

import api  # noqa: E402
import tor  # noqa: E402
from structs import Details  # noqa: E402

DAYS = 100
NOW = datetime(2026, 12, 11, 9, 0)

# 原本的五個查詢，limit 直接進 SQL。新版的結果要跟這些一致
OLD_SQL = {
    "running": """
        select date(created_at) as dt, count(DISTINCT fingerprint), running,
           round(sum(observed_bandwidth)/count(date(created_at))*count(DISTINCT fingerprint), 4)
        from relay_details where country=%(c)s
        group by dt, running order by dt desc, running limit %(l)s""",
    "version": """
        select date(created_at) as dt, count(DISTINCT fingerprint), version
        from relay_details where country=%(c)s
        group by dt, version order by dt desc, version desc limit %(l)s""",
    "asn": """
        select date(created_at) as dt, count(DISTINCT fingerprint), asn, max(as_name)
        from relay_details where country=%(c)s
        group by dt, asn order by dt desc, asn limit %(l)s""",
    "node_type": """
        WITH max_dt AS (SELECT max(date(created_at)) AS max_dt FROM relay_details
                        WHERE country = %(c)s AND running = true),
        by_fingerprint AS (
            SELECT date(created_at) AS dt, fingerprint,
                MAX(CASE WHEN guard_probability > 0 THEN 1 ELSE 0 END) AS guard,
                MAX(CASE WHEN middle_probability > 0 THEN 1 ELSE 0 END) AS middle,
                MAX(CASE WHEN exit_probability > 0 THEN 1 ELSE 0 END) AS exit
            FROM relay_details
            WHERE country = %(c)s AND running = true
              AND date(created_at) >= (SELECT max_dt FROM max_dt)
                  - (GREATEST(%(l)s::int, 1) - 1) * interval '1 day'
            GROUP BY dt, fingerprint)
        SELECT dt, SUM(guard), SUM(middle), SUM(exit) FROM by_fingerprint
        GROUP BY dt ORDER BY dt desc""",
    "flags": """
        WITH max_dt AS (SELECT max(date(created_at)) AS max_dt FROM relay_details
                        WHERE country = %(c)s AND running = true),
        by_flags AS (
            SELECT date(created_at) AS dt, ele, fingerprint
            FROM relay_details, UNNEST(flags) AS ele
            WHERE country = %(c)s AND running = true
              AND date(created_at) >= (SELECT max_dt FROM max_dt)
                  - (GREATEST(%(l)s::int, 1) - 1) * interval '1 day'
            GROUP BY dt, ele, fingerprint)
        SELECT dt, ele, COUNT(*) FROM by_flags GROUP BY dt, ele ORDER BY ele, dt desc""",
}


def old_rows(conn, endpoint: str, country: str, limit: int) -> list[tuple]:
    """原本的 SQL 查出來的結果，轉成跟 API 回應相同的形式。"""
    rows = conn.execute(OLD_SQL[endpoint], {"c": country, "l": limit}).fetchall()
    day = lambda d: f"{d.isoformat()}T00:00:00"  # noqa: E731
    if endpoint == "running":
        return [(day(r[0]), r[1], r[2], float(r[3] or 0)) for r in rows]
    if endpoint == "version":
        return [(day(r[0]), r[1], r[2] or "") for r in rows]
    if endpoint == "asn":
        return [(day(r[0]), r[1], r[2], r[3] or "") for r in rows]
    if endpoint == "node_type":
        out = []
        for r in rows:
            out += [
                (day(r[0]), r[1], "guard"),
                (day(r[0]), r[2], "middle"),
                (day(r[0]), r[3], "exit"),
            ]
        return out
    return [(day(r[0]), r[2], r[1]) for r in rows]


def new_rows(endpoint: str, body: list[dict]) -> list[tuple]:
    if endpoint == "running":
        return [
            (b["created_at"], b["count"], b["running"], float(b["observed_bandwidth"]))
            for b in body
        ]
    if endpoint == "version":
        return [(b["created_at"], b["count"], b["version"]) for b in body]
    if endpoint == "asn":
        return [(b["created_at"], b["count"], b["asn"], b["as_name"]) for b in body]
    if endpoint == "node_type":
        return [(b["created_at"], b["count"], b["node"]) for b in body]
    return [(b["created_at"], b["count"], b["flag"]) for b in body]


def relay(i: int, country: str, published: datetime, rng: random.Random) -> dict:
    return {
        "nickname": f"r{country}{i}",
        "fingerprint": f"{country.upper()}{i:038d}",
        "running": rng.random() > 0.1,
        "measured": True,
        "as": f"AS{100 + i % 7}",
        "as_name": f"Net {i % 7}",
        "consensus_weight": rng.randint(1, 90000),
        "platform": "Tor 0.4.9.18 on Linux",
        "version": rng.choice(["0.4.8.21", "0.4.9.17", "0.4.9.18"]),
        "contact": "",
        "country": country,
        "country_name": country.upper(),
        "flags": rng.sample(["Fast", "Guard", "Running", "Stable", "Valid", "Exit"], 3),
        "first_seen": "2025-01-01 00:00:00",
        "last_seen": published.isoformat(sep=" "),
        "last_changed_address_or_port": "2025-01-01 00:00:00",
        "observed_bandwidth": rng.randint(0, 10_000_000) if rng.random() > 0.05 else None,
        "advertised_bandwidth": rng.randint(0, 10_000_000),
        "bandwidth_rate": 10_000_000,
        "bandwidth_burst": 10_000_000,
        "consensus_weight_fraction": rng.random() / 1000,
        "guard_probability": rng.choice([0, 0.000123]),
        "middle_probability": rng.choice([0, 0.000456]),
        "exit_probability": rng.choice([0, 0, 0.000789]),
    }


def snapshot(country: str, published: datetime, n: int, rng: random.Random) -> Details:
    return Details.model_validate(
        {
            "version": "8.0",
            "build_revision": "test",
            "relays_published": published.isoformat(sep=" "),
            "bridges_published": published.isoformat(sep=" "),
            "relays": [relay(i, country, published, rng) for i in range(n)],
        }
    )


class FakeOnionoo:
    """代替 TorOnionoo，回傳事先排好的快照。"""

    queue: list[Details] = []

    def get_details(self, country: str = "tw") -> Details:
        return self.queue.pop(0)


def setup_db() -> None:
    with psycopg.connect(PG_CONN, autocommit=True) as conn:
        for name in ("relay_details.sql", "asn_count.sql"):
            with open(f"dbtxt/{name}", encoding="utf-8") as f:
                conn.execute(f.read())
        conn.execute("TRUNCATE relay_details")


def load_fixture() -> None:
    """tw 每天兩份快照、us 每天一份，經由收集器寫進資料庫。"""
    rng = random.Random(1)
    tor.TorOnionoo = FakeOnionoo
    for d in range(DAYS):
        day = NOW - timedelta(days=DAYS - 1 - d)
        for hour in (3, 21):
            FakeOnionoo.queue.append(snapshot("tw", day.replace(hour=hour), 20, rng))
            assert tor.fetch_and_save("tw")
        FakeOnionoo.queue.append(snapshot("us", day.replace(hour=0), 60, rng))
        assert tor.fetch_and_save("us")


def test_collector_idempotent() -> None:
    with psycopg.connect(PG_CONN) as conn:
        before = conn.execute("select count(*) from relay_details").fetchone()[0]
    rng = random.Random(1)
    FakeOnionoo.queue.append(
        snapshot("tw", (NOW - timedelta(days=DAYS - 1)).replace(hour=3), 20, rng)
    )
    assert tor.fetch_and_save("tw")
    with psycopg.connect(PG_CONN) as conn:
        after = conn.execute("select count(*) from relay_details").fetchone()[0]
    assert before == after == DAYS * (2 * 20 + 60), (before, after)
    print("collector: 整批寫入", after, "列，重複寫入不增加")


def test_daily_due() -> None:
    today = NOW.replace(hour=0)  # 測試資料裡 us 在 NOW 當天 00:00 有一份快照
    cases = [
        ("tw", today.replace(hour=1), True),  # 每小時收的國家一律要收
        ("us", today.replace(hour=5), False),  # 當天已經有快照
        ("us", today + timedelta(days=1, hours=2), False),  # 還沒到 UTC 3 點
        ("us", today + timedelta(days=1, hours=3), True),
        ("de", today.replace(hour=5), True),  # 測試資料沒有 de
    ]
    for country, now, want in cases:
        assert tor.is_due(country, now) is want, (country, now, want)
    print("collect: 每天一份的國家，當天收過就不再收")


def test_vega_matches_old_sql(client: TestClient) -> None:
    with psycopg.connect(PG_CONN) as conn:
        for endpoint in OLD_SQL:
            for country in ("tw", "us"):
                for limit in (1, 2, 7, 45, 89, 90):
                    resp = client.get(
                        f"/vega/tor/relays/{endpoint}", params={"country": country, "limit": limit}
                    )
                    assert resp.status_code == 200, resp.text
                    got = new_rows(endpoint, resp.json())
                    want = old_rows(conn, endpoint, country, limit)
                    assert got == want, (endpoint, country, limit, got[:3], want[:3])
                    assert got, (endpoint, country, limit)
    print("vega: 五個端點、兩個國家、六種 limit 都跟原本的 SQL 相同")


def test_limit_bounds(client: TestClient) -> None:
    for limit in (0, 91, 100000):
        resp = client.get("/vega/tor/relays/running", params={"country": "tw", "limit": limit})
        assert resp.status_code == 422, (limit, resp.status_code)
    resp = client.get("/vega/tor/relays/running", params={"country": "tw"})
    assert len(resp.json()) == 45
    assert resp.headers["cache-control"] == "public, max-age=300"
    print("vega: limit 超出 1 到 90 回 422，預設 45")


def test_other_endpoints(client: TestClient) -> None:
    resp = client.get("/summary", params={"country": "tw", "days": 30})
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["daily"] and body["latest"]["snapshot"], body
    assert client.get("/readyz").json() == {"status": "ok", "db": "ok"}
    resp = client.get("/freshness")
    assert resp.status_code == 200 and "countries" in resp.json()
    interval = {c["country"]: c["interval"] for c in resp.json()["countries"]}
    assert interval["us"] == "daily" and interval["tw"] == "hourly", interval
    print("summary、readyz、freshness 正常")


def test_concurrent(client: TestClient) -> None:
    api_cache = [api.vega._cache, api.summary._cache]
    for c in api_cache:
        c.clear()
    paths = [
        f"/vega/tor/relays/{e}?country={c}&limit={limit}"
        for e in OLD_SQL
        for c in ("tw", "us")
        for limit in (3, 30)
    ] + [f"/summary?country={c}&days={d}" for c in ("tw", "us") for d in (7, 60)]
    with ThreadPoolExecutor(max_workers=16) as pool:
        codes = list(pool.map(lambda p: client.get(p).status_code, paths * 4))
    assert set(codes) == {200}, codes
    print("同時", len(codes), "個請求都回 200")


def main() -> int:
    setup_db()
    load_fixture()
    test_collector_idempotent()
    test_daily_due()
    with TestClient(api.app) as client:
        test_vega_matches_old_sql(client)
        test_limit_bounds(client)
        test_other_endpoints(client)
        test_concurrent(client)
    print("test_api 全部通過")
    return 0


if __name__ == "__main__":
    sys.exit(main())
