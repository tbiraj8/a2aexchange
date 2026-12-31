"""Select pull request checks from a NUL-delimited Git path list."""

import os
import sys


DOCKER_BUILD = {".dockerignore", "Dockerfile", "Makefile"}
HOSTED_SITE = {
    "agents/interop/buyer.py",
    "backend/starters/seller.py",
    "backend/starters/seller.ts",
    "LICENSE",
    "evidence/benchmark.json",
    "infra/check.py",
    "infra/release.sh",
    "infra/requirements.txt",
    "infra/requirements.lock",
    "infra/aws.txt",
    "infra/aws.lock",
    "infra/site.guard",
    "infra/site.yaml",
    "infra/test-site.mjs",
    "tests/fixtures/invoices.json",
}
PREVIEW = {"backend/policies.py", "backend/preview.py"}
CHECKS = ("frontend", "infrastructure", "settlement", "agents", "gateway")


def select_checks(paths):
    selected = set()
    for path in paths:
        if path.startswith(".github/"):
            return set(CHECKS)
        frontend = path.startswith("frontend/")
        backend = path.startswith("backend/")
        fixtures = path.startswith("tests/fixtures/")
        docker = path in DOCKER_BUILD
        if frontend or path in HOSTED_SITE or path.startswith("infra/pilot/"):
            selected.add("frontend")
        if path.startswith("infra/") or path in PREVIEW or fixtures:
            selected.add("infrastructure")
        if backend or path == "frontend/gateway-openapi.json" or path.startswith("tests/") or docker or path in {
            "agents/client.py",
            "compose.yaml",
        }:
            selected.add("settlement")
        if backend or path.startswith("agents/") or docker or fixtures or path == "compose.agents.yaml":
            selected.add("agents")
        if frontend or backend or fixtures or docker or path.startswith(("preview/", "infra/workspace/")) or path in {
            "agents/seller.mjs",
            "agents/client.py",
            "agents/Dockerfile",
            "agents/requirements.txt",
            "agents/requirements.lock",
            "compose.preview.yaml",
            "infra/sha256.sh",
            "compose.sandbox.yaml",
            "compose.release.yaml",
            "docs/package.md",
        }:
            selected.add("gateway")
    return selected


if __name__ == "__main__":
    selected = select_checks(map(os.fsdecode, sys.stdin.buffer.read().split(b"\0")))
    for check in CHECKS:
        print(f"{check}={str(check in selected).lower()}")
