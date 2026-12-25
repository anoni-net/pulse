# Tor 中繼節點觀測（Pulse）

> 每小時收集臺灣與鄰近地區的 Tor 中繼節點資料，提供觀測頁與公開的 API

Pulse 是 anoni.net 社群 [Tor 中繼節點觀測](https://anoni.net/projects/pulse/)背後的資料收集程式，定期收集並儲存 Tor 中繼節點資料，透過 FastAPI 提供 REST API。公開的 API 在 <https://anoni.net/api/readme>，觀測頁就是用它的 `/api/summary` 畫圖。Pulse 是程式與 repo 的代號，對讀者的名稱是 Tor 中繼節點觀測。

這個專案 2026-10 從 [`anoni-net/docs`](https://github.com/anoni-net/docs) 的 `pulse/` 目錄拆出來，commit 歷史一併帶過來，舊 commit 訊息裡的 PR 編號寫成 `anoni-net/docs#123`。

## 📊 系統架構

```
pulse/
├── backend/           # Python 後端程式碼
│   ├── api.py        # FastAPI 主應用
│   ├── countries.py  # 監控的國家清單
│   ├── tor.py        # Tor 資料收集 CLI
│   ├── tor_onionoo.py # Onionoo API 客戶端
│   ├── ooni.py       # 把各 ASN 的 OONI 觀測次數 CSV 匯入 asn_count
│   ├── pgdb.py       # PostgreSQL 資料庫操作
│   ├── structs.py    # 資料結構定義
│   ├── routers/      # API 路由
│   │   └── summary.py # 國家摘要端點
│   └── dbtxt/        # SQL schema 定義
│       ├── relay_details.sql
│       └── asn_count.sql
├── tools/             # 收集中斷提醒、資料回填與 PostgreSQL 升級的腳本
├── docker-compose.yml # Docker 編排設定
└── .env.sample       # 環境變數範例
```

## ✨ 功能特點

- **定期資料收集**: 依序收集十五個國家（TW、HK、MO、JP、KR、SG、VN、IN、ID、MY、PH、TH、DE、NL、US）的 Tor 中繼資料，清單在 `backend/countries.py`。亞洲的十二個地區每小時收一份，當作參照的德國、荷蘭、美國每天收一份
- **完整資料儲存**: PostgreSQL 資料庫儲存中繼節點詳細資訊與歷史紀錄
- **RESTful API**: FastAPI 提供高效能 REST API
- **健康檢查**: 內建 `/api/healthz` 與 `/api/readyz` 端點（`root_path="/api"`），容器 healthcheck 探測 `/api/readyz`
- **收集中斷提醒**: `/api/freshness` 回傳各國最新快照的時間，`tools/freshness_warn.py` 在狀態改變時推播到 ntfy
- **CORS 支援**: 可配置跨域請求設定
- **Docker 部署**: 一鍵啟動完整服務

## 🛠️ 技術堆疊

- **語言**: Python 3.12+，容器使用 3.15
- **Web 框架**: FastAPI
- **資料庫**: PostgreSQL 19
- **資料庫驅動**: psycopg 3
- **排程器**: Alpine crond
- **容器化**: Docker + Docker Compose
- **套件管理**: uv

## 🚀 快速開始

### 環境需求

- Docker 和 Docker Compose
- （可選）Python 3.12+ 和 uv（用於本地開發）

### 安裝與啟動

1. **複製環境設定檔**

```bash
cp .env.sample .env
```

2. **編輯 `.env` 設定資料庫與 API**

```bash
PG_HOST="127.0.0.1:5432"
API_HOST="127.0.0.1:8000"
PG_DB="your_database"
PG_USER="your_username"
PG_PASSWORD="your_password"

# Optional: CORS 設定
CORS_ALLOW_ORIGINS="https://example.com"
CORS_ALLOW_CREDENTIALS="false"
```

3. **啟動所有服務**

```bash
docker-compose up -d
```

4. **查看服務狀態**

```bash
docker-compose ps
```

5. **存取 API 文件**

開啟瀏覽器訪問：`http://localhost:8000/api/readme`

### 停止服務

```bash
docker-compose down
```

## 📡 Docker 服務說明

### db (PostgreSQL)
- **映像**: `postgres:19.0-alpine3.24`
- **功能**: PostgreSQL 資料庫服務
- **健康檢查**: 使用 `pg_isready` 確認資料庫可用性
- **資料持久化**: `./data` 掛到 `/var/lib/postgresql`，資料在 `data/19/docker`

### db-init
- **映像**: `postgres:19.0-alpine3.24`
- **功能**: 初始化資料庫 schema
- **執行時機**: 僅在 db 服務健康後執行一次
- **SQL 檔案**: 自動執行 `dbtxt/*.sql`

### backend
- **基礎映像**: `python:3.15.0-alpine3.24`
- **功能**: 定期收集 Tor 中繼資料
- **排程**:
  - `@reboot`: 容器啟動時立即執行一次
  - `5 * * * *`: 每小時第 5 分鐘執行
- **監控國家**: TW、HK、MO、JP、KR、SG、VN、IN、ID、MY、PH、TH、DE、NL、US（`backend/countries.py`），`tor.py collect` 一次一個依序收集。DE、NL、US 每天只收一份，在 UTC 3 點以後、當天還沒有快照時才收

### api
- **基礎映像**: `python:3.15.0-alpine3.24`
- **功能**: 提供 REST API 與圖表資料端點
- **端點路徑**: `/api/*` (配置 `root_path="/api"`)
- **文件**: `/api/readme` (Swagger UI)
- **健康檢查**:
  - `/api/healthz`: 基本健康檢查，只回應用程式版本，不連資料庫
  - `/api/readyz`: 每次呼叫都連線資料庫，連不上回 503。容器 healthcheck 探測這一支
  - 兩支都送 `Cache-Control: no-store`，避免 CDN 把健康狀態存起來

## 🔧 API 端點

### 健康檢查

- `GET /api/healthz` - 基本健康檢查，只回版本，不連資料庫
- `GET /api/readyz` - 就緒檢查，連線資料庫，連不上回 503
- `GET /api/freshness?hours=4` - 每個國家最新快照的時間與距今幾小時，超過 `hours` 的列在 `stale`。沒有中繼的國家不會有快照，也會列進去，例如澳門從 2026-11-12 起在 Onionoo 上沒有任何中繼。資料庫連不上回 503

`/api/summary` 送 `Cache-Control: public, max-age=300`，與 `summary.py` 行程內的 `TTLCache` 同一個 TTL。健康檢查端點送 `no-store`。

### 國家摘要

`GET /api/summary?country=tw&days=60` 一次回傳一個國家在 anoni.net Pulse 頁面要畫的所有資料：

- `daily`：每天最後一次快照的運作中與已停止數量、運作中的總頻寬、ASN 數、Guard、Middle、Exit 數量，以及 `weight`（運作中中繼占全網路共識權重的比例，0 到 1，2026-10 之前的快照是 `null`）
- `series`：每天運作中的中繼在各 Tor 版本系列（例如 `0.4.9`）的數量
- `versions`：每天運作中的中繼在各個完整版本（例如 `0.4.9.14`）的數量，看新版發布後的更新速度
- `latest`：最近一次快照的 ASN、版本與旗標分布

`days` 介於 7 到 365，預設 60。每天只取最後一次快照，不是整天出現過的所有中繼，這樣查詢只會讀到期間內的資料，美國 60 天約一秒。完整的參數見 API 文件 `http://localhost:8000/api/readme`。

早期另有五個 Vega-Lite 圖表端點（`/api/vega/tor/relays/running`、`version`、`asn`、`node_type`、`flags`），每次都掃過當天全部的快照，美國的 flags 查詢要 50 秒以上。anoni.net 的頁面都改讀 `/api/summary` 之後，2026-12-11 移除。

## 💻 本地開發

### 設定開發環境

```bash
cd backend
uv sync
```

### 啟動 API 開發伺服器

```bash
# 使用 FastAPI CLI
uv run fastapi dev api.py

# 或使用 uvicorn
uv run uvicorn api:app --reload
```

### 手動收集資料

```bash
# 依序收集 countries.py 的全部國家
uv run python tor.py collect

# 只收集日本
uv run python tor.py details --country=jp
```

## 🗄️ 資料庫 Schema

### relay_details 表

儲存 Tor 中繼節點的詳細資訊：

| 欄位 | 類型 | 說明 |
|------|------|------|
| created_at | timestamp | 資料收集時間 |
| fingerprint | varchar(40) | 中繼節點指紋 |
| nickname | text | 節點暱稱 |
| running | boolean | 是否運行中 |
| measured | boolean | 是否已測量 |
| asn | varchar(10) | ASN 編號 |
| as_name | text | ASN 名稱 |
| consensus_weight | integer NOT NULL | 共識權重 |
| platform | text | 平台資訊 |
| version | text | Tor 版本 |
| country | varchar(10) | 國家代碼 |
| country_name | text | 國家名稱 |
| contact | text | 聯絡資訊 |
| flags | varchar(20)[] | 節點旗標 |
| first_seen | timestamp | 首次發現時間 |
| last_seen | timestamp | 最後發現時間 |
| last_changed | timestamp | 最後變更時間 |
| bandwidth_rate | bigint | 頻寬速率 |
| bandwidth_burst | bigint | 突發頻寬 |
| observed_bandwidth | bigint | 觀測頻寬 |
| advertised_bandwidth | bigint | 宣告頻寬 |
| guard_probability | NUMERIC(7, 6) | Guard 機率 |
| middle_probability | NUMERIC(7, 6) | Middle 機率 |
| exit_probability | NUMERIC(7, 6) | Exit 機率 |
| consensus_weight_fraction | double precision | 占全網路共識權重的比例（0 到 1），migration 006 之前是 NULL |

**唯一約束**: `(created_at, fingerprint)`

時間欄位不帶時區，Onionoo 的時間是 UTC。Onionoo 還沒處理到描述檔的中繼（多半是剛加入的）沒有 `platform` 與四個頻寬欄位，用 Arti 跑的中繼可能沒有 `version`，都存成 NULL。結構定義在 `dbtxt/relay_details.sql`，改既有資料庫的流程見 `AGENTS.md` 的「Schema 修改流程」。

### relay_details_backfill 表

記下事後回填進 `relay_details` 的列（migration 007），一列對應一筆回填的 `(created_at, fingerprint)`，另外記下取值的 consensus 時間與借用欄位的紀錄時間。用來把回填的資料跟 Onionoo 原本的資料分開，撤回的方法寫在遷移檔的開頭。背景見下面的「資料更正紀錄」。

### asn_count 表

儲存 ASN 統計資料（請參閱 `dbtxt/asn_count.sql`）

## ⏰ 定期任務

Backend 容器使用 Alpine Linux 的 crond 執行定期任務：

```cron
# 容器啟動時立即執行一次
@reboot cd /app; uv run tor.py collect

# 每小時第 5 分鐘執行
5 * * * * cd /app; uv run tor.py collect
```

## 🔍 日誌查看

```bash
# 查看所有服務日誌
docker-compose logs -f

# 查看特定服務日誌
docker-compose logs -f api
docker-compose logs -f backend
docker-compose logs -f db
```

## 🛡️ 安全注意事項

- 請勿將 `.env` 檔案提交到版本控制系統
- 使用強密碼設定資料庫
- 在生產環境中適當配置 CORS 設定
- 基底映像由 Dependabot 每週檢查，見「套件升級與部署」

## 📝 開發指南

### 程式碼風格

- 使用 `ruff` 進行程式碼檢查（配置於 `pyproject.toml`）
- Python 版本：3.12+
- 行長度：100 字元
- 啟用規則：E (錯誤), F (pyflakes), I (import sorting)

### 資料庫連線

- 使用 psycopg 3（非 psycopg2）
- 連線字串格式：`postgresql://{user}:{password}@{host}:{port}/{database}`
- 環境變數：`PG_CONN`

### API 開發注意事項

- 所有端點需加上 `/api` 前綴（`root_path="/api"`）
- CORS 透過環境變數 `CORS_ALLOW_ORIGINS` 和 `CORS_ALLOW_CREDENTIALS` 控制
- 使用 FastAPI 的自動文件生成功能

## 📦 套件升級與部署

相依套件與基底映像由 Dependabot 每週檢查一次，設定在 `.github/dependabot.yml`：

- `backend/uv.lock` 的 Python 套件，合成一個 PR
- `backend/Dockerfile`、`backend/Dockerfile.api` 的 uv 與 Python 基底映像
- `docker-compose.yml` 的 PostgreSQL 映像
- GitHub Actions 的版本

每個 PR 都會執行 `check` workflow：`uv sync --locked`、ruff 與模組匯入，接上 PostgreSQL 服務容器執行 `test_api.py`（收集器的寫入與各端點的查詢），再 build 兩個映像，不接資料庫啟動 API，`/api/healthz` 回得出版本才算通過。

手動升級 Python 套件：

```bash
cd backend
uv lock --upgrade
uv sync
uv run ruff check .
uv run fastapi dev api.py   # 打 /api/healthz、/api/readme 確認
```

FastAPI 沒有用 `fastapi[standard]` 這組選用相依，只列 `fastapi`、`fastapi-cli` 與 `uvicorn[standard]`。`standard` 裡有部署到 FastAPI Cloud 的 CLI、sentry、httpx、jinja2 與表單處理的套件，Pulse 都用不到，拿掉之後少裝十二個套件。

部署沒有接 CI，PR 合併之後在部署主機的 repo 目錄執行：

```bash
git pull
docker compose build
docker compose up -d
```

資料目錄 `data/` 不受影響，容器重建大約十幾秒。部署前把 `backend/api.py` 的 `version` 改成當天日期，部署後打 `/api/healthz` 確認 `version` 換成新的，再打 `/api/readyz` 確認資料庫連得上。

### 收集中斷的提醒

readyz 只確認資料庫連得上，收集器停掉時 API 照樣健康，2026-07-08 到 08-23 的 47 天就是這樣漏掉的。`tools/freshness_warn.py` 每小時讀一次 `/api/freshness`，任何國家的最新快照超過 4 小時（每天收一份的國家是 28 小時）、或 API 沒有回應時推播到 ntfy，恢復時再推一次。狀態沒有變化就不推，不會每小時重複。

腳本只用標準函式庫，在部署主機上用系統的 python3 執行。加進部署主機的 user crontab，錯開收集的第 5 分鐘：

```cron
40 * * * * PULSE_API=http://<API_HOST>/api PULSE_NTFY=http://<ntfy 主機>/<topic> python3 /path/to/pulse/tools/freshness_warn.py >> /path/to/pulse-freshness.log 2>&1
```

`<API_HOST>` 填 `.env` 裡 `API_HOST` 的位址與埠，省略 `PULSE_API` 時用 `http://127.0.0.1:8899/api`。加 `--force` 會不管狀態推播一次，用來確認通知收得到。其他環境變數寫在腳本開頭。

### PostgreSQL 換 major 版本

PostgreSQL 換 major 版本時資料目錄不相容，不能只改映像標籤。Dependabot 開出 major 版本的 PR 時不要直接合併，照下面的步驟搬資料，2026-10 從 17 換 18、2026-12 從 18 換 19 都是這樣做的。

1. 在 repo 目錄、舊版還在執行時，執行 `NEW_PG=postgres:<新版的標籤> bash tools/pg-major-upgrade.sh`，標籤跟 Dependabot 的 PR 一致。它會停掉 backend 凍結寫入（api 繼續服務），用新版的 `pg_dump` 匯出到 `backup/`，在暫時的新版容器裡還原到 `data-new/`，最後比對兩邊的筆數
2. 筆數一致之後切換，停機只有這一段，大約十幾秒：

    ```bash
    docker compose down
    sudo mv data data-old && sudo mv data-new data
    git pull                     # 換成新版的 docker-compose.yml
    docker compose up -d --build
    ```

3. 確認 `/api/readyz`、`/api/summary` 與下一輪收集都正常之後，再刪掉 `data-old/` 與 `backup/` 的匯出檔

18 版起資料放在 `data/<major 版本>/docker`，目前是 `data/19/docker`，掛載點是整個 `/var/lib/postgresql`。之後換版也可以改用 `pg_upgrade --link`，在同一個掛載點裡直接升級。

## 📋 資料更正紀錄

### 2025 年的中繼漏收（2026-12 回填）

2026-01-31 以前的收集程式逐筆寫入、每筆立即提交。Onionoo 回傳的中繼只要有一筆超過欄位限制，寫入就中止，同一個國家同一小時排在它後面的中繼全部沒有存到。2026-01-14 放寬 `platform`，2026-01-31 改成一個國家整批提交、出錯整批撤回，之後不會再只存到一部分，2026-04-18 再放寬其他欄位。

| 地區 | 期間 | 原因 | 回填列數 |
|---|---|---|---|
| 台灣 | 2025-10-29 到 2026-01-13 | 一個中繼的 `platform` 有 41 字元，當時的上限是 40。2025-11-18 到 11-27 一筆都沒有存到 | 716 |
| 台灣 | 2025-06-27 | 原因沒有查到 | 4 |
| 香港 | 2025-10-24 到 2025-12-21，其中 11-20、11-21、11-26 沒有缺 | 四個中繼的 `consensus_weight` 超過當時的上限 32767 | 261 |
| 日本 | 2025-06-16 到 2025-08-16 | 原因沒有查到，這段期間沒有權重超標的中繼，推測是 `platform` 或 `contact` 太長 | 1,620 |
| 日本 | 2025-12-11 到 12-13 | 原因沒有查到 | 178 |

漏收的日子由資料判定：2026-12-11 用 CollecTor 封存的 consensus 比對 2025-03 到 2026-04-17 每天最後一份快照，缺的運作中中繼有 3 個以上、而且占該國 consensus 兩成以上的日子才回填，韓國沒有符合的日子。漏收的日子裡，Pulse 記到的中繼在台灣 2025-10 以後不到兩成，日本 6 到 8 月約六成、12 月約一成，香港約七成五。`/api/summary` 與節點觀測頁在這段期間的中繼數因此偏低，例如台灣在 2025-12 只顯示 2 個，consensus 裡同期有 11 到 12 個。

`tools/backfill_consensus.py` 用同一小時的 consensus 補回每天最後一份快照（`/api/summary` 只讀這一份）裡缺的運作中中繼。運作狀態、旗標、權重、版本、nickname 與三種路徑機率取自 consensus，重算 Pulse 原本存下的中繼時，這幾欄跟 Onionoo 的值有 99.7% 以上一致。AS、頻寬、`platform`、`contact`、`first_seen` 借用同一個中繼日期最接近的 Pulse 紀錄。`consensus_weight_fraction` 留空，2026-10-10 以前的快照都沒有這個值。補進去的每一列都記在 `relay_details_backfill`。

回填之後仍然不準的地方：

- 只補運作中的中繼，這幾段期間「停止運作」的數量仍然偏低
- 香港補進去的 261 列、日本 2025-06 到 08 的 71 列在 Pulse 裡沒有其他紀錄可以借用，AS 與頻寬留空，這些日子的 AS 數與頻寬加總仍然偏低
- 國家用 tor 附帶的 GeoIP 判斷，跟 Onionoo 的判斷在香港、日本約有一成以內的出入，台灣一致
- 同一天其他小時的快照維持原樣

2026-03-07 到 03-31 與 2026-07-08 到 08-23 所有國家都沒有快照，後者是收集程式停止，前者的原因沒有查到。兩段的原因都跟欄位限制無關，沒有回填，圖上維持缺口。2026-04-02 到 04-17 CollecTor 缺 consensus 封存檔，沒有比對。季報的數字在產生時就固定下來，2026 Q3 季報涵蓋 2026-04 以後，不受這次回填影響。

## 📄 授權

MIT License - 詳見專案根目錄的 LICENSE 檔案

---

# Tor Relay Watch (Pulse)

> Collects Tor relay data for Taiwan and nearby regions every hour, serving the watch page and a public API

Pulse is the data collector behind the anoni.net community's [Tor Relay Watch](https://anoni.net/en/projects/pulse/). It periodically collects and stores Tor relay node data, providing a REST API through FastAPI.

The public API is at <https://anoni.net/api/readme>, and the watch page draws its charts from `/api/summary`. Pulse is the code name of the program and repository; readers know it as Tor Relay Watch.

The project was split out of the `pulse/` directory of [`anoni-net/docs`](https://github.com/anoni-net/docs) in 2026-10 with its commit history. Pull request numbers in the older commit messages are written as `anoni-net/docs#123`.

## 📊 System Architecture

```
pulse/
├── backend/           # Python backend code
│   ├── api.py        # FastAPI main application
│   ├── countries.py  # List of monitored countries
│   ├── tor.py        # Tor data collection CLI
│   ├── tor_onionoo.py # Onionoo API client
│   ├── ooni.py       # Imports a CSV of OONI measurement counts per ASN into asn_count
│   ├── pgdb.py       # PostgreSQL database operations
│   ├── structs.py    # Data structure definitions
│   ├── routers/      # API routers
│   │   └── summary.py # Country summary endpoint
│   └── dbtxt/        # SQL schema definitions
│       ├── relay_details.sql
│       └── asn_count.sql
├── tools/             # Scripts for collection alerts, backfills and PostgreSQL upgrades
├── docker-compose.yml # Docker orchestration config
└── .env.sample       # Environment variables example
```

## ✨ Features

- **Scheduled Data Collection**: Collect Tor relay data for fifteen countries (TW, HK, MO, JP, KR, SG, VN, IN, ID, MY, PH, TH, DE, NL, US), one after another; the list is in `backend/countries.py`. The twelve Asian regions are collected every hour, and Germany, the Netherlands and the United States, kept as a reference, once a day
- **Complete Data Storage**: PostgreSQL database stores relay node details and historical records
- **RESTful API**: High-performance REST API provided by FastAPI
- **Health Checks**: Built-in `/api/healthz` and `/api/readyz` endpoints; the container healthcheck probes `/api/readyz`
- **Collection Alerts**: `/api/freshness` reports the latest snapshot of each country, and `tools/freshness_warn.py` pushes to ntfy when that changes
- **CORS Support**: Configurable cross-origin request settings
- **Docker Deployment**: One-click launch of complete services

## 🛠️ Tech Stack

- **Language**: Python 3.12+, with 3.15 in the containers
- **Web Framework**: FastAPI
- **Database**: PostgreSQL 19
- **Database Driver**: psycopg 3
- **Scheduler**: Alpine crond
- **Containerization**: Docker + Docker Compose
- **Package Manager**: uv

## 🚀 Quick Start

### Requirements

- Docker and Docker Compose
- (Optional) Python 3.12+ and uv (for local development)

### Installation & Launch

1. **Copy environment configuration file**

```bash
cp .env.sample .env
```

2. **Edit `.env` to configure database and API**

```bash
PG_HOST="127.0.0.1:5432"
API_HOST="127.0.0.1:8000"
PG_DB="your_database"
PG_USER="your_username"
PG_PASSWORD="your_password"

# Optional: CORS settings
CORS_ALLOW_ORIGINS="https://example.com"
CORS_ALLOW_CREDENTIALS="false"
```

3. **Start all services**

```bash
docker-compose up -d
```

4. **Check service status**

```bash
docker-compose ps
```

5. **Access API documentation**

Open browser and visit: `http://localhost:8000/api/readme`

### Stop Services

```bash
docker-compose down
```

## 📡 Docker Services

### db (PostgreSQL)
- **Image**: `postgres:19.0-alpine3.24`
- **Function**: PostgreSQL database service
- **Health Check**: Uses `pg_isready` to verify database availability
- **Data Persistence**: Mounts `./data` directory

### db-init
- **Image**: `postgres:19.0-alpine3.24`
- **Function**: Initialize database schema
- **Execution**: Runs once after db service is healthy
- **SQL Files**: Automatically executes `dbtxt/*.sql`

### backend
- **Base Image**: `python:3.15.0-alpine3.24`
- **Function**: Periodically collect Tor relay data
- **Schedule**:
  - `@reboot`: Execute once immediately on container startup
  - `5 * * * *`: Execute at minute 5 of every hour
- **Monitored Countries**: TW, HK, MO, JP, KR, SG, VN, IN, ID, MY, PH, TH, DE, NL, US (`backend/countries.py`), collected one at a time by `tor.py collect`. DE, NL and US get one snapshot a day, taken after 03:00 UTC once the day has none yet

### api
- **Base Image**: `python:3.15.0-alpine3.24`
- **Function**: Provide REST API and chart data endpoints
- **Endpoint Path**: `/api/*` (configured with `root_path="/api"`)
- **Documentation**: `/api/readme` (Swagger UI)
- **Health Checks**:
  - `/api/healthz`: Basic health check, reports the app version only, never touches the database
  - `/api/readyz`: Opens a database connection on every call, answers 503 when it fails. The container healthcheck probes this one
  - Both send `Cache-Control: no-store` so a CDN never serves a stale health verdict

## 🔧 API Endpoints

### Health Checks

- `GET /api/healthz` - Basic health check, version only, never touches the database
- `GET /api/readyz` - Readiness check, opens a database connection, answers 503 when it fails
- `GET /api/freshness?hours=4` - Latest snapshot of each country and its age in hours; countries older than `hours` are listed in `stale`. A country without relays gets no snapshots and is listed too: Macau has had no relays on Onionoo since 2026-11-12. Answers 503 when the database is unreachable

`/api/summary` sends `Cache-Control: public, max-age=300`, the same TTL as the in-process `TTLCache` in `summary.py`. Health endpoints send `no-store`.

### Country Summary

`GET /api/summary?country=tw&days=60` returns everything the anoni.net Pulse page draws for one country in a single response:

- `daily`: running and stopped counts, total bandwidth of running relays, number of ASNs, Guard, Middle and Exit counts, and `weight` (the running relays' share of the network's consensus weight, 0 to 1, `null` before 2026-10), from the last snapshot of each day
- `series`: running relays per Tor release series (for example `0.4.9`) per day
- `versions`: running relays per full Tor version (for example `0.4.9.14`) per day, to see how fast operators upgrade after a release
- `latest`: the ASNs, versions and flags of the most recent snapshot

`days` ranges from 7 to 365 and defaults to 60. Each day is represented by its last snapshot rather than every relay seen during the day, so the query only reads data inside the window. Sixty days for the United States takes about a second. See the API documentation at `http://localhost:8000/api/readme` for every parameter.

Five earlier Vega-Lite chart endpoints (`/api/vega/tor/relays/running`, `version`, `asn`, `node_type`, `flags`) scanned every snapshot of each day, and the United States flags query took over fifty seconds. They were removed on 2026-12-11, after the anoni.net pages had all moved to `/api/summary`.

## 💻 Local Development

### Setup Development Environment

```bash
cd backend
uv sync
```

### Start API Development Server

```bash
# Using FastAPI CLI
uv run fastapi dev api.py

# Or using uvicorn
uv run uvicorn api:app --reload
```

### Manual Data Collection

```bash
# Collect every country in countries.py, one after another
uv run python tor.py collect

# Collect Japan only
uv run python tor.py details --country=jp
```

## 🗄️ Database Schema

### relay_details Table

Stores detailed information about Tor relay nodes:

| Field | Type | Description |
|-------|------|-------------|
| created_at | timestamp | Data collection time |
| fingerprint | varchar(40) | Relay node fingerprint |
| nickname | text | Node nickname |
| running | boolean | Whether running |
| measured | boolean | Whether measured |
| asn | varchar(10) | ASN number |
| as_name | text | ASN name |
| consensus_weight | integer NOT NULL | Consensus weight |
| platform | text | Platform information |
| version | text | Tor version |
| country | varchar(10) | Country code |
| country_name | text | Country name |
| contact | text | Contact information |
| flags | varchar(20)[] | Node flags |
| first_seen | timestamp | First seen time |
| last_seen | timestamp | Last seen time |
| last_changed | timestamp | Last changed time |
| bandwidth_rate | bigint | Bandwidth rate |
| bandwidth_burst | bigint | Burst bandwidth |
| observed_bandwidth | bigint | Observed bandwidth |
| advertised_bandwidth | bigint | Advertised bandwidth |
| guard_probability | NUMERIC(7, 6) | Guard probability |
| middle_probability | NUMERIC(7, 6) | Middle probability |
| exit_probability | NUMERIC(7, 6) | Exit probability |
| consensus_weight_fraction | double precision | Share of the whole network's consensus weight (0 to 1), NULL before migration 006 |

**Unique Constraint**: `(created_at, fingerprint)`

Timestamps carry no time zone; Onionoo reports UTC. Relays whose descriptor Onionoo has not processed yet, usually ones that joined in the last few hours, have no `platform` and none of the four bandwidth fields, and relays running Arti may have no `version`; those are stored as NULL. The schema is defined in `dbtxt/relay_details.sql`; see "Schema 修改流程" in `AGENTS.md` for changing an existing database.

### relay_details_backfill Table

Records the rows added to `relay_details` after the fact (migration 007), one row per backfilled `(created_at, fingerprint)`, with the consensus the values came from and the record the borrowed fields came from. It keeps backfilled data apart from what Onionoo returned; the migration file explains how to undo it. See "Data Corrections" below for the background.

### asn_count Table

Stores ASN statistics (see `dbtxt/asn_count.sql`)

## ⏰ Scheduled Tasks

The backend container uses Alpine Linux's crond to execute scheduled tasks:

```cron
# Execute once immediately on container startup
@reboot cd /app; uv run tor.py collect

# Execute at minute 5 of every hour
5 * * * * cd /app; uv run tor.py collect
```

## 🔍 View Logs

```bash
# View all service logs
docker-compose logs -f

# View specific service logs
docker-compose logs -f api
docker-compose logs -f backend
docker-compose logs -f db
```

## 🛡️ Security Considerations

- Do not commit `.env` file to version control
- Use strong passwords for database configuration
- Configure CORS settings appropriately in production
- Dependabot checks the base images weekly, see "Upgrading Dependencies and Deploying"

## 📝 Development Guide

### Code Style

- Use `ruff` for code linting (configured in `pyproject.toml`)
- Python version: 3.12+
- Line length: 100 characters
- Enabled rules: E (errors), F (pyflakes), I (import sorting)

### Database Connection

- Use psycopg 3 (not psycopg2)
- Connection string format: `postgresql://{user}:{password}@{host}:{port}/{database}`
- Environment variable: `PG_CONN`

### API Development Notes

- All endpoints need `/api` prefix (`root_path="/api"`)
- CORS controlled through environment variables `CORS_ALLOW_ORIGINS` and `CORS_ALLOW_CREDENTIALS`
- Use FastAPI's automatic documentation generation

## 📦 Upgrading Dependencies and Deploying

Dependabot checks dependencies and base images weekly, configured in `.github/dependabot.yml`:

- Python packages in `backend/uv.lock`, grouped into one PR
- The uv and Python base images in `backend/Dockerfile` and `backend/Dockerfile.api`
- The PostgreSQL image in `docker-compose.yml`
- GitHub Actions versions

Every PR runs the `check` workflow: `uv sync --locked`, ruff and a module import, `test_api.py` against a PostgreSQL service container (collector writes and every endpoint's queries), then a build of both images and an API start without a database. It passes only if `/api/healthz` returns a version.

To upgrade the Python packages by hand:

```bash
cd backend
uv lock --upgrade
uv sync
uv run ruff check .
uv run fastapi dev api.py   # check /api/healthz and /api/readme
```

FastAPI is not installed with the `fastapi[standard]` extra. The dependencies list `fastapi`, `fastapi-cli` and `uvicorn[standard]` directly. The `standard` extra brings in the FastAPI Cloud deployment CLI, sentry, httpx, jinja2 and form handling, none of which Pulse uses, and dropping it removes twelve packages.

Deployment is not wired to CI. After a PR is merged, run this in the repository directory on the host:

```bash
git pull
docker compose build
docker compose up -d
```

The `data/` directory is untouched, and recreating the containers takes a dozen seconds or so. Before deploying, set `version` in `backend/api.py` to the date. After deploying, check that `/api/healthz` reports the new `version`, then that `/api/readyz` reaches the database.

### Alerts when collection stops

readyz only checks that the database is reachable, so the API stays healthy when the collector stops. That is how 47 days, from 2026-07-08 to 08-23, went missing. `tools/freshness_warn.py` reads `/api/freshness` once an hour and pushes to ntfy when any country's latest snapshot is more than 4 hours old (28 hours for countries collected once a day) or the API does not respond, and once more on recovery. It stays quiet while the state is unchanged, so it does not repeat every hour.

The script uses only the standard library and runs with the system python3 on the host. Add it to the host's user crontab, away from collection at minute 5:

```cron
40 * * * * PULSE_API=http://<API_HOST>/api PULSE_NTFY=http://<ntfy host>/<topic> python3 /path/to/pulse/tools/freshness_warn.py >> /path/to/pulse-freshness.log 2>&1
```

Set `<API_HOST>` to the address and port of `API_HOST` in `.env`; without `PULSE_API` the script uses `http://127.0.0.1:8899/api`. `--force` pushes once regardless of state, to check that notifications arrive. The other environment variables are listed at the top of the script.

### Changing the PostgreSQL major version

A PostgreSQL major version change needs a data migration, since the data directory is not compatible across major versions. Do not merge a Dependabot PR for a major version as is. Follow these steps instead, which is how the moves from 17 to 18 in 2026-10 and from 18 to 19 in 2026-12 were done.

1. In the repository directory, with the old version still running, run `NEW_PG=postgres:<new tag> bash tools/pg-major-upgrade.sh`, with the tag from the Dependabot PR. It stops the backend to freeze writes (the API keeps serving), exports with the new version's `pg_dump` into `backup/`, restores into `data-new/` in a temporary container of the new version, and compares row counts on both sides
2. Once the counts match, switch over. This is the only downtime, a dozen seconds or so:

    ```bash
    docker compose down
    sudo mv data data-old && sudo mv data-new data
    git pull                     # brings in the new docker-compose.yml
    docker compose up -d --build
    ```

3. After `/api/readyz`, `/api/summary` and the next collection run all check out, delete `data-old/` and the dump in `backup/`

From version 18 the data lives in `data/<major version>/docker`, currently `data/19/docker`, with the whole `/var/lib/postgresql` as the mount point. A future upgrade can use `pg_upgrade --link` in place within the same mount.

## 📋 Data Corrections

### Relays missed in 2025 (backfilled in 2026-12)

Before 2026-01-31 the collector wrote one row at a time and committed each one. As soon as one relay returned by Onionoo exceeded a column limit, the writes stopped, and every relay after it in that country's hourly snapshot was lost. `platform` was widened on 2026-01-14. From 2026-01-31 each country is committed as a whole and rolled back on error, so a snapshot can no longer be saved halfway, and the other columns were widened on 2026-04-18.

| Region | Period | Cause | Rows backfilled |
|---|---|---|---|
| Taiwan | 2025-10-29 to 2026-01-13 | One relay's `platform` was 41 characters, over the limit of 40 at the time. Nothing was saved from 2025-11-18 to 11-27 | 716 |
| Taiwan | 2025-06-27 | Cause not found | 4 |
| Hong Kong | 2025-10-24 to 2025-12-21, except 11-20, 11-21 and 11-26 | Four relays had a `consensus_weight` above the limit of 32767 at the time | 261 |
| Japan | 2025-06-16 to 2025-08-16 | Cause not found; no relay exceeded the weight limit in this period, so most likely a long `platform` or `contact` | 1,620 |
| Japan | 2025-12-11 to 12-13 | Cause not found | 178 |

The affected days were identified from the data: on 2026-12-11 the last snapshot of each day from 2025-03 to 2026-04-17 was compared with the consensus archived by CollecTor, and a day was backfilled when at least 3 running relays were missing and they made up at least 20% of that country's relays in the consensus. No day in South Korea met this. On the affected days Pulse recorded under 20% of Taiwan's relays from 2025-10, about 60% of Japan's in June to August and about 10% in December, and about 75% of Hong Kong's. `/api/summary` and the relay observation page showed too few relays for those dates: Taiwan showed 2 relays in 2025-12, while the consensus had 11 to 12.

`tools/backfill_consensus.py` adds the running relays missing from the last snapshot of each day (the only one `/api/summary` reads), using the consensus of the same hour. Running status, flags, weight, version, nickname and the three path-selection probabilities come from the consensus; recomputing the relays Pulse did save, these match Onionoo's values in more than 99.7% of rows. AS, bandwidth, `platform`, `contact` and `first_seen` are borrowed from the same relay's Pulse record nearest in date. `consensus_weight_fraction` is left NULL, as for every snapshot before 2026-10-10. Every added row is recorded in `relay_details_backfill`.

What remains off after the backfill:

- Only running relays were added, so the number of stopped relays in these periods is still too low
- All 261 rows added for Hong Kong and 71 rows for Japan in 2025-06 to 08 have no other Pulse record to borrow from, so AS and bandwidth are empty and the AS count and total bandwidth for those days are still too low
- Countries come from the GeoIP file shipped with tor, which differs from Onionoo's for up to about 10% of relays in Hong Kong and Japan; Taiwan matches
- Snapshots from other hours of the same day are unchanged

2026-03-07 to 03-31 and 2026-07-08 to 08-23 have no snapshots for any country. The second period is when the collector stopped; the cause of the first was not found. Neither is caused by the column limits; they are not backfilled and stay as gaps in the charts. CollecTor has no consensus archive for 2026-04-02 to 04-17, so those days were not compared. Quarterly report figures are frozen when the report is generated, and the 2026 Q3 report covers 2026-04 onward, so it is not affected.

## 📄 License

MIT License - See LICENSE file in project root directory

---

**Copyright © 2023-2026 anoni.net Pulse Project**
