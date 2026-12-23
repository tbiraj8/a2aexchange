-- Keep review holds in RESERVED so credit, capacity and daily limits still apply.
ALTER TABLE jobs
    ADD COLUMN skill text NOT NULL DEFAULT 'invoice.extract.v1',
    ADD COLUMN routing text NOT NULL DEFAULT 'cheapest',
    ADD COLUMN weights jsonb,
    ADD COLUMN verification text NOT NULL DEFAULT 'answer_key',
    ADD COLUMN review_until timestamptz,
    ADD COLUMN reviewed_by text REFERENCES accounts,
    ADD COLUMN review_reason text,
    ADD CHECK (review_until IS NULL OR (verification='review' AND delivery IS NOT NULL
        AND (state <> 'RESERVED' OR next_action IS NOT DISTINCT FROM review_until)));
CREATE INDEX seller_outcomes ON jobs (buyer_account, skill, seller)
    WHERE state IN ('PAID','REFUNDED');
