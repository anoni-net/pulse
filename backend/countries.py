"""收集的國家，Onionoo 的 country 參數用的 ISO 3166-1 兩碼小寫。

收集排程（tor.py collect）、API 的 country 參數與 /api/freshness 都讀這一份。
亞洲的地區在前，德國、荷蘭、美國是中繼最多的地區，留著當作參照。
"""

from enum import Enum

COUNTRIES = (
    "tw",
    "hk",
    "mo",
    "jp",
    "kr",
    "sg",
    "vn",
    "in",
    "id",
    "my",
    "ph",
    "th",
    "de",
    "nl",
    "us",
)

# API 的 country 參數，值是 COUNTRIES 裡的代碼，新增國家只改上面的清單
Country = Enum("Country", {code.upper(): code for code in COUNTRIES}, type=str)
Country.__doc__ = "Country code for Tor relay queries, one of the collected countries."

# 參照國家每天只收一份快照。三國合計約 6,700 個中繼，占每份快照的 95%，每小時收的話一年多出
# 約 6,000 萬列，頁面（/api/summary）卻只讀每天最後一份。2026-12-11 起改成每天一份。
DAILY_COUNTRIES = frozenset({"de", "nl", "us"})

# 每天的快照在 UTC 這個小時之後收。Onionoo 的發布時間比實際時間晚一到兩個小時，
# 太早收的話發布時間還是前一天，快照會算到前一天去
DAILY_AFTER_HOUR_UTC = 3
