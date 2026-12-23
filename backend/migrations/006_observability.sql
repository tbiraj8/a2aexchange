-- Missing timestamps on pre-upgrade messages are unknown, not zero latency.
ALTER TABLE prompts ADD COLUMN sent_at timestamptz, ADD COLUMN replied_at timestamptz;
ALTER TABLE prompts ALTER COLUMN sent_at SET DEFAULT clock_timestamp();

ALTER TABLE principals
    ADD COLUMN ack_ms integer NOT NULL DEFAULT 2000 CHECK (ack_ms BETWEEN 1 AND 300000),
    ADD COLUMN refund_ms integer NOT NULL DEFAULT 2000 CHECK (refund_ms BETWEEN 1 AND 300000),
    ADD COLUMN target_pct integer NOT NULL DEFAULT 99 CHECK (target_pct BETWEEN 1 AND 100);

ALTER TABLE jobs ADD COLUMN processing_at timestamptz,
    ADD COLUMN ack_ms integer, ADD COLUMN refund_ms integer, ADD COLUMN target_pct integer;

CREATE INDEX workspace_history ON jobs (buyer_account, created_at DESC, id DESC);
