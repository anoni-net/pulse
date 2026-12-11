"""Fetch tor metrics

https://metrics.torproject.org/onionoo.html

"""

import logging
import sys
from datetime import datetime, timezone

import click

from countries import COUNTRIES, DAILY_AFTER_HOUR_UTC, DAILY_COUNTRIES
from pgdb import PGConn
from tor_onionoo import TorOnionoo

# 用 INFO。DEBUG 會帶出 urllib3 的連線紀錄，以前又逐筆記錄中繼，一輪收集有上萬行，
# compose 保留的 30 MB 日誌只夠三、四個小時，半夜的錯誤到早上就被覆蓋了
logging.basicConfig(
    level=logging.INFO,
    format="[%(asctime)s] {%(filename)s:%(lineno)d} %(levelname)s - %(message)s",
    handlers=[
        logging.StreamHandler(stream=sys.stdout),
    ],
)

logger = logging.getLogger("tor-details")


@click.group()
def cli():
    """cli for groups"""


def fetch_and_save(country: str, save: bool = True) -> bool:
    """收集一個國家的一份快照，成功回傳 True。"""
    try:
        resp_details = TorOnionoo().get_details(country=country)
    except Exception as e:
        logger.error("Failed to fetch Onionoo data for %s: %s", country, e)
        return False

    bandwidth = sum(relay.observed_bandwidth or 0 for relay in resp_details.relays)
    logger.info(
        "%s: %d relays, %.4f MB/s, published %s",
        country,
        len(resp_details.relays),
        bandwidth / 1000 / 1000,
        resp_details.relays_published,
    )

    if save:
        sql = """INSERT INTO relay_details (
                       created_at,
                       fingerprint,
                       nickname,
                       running,
                       measured,
                       asn,
                       as_name,
                       consensus_weight,
                       platform,
                       version,
                       country,
                       country_name,
                       contact,
                       flags,
                       first_seen,
                       last_seen,
                       last_changed,
                       bandwidth_rate,
                       bandwidth_burst,
                       observed_bandwidth,
                       advertised_bandwidth,
                       consensus_weight_fraction,
                       guard_probability,
                       middle_probability,
                       exit_probability
                    ) VALUES (
                       %(created_at)s,
                       %(fingerprint)s,
                       %(nickname)s,
                       %(running)s,
                       %(measured)s,
                       %(asn)s,
                       %(as_name)s,
                       %(consensus_weight)s,
                       %(platform)s,
                       %(version)s,
                       %(country)s,
                       %(country_name)s,
                       %(contact)s,
                       %(flags)s,
                       %(first_seen)s,
                       %(last_seen)s,
                       %(last_changed)s,
                       %(bandwidth_rate)s,
                       %(bandwidth_burst)s,
                       %(observed_bandwidth)s,
                       %(advertised_bandwidth)s,
                       %(consensus_weight_fraction)s,
                       %(guard_probability)s,
                       %(middle_probability)s,
                       %(exit_probability)s
                       )
                ON CONFLICT (created_at, fingerprint) DO NOTHING
            """
        rows = [
            {**relay.model_dump(), "created_at": resp_details.relays_published}
            for relay in resp_details.relays
        ]
        with PGConn() as pg:
            pg.cur.executemany(sql, rows)
    return True


@cli.command("details", short_help="Get tor nodes details")
@click.option("--country", default="tw", help="country code")
@click.option("--save", default=True, help="save to the database")
def details(country="tw", save=True):
    """收集單一國家"""
    if not fetch_and_save(country, save):
        raise SystemExit(1)


def is_due(country: str, now: datetime) -> bool:
    """這一輪要不要收這個國家。

    每小時收的國家一律要收。每天收一份的國家（DAILY_COUNTRIES）在 UTC
    DAILY_AFTER_HOUR_UTC 點以後、當天還沒有快照時才收，收失敗的話下一個小時會再試。
    now 是不帶時區的 UTC，跟 created_at 一樣。
    """
    if country not in DAILY_COUNTRIES:
        return True
    if now.hour < DAILY_AFTER_HOUR_UTC:
        return False
    with PGConn() as pg:
        row = pg.cur.execute(
            "SELECT 1 FROM relay_details WHERE country = %s AND date(created_at) = %s LIMIT 1",
            (country, now.date()),
        ).fetchone()
    return row is None


@cli.command("collect", short_help="Collect every country in countries.py")
@click.option("--save", default=True, help="save to the database")
def collect(save=True):
    """依序收集 countries.py 的所有國家。

    一次一個，不同時打 Onionoo。某個國家失敗不影響其他國家，全部跑完才以 1 結束。
    DAILY_COUNTRIES 每天只收一份，見 is_due。--save=False 時每個國家都收，不寫資料庫。
    """
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    failed = []
    for country in COUNTRIES:
        try:
            if save and not is_due(country, now):
                logger.info("%s: already collected today, skipped", country)
                continue
            ok = fetch_and_save(country, save)
        except Exception:
            logger.exception("Failed to save %s", country)
            ok = False
        if not ok:
            failed.append(country)
    if failed:
        logger.error("collect failed for: %s", ", ".join(failed))
        raise SystemExit(1)


if __name__ == "__main__":
    cli()
