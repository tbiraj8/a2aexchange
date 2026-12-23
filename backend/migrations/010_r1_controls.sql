-- R1 controls: expanded roles, append-only audit trail, safety switches, rate limits.
ALTER TABLE principals DROP CONSTRAINT IF EXISTS principals_role_check;
ALTER TABLE principals
    ADD CONSTRAINT principals_role_check
    CHECK (role IN ('owner', 'buyer', 'seller', 'auditor', 'operator'));

CREATE TABLE audit_events (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    at timestamptz NOT NULL DEFAULT clock_timestamp(),
    actor text NOT NULL,
    workspace text,
    action text NOT NULL,
    target text,
    before_state jsonb,
    after_state jsonb,
    reason text,
    correlation_id text
);
CREATE INDEX audit_workspace ON audit_events (workspace, id DESC);
CREATE INDEX audit_time ON audit_events (at DESC, id DESC);

CREATE OR REPLACE FUNCTION reject_audit_mutation() RETURNS trigger AS $$
BEGIN
    RAISE EXCEPTION 'audit_events is append-only';
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER audit_events_immutable
    BEFORE UPDATE OR DELETE ON audit_events
    FOR EACH ROW EXECUTE FUNCTION reject_audit_mutation();

CREATE TABLE system_controls (
    id integer PRIMARY KEY CHECK (id = 1),
    awards_paused boolean NOT NULL DEFAULT false,
    paused_reason text,
    updated_by text,
    updated_at timestamptz NOT NULL DEFAULT clock_timestamp()
);
INSERT INTO system_controls (id, awards_paused) VALUES (1, false)
    ON CONFLICT (id) DO NOTHING;

CREATE TABLE workspace_controls (
    workspace text PRIMARY KEY,
    suspended boolean NOT NULL DEFAULT false,
    reason text,
    updated_by text,
    updated_at timestamptz NOT NULL DEFAULT clock_timestamp()
);

CREATE TABLE rate_limits (
    account text NOT NULL,
    bucket text NOT NULL,
    window_start timestamptz NOT NULL,
    count integer NOT NULL CHECK (count > 0),
    PRIMARY KEY (account, bucket)
);

CREATE INDEX transfers_source ON transfers (source);
CREATE INDEX transfers_destination ON transfers (destination);
