"""Run from the repository root. Reject new or growing complexity exceptions."""

import json
from pathlib import Path
import re
import subprocess
import sys

# Reviewed at 096f151. Keep these bounds local to the named function.
# Protocol checkers follow a single end-to-end exchange.
# The other four functions implement the existing lifecycle and study flows.
BASELINE = {
    ("agents/api_check.py", "check"): 16,
    ("agents/interop/buyer.py", "trade"): 21,
    ("agents/trade_check.py", "check"): 17,
    ("backend/market.py", "advance"): 18,
    ("backend/starters/seller.py", "main"): 17,
    ("backend/validate_providers.py", "evaluate"): 19,
    ("preview/workspace.py", "status"): 18,
}


def check_complexity(paths):
    result = subprocess.run(
        ["ruff", "check", "--select", "C901", "--ignore-noqa", "--output-format=json", "--", *paths],
        capture_output=True, text=True,
    )
    if result.returncode not in (0, 1):
        raise SystemExit(result.stderr)
    failed = False
    for issue in json.loads(result.stdout):
        path = Path(issue["filename"]).relative_to(Path.cwd()).as_posix()
        match = re.fullmatch(r"`(.+)` is too complex \((\d+) > 15\)", issue["message"])
        if match and int(match[2]) <= BASELINE.get((path, match[1]), 15):
            continue
        print(f"{path}:{issue['location']['row']}: {issue['message']}", file=sys.stderr)
        failed = True
    if failed:
        raise SystemExit(1)


def main():
    paths = subprocess.check_output(
        ["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard", "*.py", "*.sh"]
    ).decode().strip("\0").split("\0")
    python = [p for p in paths if p.endswith(".py") and Path(p).is_file()]
    shell = [p for p in paths if p.endswith(".sh") and Path(p).is_file()]
    subprocess.run(["ruff", "check", "--", *python], check=True)
    subprocess.run(["shellcheck", "--severity=warning", "--", *shell], check=True)
    check_complexity([p for p in python if "tests" not in Path(p).parts
                      and not Path(p).name.startswith("test_")])


if __name__ == "__main__":
    main()
