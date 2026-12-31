"""Guard the per-function complexity budget without installing Ruff here."""

import json
from pathlib import Path
import unittest
from unittest.mock import patch

import analyze


class ComplexityTests(unittest.TestCase):
    def check(self, path, name, score):
        diagnostic = {
            "filename": str(Path.cwd() / path),
            "message": f"`{name}` is too complex ({score} > 15)",
            "location": {"row": 1},
        }
        with patch("analyze.subprocess.run") as run, patch("analyze.sys.stderr"):
            run.return_value.returncode = 1
            run.return_value.stdout = json.dumps([diagnostic])
            analyze.check_complexity([path])

    def test_reviewed_score_or_lower_passes(self):
        self.check("backend/market.py", "advance", 18)
        self.check("backend/market.py", "advance", 16)

    def test_increase_or_unreviewed_function_fails(self):
        for path, name, score in [
            ("backend/market.py", "advance", 19),
            ("backend/market.py", "other", 16),
            ("other.py", "advance", 16),
        ]:
            with self.subTest(path=path, name=name), self.assertRaises(SystemExit):
                self.check(path, name, score)


if __name__ == "__main__":
    unittest.main()
