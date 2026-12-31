-- Existing sessions keep their original five-minute deadline. Without a
-- verified authentication time they cannot renew or authorize admin writes.
ALTER TABLE browser_sessions ADD COLUMN authenticated_at timestamptz;
