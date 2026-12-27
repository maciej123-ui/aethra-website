#!/bin/sh
# Use a private, temporary PostgreSQL cluster on a loopback port for CI.
set -eu
export PATH="$(pg_config --bindir):$PATH"
temp=$(mktemp -d)
export AETHRA_TEST_PORT=$(python3 -c 'import socket; s=socket.socket(); s.bind(("127.0.0.1",0)); print(s.getsockname()[1])')
trap 'pg_ctl -D "$temp/db" -m fast -w stop >/dev/null || true; rm -rf "$temp"' EXIT
initdb --auth=trust --encoding=UTF8 --locale=C -U aethra_ci_owner -D "$temp/db" >/dev/null
pg_ctl -D "$temp/db" -l "$temp/log" -o "-h 127.0.0.1 -k $temp -p $AETHRA_TEST_PORT" -w start
export PGHOST=127.0.0.1 PGPORT="$AETHRA_TEST_PORT" PGUSER=aethra_ci_owner
createdb aethra_ci
psql -d aethra_ci -v ON_ERROR_STOP=1 -c 'CREATE ROLE aethra_runtime LOGIN'
python3 -m unittest tests.test_postgres -v
