-- Previous attempts remain terminal. A refund can have at most one successor.
ALTER TABLE jobs
    ADD COLUMN max_attempts smallint NOT NULL DEFAULT 1 CHECK (max_attempts BETWEEN 1 AND 3),
    ADD COLUMN attempt_no smallint NOT NULL DEFAULT 1 CHECK (attempt_no BETWEEN 1 AND max_attempts),
    ADD COLUMN previous_job uuid UNIQUE REFERENCES jobs,
    ADD CHECK ((previous_job IS NULL) = (attempt_no = 1)),
    ADD CHECK (max_attempts = 1 OR (transport='inbox' AND buyer_account <> 'buyer'
               AND verification='answer_key' AND probe_seller IS NULL));
