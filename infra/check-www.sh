#!/bin/sh
# Check production DNS, TLS, the exact redirect destination and the final page.
set -eu
for route in '/' '/developers?tag=one&tag=two&source=a%20b'; do
    expected="https://a2aexchange.net$route"
    redirect=$(curl --silent --show-error --max-time 15 --output /dev/null \
        --write-out '%{http_code} %{redirect_url}' "https://www.a2aexchange.net$route")
    if [ "$redirect" != "301 $expected" ]; then
        echo "Unexpected HTTPS redirect for $route: $redirect" >&2
        exit 1
    fi
    result=$(curl --silent --show-error --location --max-redirs 2 --max-time 20 \
        --proto-redir '=https' --output /dev/null --write-out '%{http_code} %{url_effective}' \
        "http://www.a2aexchange.net$route")
    if [ "$result" != "200 $expected" ]; then
        echo "Unexpected HTTP redirect chain for $route: $result" >&2
        exit 1
    fi
    echo "$result"
done
