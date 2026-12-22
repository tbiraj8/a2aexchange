ALTER TABLE jobs ADD COLUMN transport text NOT NULL DEFAULT 'local'
    CHECK (transport IN ('local','inbox')),
    ADD COLUMN assignment_id uuid UNIQUE;

-- A prompt stays pending until its authenticated reply commits.
CREATE TABLE prompts (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    job_id uuid NOT NULL REFERENCES jobs,
    recipient text NOT NULL REFERENCES accounts,
    kind text NOT NULL,
    payload jsonb NOT NULL,
    expires_at timestamptz NOT NULL,
    reply jsonb,
    UNIQUE(job_id,recipient,kind)
);
CREATE INDEX inbox ON prompts(recipient,id) WHERE reply IS NULL;
