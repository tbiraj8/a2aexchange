#!/bin/sh
# Both tools support the same file and -c checksum manifest arguments.
if command -v shasum >/dev/null 2>&1; then
    exec shasum -a 256 "$@"
fi
exec sha256sum "$@"
