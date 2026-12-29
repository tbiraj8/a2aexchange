#!/bin/sh
# Generate the public schema in the pinned runtime without opening a database.
set -eu
cd "$(dirname "$0")/.."
image=$(docker build -q .)
docker run --rm --network none "$image" python -c '
from backend.gateway import app
import json
schema = dict(app.openapi(), servers=[{"url": "http://127.0.0.1:5180/api"}])
print(json.dumps(schema, sort_keys=True, separators=(",", ":")))
'
