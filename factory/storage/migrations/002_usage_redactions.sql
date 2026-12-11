-- 002: number of redactions applied to an LLM call's prompt (UsageRecord.redactions).
ALTER TABLE usage_records ADD COLUMN redactions INTEGER NOT NULL DEFAULT 0;
