-- A probe targets one seller without changing the buyer's normal allowlist.
-- Keep its reservation, settlement and request ID in the ordinary job ledger.
ALTER TABLE jobs ADD COLUMN probe_seller text REFERENCES accounts,
    ADD CHECK (probe_seller IS NULL OR (
        transport='inbox' AND invoice_id='demo-01' AND verification='answer_key'
        AND skill='invoice.extract.v1' AND deadline_seconds=60
        AND (seller IS NULL OR seller=probe_seller)
    ));
