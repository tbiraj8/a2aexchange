"""Validate the manual release path without touching AWS or building the UI."""

import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest

from cfnlint.decode import decode


class ReleaseTests(unittest.TestCase):
    def test_upload_invalidates_mutable_objects_after_index_and_waits(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            for name in ("npm", "node", "python3", "cfn-lint", "cfn-guard", "aws"):
                tool = root / name
                tool.write_text("""#!/bin/sh
case "$*" in
  *describe-stacks*DistributionId*) echo "$DIST_ID" ;;
  *describe-stacks*Bucket*) echo a2aexchange-site-site-test ;;
  *create-invalidation*) echo ITEST ;;
esac
echo "$*" >> "$LOG"
""")
                tool.chmod(0o700)
            log = root / "log"
            # Exclude real deployment tools even if a stub becomes non-executable.
            for command in ("dirname", "sh"):
                (root / command).symlink_to(shutil.which(command))
            env = dict(os.environ, LOG=str(log), PATH=folder, DIST_ID="ETEST")
            for bad in ("", "E", "ETEST\nINVALID", "E/123", "None"):
                rejected = subprocess.run(["sh", "infra/release.sh", "upload"],
                                          env={**env, "DIST_ID": bad}, capture_output=True)
                self.assertNotEqual(rejected.returncode, 0)
                self.assertNotIn("s3 cp", log.read_text())
            subprocess.run(["sh", "infra/release.sh", "upload"], env=env, check=True)
            calls = log.read_text().splitlines()
            uploads = [line.split()[3].split("/", 3)[3] for line in calls if line.startswith("s3 cp ")]
            self.assertEqual(uploads[-1], "index.html")
            self.assertIn("favicon.ico", uploads)
            self.assertTrue(calls[-2].startswith("cloudfront create-invalidation --distribution-id ETEST "))
            paths = calls[-2].split("--paths ")[1].split(" --query")[0].split()
            self.assertCountEqual(paths, ["/", *("/" + key for key in uploads if key != "assets/")])
            self.assertEqual(calls[-1], "cloudfront wait invalidation-completed --distribution-id ETEST --id ITEST")

    def test_workspace_budget_requires_one_contact_and_warns_before_overrun(self):
        template, errors = decode("infra/workspace/stack.yaml")
        self.assertFalse(errors)
        email = template["Parameters"]["BillingEmail"]
        self.assertNotIn("Default", email)
        pattern = re.compile(email["AllowedPattern"])
        self.assertTrue(pattern.fullmatch("ops@example.org"))
        for bad in ("", "a@b@c", "a@b@c.org", "a@b..org", "a@-b.org", "two users@example.org"):
            self.assertFalse(pattern.fullmatch(bad))
        budget = template["Resources"]["LightsailBudget"]
        self.assertNotIn("Condition", budget)
        alerts = budget["Properties"]["NotificationsWithSubscribers"]
        self.assertCountEqual(
            [(item["Notification"]["NotificationType"], item["Notification"]["Threshold"]) for item in alerts],
            [("ACTUAL", 80), ("ACTUAL", 100), ("FORECASTED", 100)],
        )
