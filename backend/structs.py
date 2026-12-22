"""Structs"""

from datetime import datetime

from pydantic import BaseModel, Field


class Relay(BaseModel):
    """Relay Structs"""

    nickname: str
    fingerprint: str
    running: bool
    measured: bool
    asn: str = Field(alias="as")
    as_name: str = ""
    consensus_weight: int
    # Onionoo 還沒處理到描述檔的中繼（多半是幾小時內剛加入的）沒有 platform 與四個頻寬欄位，
    # 有些已經是 Running。缺的時候存成 NULL，不要整批驗證失敗。
    platform: str | None = None
    # Onionoo 從描述檔解析不出 tor 版本時不給這一欄，例如用 Arti 跑的中繼
    version: str | None = None
    contact: str = ""
    country: str
    country_name: str
    flags: list[str]
    first_seen: datetime
    last_seen: datetime
    last_changed: datetime = Field(alias="last_changed_address_or_port")
    bandwidth_rate: int | None = None
    bandwidth_burst: int | None = None
    observed_bandwidth: int | None = None
    advertised_bandwidth: int | None = None
    # 占全網路共識權重的比例，0 到 1。可以用來比較各國的實際轉送能量，中繼數量相同時頻寬可能差很多
    consensus_weight_fraction: float | None = None
    guard_probability: float = 0
    middle_probability: float = 0
    exit_probability: float = 0


class Details(BaseModel):
    """Details Structs"""

    version: str
    build_revision: str
    relays_published: datetime
    bridges_published: datetime
    relays: list[Relay]
