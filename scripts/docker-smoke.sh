#!/bin/sh
# Disposable database and service. No host ports, persistent volumes or real keys.
set -eu
network="dealpilot-test-$$"
image="dealpilot:local"
docker build -t "$image" .
docker network create --internal "$network" >/dev/null
cleanup() {
    if [ -n "${app:-}" ]; then docker stop "$app" >/dev/null || true; fi
    if [ -n "${db:-}" ]; then docker stop "$db" >/dev/null || true; fi
    docker network rm "$network" >/dev/null
}
trap cleanup EXIT
db=$(docker run --rm -d --network "$network" --network-alias db \
    --tmpfs /var/lib/postgresql/data -e POSTGRES_HOST_AUTH_METHOD=trust postgres:17-alpine)
export DATABASE_URL=postgresql://postgres@db/postgres
wait_for() {
    for attempt in $(seq 1 30); do
        if "$@" >/dev/null 2>&1; then return 0; fi
        sleep 1
    done
    echo "Timed out waiting for $1" >&2
    return 1
}
wait_for docker exec "$db" pg_isready -h 127.0.0.1 -U postgres
docker run --rm --network "$network" -e DATABASE_URL "$image" alembic upgrade head
docker run --rm --network "$network" -e DATABASE_URL "$image" alembic check
app=$(docker run --rm -d --network "$network" -e DATABASE_URL -e DEMO_MODE=true "$image")
wait_for docker exec "$app" python -c 'from urllib.request import urlopen; urlopen("http://localhost:8000/api/ready")'
docker exec -i -w /srv/backend "$app" python - < backend/demo.py
docker stop "$app" >/dev/null
app=$(docker run --rm -d --network "$network" -e DATABASE_URL -e PORT=10000 "$image")
wait_for docker exec "$app" python -c 'from urllib.request import urlopen; urlopen("http://localhost:10000/api/ready")'
docker exec -i "$app" python - <<'PY'
from http.client import HTTPConnection
from pathlib import Path
import os
from app.config import Settings
from sqlalchemy import create_engine, text

assert os.getuid()!=0
assert not Settings().demo_mode
assert not Path("/srv/.env").exists()
http=HTTPConnection("localhost",10000)
http.request("GET","/api/health")
assert http.getresponse().status==200
with create_engine(Settings().postgres_url()).connect() as db:
    assert db.scalar(text("SELECT count(*) FROM dealpilot.deals WHERE state='CONFIRMED'"))==1
print("Restart, persistence, health and port checks passed")
PY
