-- Migration 008: 刪除 idx_rd_created_fingerprint_running
--
-- (created_at, fingerprint, running) 這個索引跟唯一約束 relay_details_created_at_fingerprint_key
-- 的前兩欄相同，2026-12-11 移除 vega 圖表端點之後就沒有查詢用到它：正式機 12/11 到 12/18
-- 的 idx_scan 一直是 0。它在正式機占 1.8 GB，每一次收集寫入都要多維護一份。
--
-- CONCURRENTLY 不鎖住資料表，可以在線上執行，但不能包在交易裡（不要加 BEGIN/COMMIT）。
-- 避開每小時第 5 分鐘的收集。重複執行也安全。
--
-- 要建回來的話：
--
--   CREATE INDEX CONCURRENTLY IF NOT EXISTS idx_rd_created_fingerprint_running
--       ON relay_details (created_at, fingerprint, running);

DROP INDEX CONCURRENTLY IF EXISTS idx_rd_created_fingerprint_running;
