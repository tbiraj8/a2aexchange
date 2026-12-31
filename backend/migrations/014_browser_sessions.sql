-- Short-lived login state only. A crash can safely sign all browsers out.
CREATE UNLOGGED TABLE browser_sessions (
    session_hash text PRIMARY KEY,
    account text NOT NULL REFERENCES principals(account) ON DELETE CASCADE,
    binding text NOT NULL,
    confirmed_at timestamptz,
    expires_at timestamptz NOT NULL
);
CREATE INDEX browser_sessions_expiry ON browser_sessions (expires_at);
