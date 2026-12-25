ALTER TABLE jobs ADD COLUMN layout_id text
    CHECK (layout_id ~ '^[a-zA-Z0-9_-]{1,40}$');
CREATE INDEX layout_outcomes ON jobs (buyer_account, skill, layout_id, seller)
    WHERE layout_id IS NOT NULL AND state IN ('PAID','REFUNDED');
