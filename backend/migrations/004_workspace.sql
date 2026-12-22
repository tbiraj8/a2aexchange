-- The legacy local demo and the isolated protocol lab keep their existing accounts.
ALTER TABLE jobs ADD COLUMN buyer_account text NOT NULL DEFAULT 'buyer' REFERENCES accounts,
    ADD COLUMN reserved_at timestamptz,
    DROP CONSTRAINT jobs_request_id_key,
    ADD UNIQUE (buyer_account, request_id);
CREATE INDEX buyer_reservations ON jobs(buyer_account,reserved_at) WHERE state IN ('RESERVED','PAID');
CREATE INDEX seller_holds ON jobs(seller) WHERE state='RESERVED';

CREATE TABLE principals (
    account text PRIMARY KEY REFERENCES accounts,
    workspace text NOT NULL,
    role text NOT NULL CHECK (role IN ('owner','buyer','seller')),
    token_hash text UNIQUE NOT NULL,
    expires_at timestamptz NOT NULL,
    revoked boolean NOT NULL DEFAULT false,
    paused boolean NOT NULL DEFAULT false,
    per_job integer NOT NULL CHECK (per_job > 0),
    daily integer NOT NULL CHECK (daily > 0),
    skill text NOT NULL,
    capacity integer NOT NULL CHECK (capacity > 0),
    heartbeat timestamptz,
    quote integer CHECK (quote >= 2),
    eta integer CHECK (eta > 0)
);
CREATE INDEX directory ON principals(workspace,role);
CREATE UNIQUE INDEX one_buyer_wallet ON principals(workspace) WHERE role='buyer';
ALTER TABLE principals ADD COLUMN allowed_sellers text[];
