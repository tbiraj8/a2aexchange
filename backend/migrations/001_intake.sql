CREATE TYPE job_state AS ENUM ('OPEN', 'RESERVED', 'PAID', 'REFUNDED', 'UNMATCHED', 'UNFUNDED');

CREATE TABLE accounts (
    id text PRIMARY KEY,
    credits bigint NOT NULL CHECK (credits >= 0)
);
INSERT INTO accounts VALUES ('buyer', 100), ('S01', 0), ('S02', 0), ('S03', 0);

CREATE TABLE invoices (
    id text PRIMARY KEY,
    document text NOT NULL
);

CREATE TABLE jobs (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    request_id uuid NOT NULL UNIQUE,
    invoice_id text NOT NULL REFERENCES invoices,
    budget integer NOT NULL CHECK (budget > 0),
    deadline_seconds integer NOT NULL CHECK (deadline_seconds > 0),
    scenario text NOT NULL CHECK (scenario IN ('correct', 'wrong_total', 'expired')),
    state job_state NOT NULL DEFAULT 'OPEN',
    created_at timestamptz NOT NULL DEFAULT statement_timestamp(),
    deadline_at timestamptz NOT NULL,
    CHECK (deadline_at > created_at)
);
