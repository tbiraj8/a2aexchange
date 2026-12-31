#!/bin/sh
set -eu
psql -v ON_ERROR_STOP=1 -U postgres -d exchange <<'SQL'
\getenv secret APP_PASSWORD
SELECT 'CREATE ROLE exchange LOGIN'
WHERE NOT EXISTS (SELECT FROM pg_roles WHERE rolname='exchange') \gexec
ALTER ROLE exchange PASSWORD :'secret';
ALTER DATABASE exchange OWNER TO exchange;
SQL
