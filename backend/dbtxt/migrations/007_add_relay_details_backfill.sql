-- Migration 007: 新增 relay_details_backfill，記下事後回填進 relay_details 的列
--
-- 2026-01-31 以前，收集程式遇到超過欄位限制的中繼就中止，後面的中繼沒有寫進去
-- （原因與範圍見 README 的「資料更正紀錄」）。tools/backfill_consensus.py 用 CollecTor 的
-- consensus 補回這些中繼，每補一列就在這張表記一筆，跟 Onionoo 原本的資料分得開。
--
-- consensus_valid_after 是取值的那一份 consensus，borrowed_from 是借用 AS、頻寬等欄位的
-- Pulse 紀錄的時間，借不到時是 NULL。
--
-- 撤回回填的資料：
--
--   BEGIN;
--   DELETE FROM relay_details r USING relay_details_backfill b
--    WHERE r.created_at = b.created_at AND r.fingerprint = b.fingerprint;
--   DELETE FROM relay_details_backfill;
--   COMMIT;
--
-- 只新增一張表，不動 relay_details，可以在線上執行，重複執行也安全。

CREATE TABLE IF NOT EXISTS relay_details_backfill (
    created_at timestamp NOT NULL,
    fingerprint varchar(40) NOT NULL,
    source text NOT NULL DEFAULT 'collector-consensus',
    consensus_valid_after timestamp NOT NULL,
    borrowed_from timestamp,
    inserted_at timestamp NOT NULL DEFAULT (now() AT TIME ZONE 'utc'),
    PRIMARY KEY (created_at, fingerprint)
);
