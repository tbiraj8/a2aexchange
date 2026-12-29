#!/bin/sh
set -eu
psql -v ON_ERROR_STOP=1 -U postgres -d exchange <<'SQL'
\getenv secret APP_PASSWORD
CREATE ROLE exchange LOGIN PASSWORD :'secret';
ALTER DATABASE exchange OWNER TO exchange;
SQL
