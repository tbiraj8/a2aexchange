ALTER TABLE jobs
    ADD CONSTRAINT routing_policy CHECK (routing IN
        ('best_value', 'cheapest', 'fastest', 'highest_quality', 'custom')),
    ADD CONSTRAINT verification_policy CHECK (verification IN ('answer_key', 'review')),
    ADD CONSTRAINT custom_weights_required CHECK ((routing='custom') = (weights IS NOT NULL));
CREATE INDEX active_uploads ON invoices (buyer_account, purge_at DESC, id DESC)
    WHERE buyer_account IS NOT NULL AND document <> '';
