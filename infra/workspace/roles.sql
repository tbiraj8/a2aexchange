-- Apply after migrations on both new and existing trial volumes.
\getenv gateway_password GATEWAY_PASSWORD
\getenv worker_password WORKER_PASSWORD
BEGIN;
DO $$
BEGIN
    IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'exchange_gateway') THEN
        CREATE ROLE exchange_gateway LOGIN;
    END IF;
    IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'exchange_worker') THEN
        CREATE ROLE exchange_worker LOGIN;
    END IF;
END $$;
ALTER ROLE exchange_gateway PASSWORD :'gateway_password';
ALTER ROLE exchange_worker PASSWORD :'worker_password';
-- Reset direct grants in this dedicated application schema before reapplying policy.
REVOKE ALL ON SCHEMA public FROM exchange_gateway, exchange_worker;
REVOKE ALL ON ALL TABLES IN SCHEMA public FROM exchange_gateway, exchange_worker;
REVOKE ALL ON ALL SEQUENCES IN SCHEMA public FROM exchange_gateway, exchange_worker;
REVOKE ALL ON ALL FUNCTIONS IN SCHEMA public FROM exchange_gateway, exchange_worker;
REVOKE CREATE ON SCHEMA public FROM PUBLIC;
GRANT USAGE ON SCHEMA public TO exchange_gateway, exchange_worker;
GRANT SELECT ON accounts, invoices, jobs, transfers, events, prompts, principals,
    workspace_controls, system_controls TO exchange_gateway, exchange_worker;
GRANT INSERT ON events, transfers, prompts, audit_events TO exchange_gateway, exchange_worker;
GRANT UPDATE ON jobs, prompts, invoices TO exchange_gateway, exchange_worker;
GRANT UPDATE (credits) ON accounts TO exchange_gateway, exchange_worker;
-- PostgreSQL row locks require UPDATE on at least one column.
GRANT UPDATE (heartbeat) ON principals TO exchange_worker;
GRANT UPDATE (updated_at) ON system_controls TO exchange_worker;
GRANT SELECT ON migrations, audit_events, seller_invites, rate_limits TO exchange_gateway;
GRANT INSERT ON accounts, invoices, jobs, principals, seller_invites, rate_limits,
    workspace_controls TO exchange_gateway;
GRANT UPDATE ON principals, seller_invites, rate_limits, system_controls,
    workspace_controls TO exchange_gateway;
GRANT SELECT, INSERT, DELETE, UPDATE (confirmed_at, expires_at) ON browser_sessions TO exchange_gateway;
COMMIT;
