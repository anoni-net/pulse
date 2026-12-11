#!/usr/bin/env bash
# tools/backfill_consensus.py 需要的 Pulse 紀錄，從部署主機匯出到 backfill/（不進版控）。
#   snapshots.csv：各國每天最後一份快照的時間
#   records.csv.gz：tw、hk、jp、kr 每個中繼每天最後一筆紀錄，用來比對與借用欄位
#   fp_countries.csv：每個中繼在 Pulse 裡出現過的國家，避免把其他國家的中繼補進來
# 在工作機的 repo 目錄執行，透過 ssh 讀部署主機的資料庫，只做查詢。
set -euo pipefail
cd "$(dirname "$0")/.."
HOST="${PULSE_HOST:-m6_tailscale}"
mkdir -p backfill
q() {
  ssh -o ConnectTimeout=10 "$HOST" "C=pulse-db-1; U=\$(sudo -n docker exec \$C printenv POSTGRES_USER); DB=\$(sudo -n docker exec \$C printenv POSTGRES_DB); sudo -n docker exec -i \$C psql -U \$U -d \$DB -v ON_ERROR_STOP=1 -q" <<< "$1"
}
q "COPY (SELECT country, date(created_at) AS day, max(created_at) AS snap FROM relay_details
  WHERE created_at >= '2025-03-01' AND created_at < '2026-04-18' GROUP BY 1, 2 ORDER BY 1, 2)
  TO STDOUT WITH CSV HEADER" > backfill/snapshots.csv
q "COPY (SELECT DISTINCT ON (fingerprint, country, date(created_at))
    fingerprint, country, created_at, country_name, asn, as_name, platform, contact, first_seen,
    last_changed, bandwidth_rate, bandwidth_burst, observed_bandwidth, advertised_bandwidth, flags,
    consensus_weight, version, measured, guard_probability, middle_probability, exit_probability,
    running, nickname
  FROM relay_details WHERE country IN ('tw', 'hk', 'jp', 'kr') AND created_at >= '2025-03-01' AND created_at < '2026-07-01'
  ORDER BY fingerprint, country, date(created_at), created_at DESC) TO STDOUT WITH CSV HEADER" | gzip > backfill/records.csv.gz
q "COPY (SELECT DISTINCT fingerprint, country FROM relay_details
  WHERE created_at >= '2025-03-01' AND created_at < '2026-07-01') TO STDOUT WITH CSV HEADER" > backfill/fp_countries.csv
echo "snapshots: $(wc -l < backfill/snapshots.csv) 列；records: $(gzip -dc backfill/records.csv.gz | wc -l) 列；fp_countries: $(wc -l < backfill/fp_countries.csv) 列"
