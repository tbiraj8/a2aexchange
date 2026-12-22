ALTER TABLE jobs
    ADD COLUMN next_action timestamptz DEFAULT now(),
    ADD COLUMN bids jsonb NOT NULL DEFAULT '[]',
    ADD COLUMN seller text REFERENCES accounts,
    ADD COLUMN price integer CHECK (price > 0),
    ADD COLUMN reserved integer NOT NULL DEFAULT 0 CHECK (reserved >= 0),
    ADD COLUMN delivery jsonb,
    ADD COLUMN reason text,
    ADD CHECK ((state = 'RESERVED' AND price IS NOT NULL AND reserved = price)
        OR (state <> 'RESERVED' AND reserved = 0));
CREATE INDEX due_jobs ON jobs (next_action) WHERE next_action IS NOT NULL;
CREATE TABLE events (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    job_id uuid NOT NULL REFERENCES jobs,
    at timestamptz NOT NULL DEFAULT clock_timestamp(),
    message text NOT NULL
);
CREATE INDEX job_events ON events (job_id, id);
CREATE TABLE transfers (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    job_id uuid NOT NULL REFERENCES jobs,
    at timestamptz NOT NULL DEFAULT clock_timestamp(),
    phase text NOT NULL CHECK (phase IN ('RESERVE','SETTLE')),
    source text NOT NULL,
    destination text NOT NULL,
    amount integer NOT NULL CHECK (amount > 0),
    CHECK (source <> destination),
    UNIQUE (job_id, phase)
);
