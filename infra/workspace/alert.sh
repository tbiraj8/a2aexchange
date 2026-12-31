#!/bin/bash
# Root-owned curl configuration supplies the HTTPS endpoint and optional credentials.
set -eu
case "${1:-}" in
    health|backup) event=$1 ;;
    *) exit 2 ;;
esac
logger -p daemon.err -t a2a-workspace "Workspace $event failed"
config=/etc/a2a/alerts.curl
if [ -f "$config" ]; then
    curl -q --config "$config" --proto '=https' --max-time 10 --silent --fail \
        --output /dev/null --json "{\"event\":\"workspace.$event.failed\"}" ||
        logger -p daemon.err -t a2a-workspace "Workspace notification failed"
fi
