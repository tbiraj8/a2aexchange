ALTER TABLE invoices
    ADD COLUMN buyer_account text REFERENCES accounts,
    ADD COLUMN input_hash text,
    ADD COLUMN purge_at timestamptz,
    ADD CHECK (buyer_account IS NULL OR (input_hash IS NOT NULL AND purge_at IS NOT NULL));
CREATE INDEX private_expiry ON invoices (purge_at) WHERE document <> '' AND purge_at IS NOT NULL;
CREATE INDEX job_inputs ON jobs (invoice_id);
