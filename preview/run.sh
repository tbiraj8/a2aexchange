#!/bin/sh
set -eu
cd "$(dirname "$0")/.."
project=a2a-preview
export EXCHANGE_PORT=${EXCHANGE_PORT:-5180}

compose() {
    docker compose -p "$project" -f compose.sandbox.yaml -f compose.preview.yaml "$@"
}

workspace() {
    compose exec -T gateway python - "$1" "${KEY:-buyer}" < preview/workspace.py
}

dashboard() {
    echo "Dashboard http://127.0.0.1:$EXCHANGE_PORT/"
}

start() {
    compose up -d --build --wait gateway worker
    active=$(workspace "$1")
    for seller in python node; do
        if ! echo "$active" | grep -qx "$seller"; then
            compose stop "$seller"
        fi
    done
    if [ -n "$active" ]; then
        # Only fixed service names are emitted by the workspace helper.
        compose up -d --build --no-deps --wait $active
    fi
    dashboard
    workspace wait || return 1
    echo "Copy the buyer key privately with make preview-key | pbcopy (macOS) or make preview-key | wl-copy (Wayland)."
    echo "Select Buyer, connect and post demo-01 with 10 credits and 30 seconds."
}

check() {
    compose exec -T gateway python - "$1" < preview/check.py
}

test_preview() {
    started=$(date +%s)
    export PREVIEW_WRONG_TOTAL=0
    start setup
    test "$(workspace active | sort)" = "$(printf 'node\npython')"
    check PAID
    elapsed=$(( $(date +%s) - started ))
    echo "First verified payment in ${elapsed}s"
    test "$elapsed" -lt 300
    PREVIEW_WRONG_TOTAL=1 compose up -d --no-deps --wait python
    check REFUNDED
    check restrict
    # Paused Python still runs. Revoked Node must be excluded without setup.
    test "$(workspace active)" = python
    start setup
    check restart
    compose down
    start setup
    check restart
    if KEY=Node workspace key >/dev/null 2>&1; then
        echo "Revoked key was accessible" >&2
        exit 1
    fi
    compose exec -T db psql -U postgres -d exchange -v ON_ERROR_STOP=1 -c \
        "UPDATE principals SET expires_at=clock_timestamp() WHERE account='preview:buyer'"
    compose down
    if output=$(start setup 2>&1); then
        echo "Restart accepted an expired buyer key" >&2
        exit 1
    fi
    echo "$output" | grep -F 'buyer: expired (run make preview-renew KEY=buyer)'
    if echo "$output" | grep -Eq 'Copy the buyer key|Select Buyer'; then
        echo "Restart suggested trading with an expired key" >&2
        exit 1
    fi
    KEY=buyer start renew
    check restart
}

case "$1" in
    preview) start setup ;;
    preview-status)
        compose ps -a
        running=$(compose ps --status running --services)
        if echo "$running" | grep -qx gateway; then
            dashboard
            workspace status
        else
            echo "Gateway stopped. Run make preview."
        fi ;;
    preview-stop) compose down ;;
    preview-key)
        if [ -t 1 ]; then
            echo "Pipe the key to a clipboard tool or redirect to a private file." >&2
            exit 1
        fi
        workspace key ;;
    preview-renew)
        : "${KEY:?Specify KEY=buyer, owner, Python or Node}"
        case "$KEY" in
            Python) compose stop python ;;
            Node) compose stop node ;;
        esac
        start renew ;;
    preview-test)
        project=a2a-preview-test-$$
        export EXCHANGE_PORT=${PREVIEW_TEST_PORT:-5185}
        trap 'compose down -v' EXIT
        test_preview ;;
    *) exit 2 ;;
esac
