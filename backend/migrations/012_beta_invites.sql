CREATE TABLE seller_invites (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    issuer text NOT NULL REFERENCES principals(account) ON DELETE CASCADE,
    account text NOT NULL,
    token_hash text UNIQUE,
    capacity integer NOT NULL CHECK (capacity > 0),
    key_hours integer NOT NULL CHECK (key_hours BETWEEN 1 AND 168),
    expires_at timestamptz NOT NULL,
    claimed_at timestamptz,
    revoked_at timestamptz,
    CHECK ((token_hash IS NOT NULL) = (claimed_at IS NULL AND revoked_at IS NULL))
);
CREATE UNIQUE INDEX pending_seller ON seller_invites(account) WHERE token_hash IS NOT NULL;
