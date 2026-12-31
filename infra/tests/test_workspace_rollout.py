import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from infra.workspace.admin_smoke import check


class WorkspaceRolloutTest(unittest.TestCase):
    def test_failed_verification_removes_partial_and_preserves_previous_dump(self):
        source = Path("infra/workspace/backup.sh").read_text()
        with tempfile.TemporaryDirectory() as folder:
            script = source.replace("/var/backups/a2a", folder).replace(
                "/home/ubuntu/exchange", folder
            ).replace("/usr/local/sbin/a2a-alert backup", "echo backup-alert").replace(
                "/usr/local/sbin/a2a-verify-restore", "false"
            ).replace("docker compose exec -T db pg_dump -U postgres -Fc --exclude-table-data=public.browser_sessions exchange", "echo partial")
            script = script.replace("$(date -u +%F)", "2026-12-30")
            previous = Path(folder) / "exchange-2026-12-30.dump"
            previous.write_text("verified")
            result = subprocess.run(["bash", "-c", script], capture_output=True, text=True)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("backup-alert", result.stdout)
            self.assertEqual(list(Path(folder).iterdir()), [previous])
            self.assertEqual(previous.read_text(), "verified")

    @patch("infra.workspace.admin_smoke.subprocess.run")
    def test_smoke_rejects_wrong_role_bad_ledger_and_failed_auth(self, run):
        run.return_value.returncode = 0
        run.return_value.stdout = '{"role":"buyer"}'
        with self.assertRaises(SystemExit):
            check("owner", "operations", "test-key", "test-proof")
        run.return_value.stdout = '{"ok":false}'
        with self.assertRaises(SystemExit):
            check("operator", "operator/reconciliation", "test-key", "test-proof")
        run.return_value.stdout = '{"ok":true}'
        check("operator", "operator/reconciliation", "test-key", "test-proof")
        self.assertNotIn("test-proof", str(run.call_args.args))
        self.assertNotIn("test-key", str(run.call_args.args))
        run.return_value.returncode = 22
        with self.assertRaises(SystemExit):
            check("operator", "operator/reconciliation", "test-key", "test-proof")
