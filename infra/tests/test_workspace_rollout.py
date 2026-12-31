import os
import pty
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


class RolloutTests(unittest.TestCase):
    def run_rollout(self, *, email="", active="", existing=False):
        with tempfile.TemporaryDirectory() as home:
            root = Path(home) / "exchange"
            (root / "preview").mkdir(parents=True)
            for file in ("init.sh", "roles.sql", "nginx.conf", "preview/workspace.py", ".env.cognito"):
                (root / file).touch()
            (root / ".env").write_text("GATEWAY_PASSWORD=test\nWORKER_PASSWORD=test\n")
            script = Path(__file__).resolve().parents[1] / "workspace/start.sh"
            shell = """
            sudo() {
                echo "$*" >> "$HOME/commands"
                case "$*" in
                    'test -f '*) test "$EXISTING" = yes ;;
                    'docker compose exec -T gateway python - setup buyer') echo "$ACTIVE" ;;
                    'tee '*) cat >/dev/null ;;
                esac
            }
            source "$1"
            """
            master, terminal = pty.openpty()
            try:
                run = subprocess.run(
                    ["bash", "-c", shell, "rollout", str(script)], stdin=terminal,
                    env=dict(HOME=home, PATH="/usr/bin:/bin", ACME_EMAIL=email,
                             ACTIVE=active, EXISTING="yes" if existing else "no"),
                    capture_output=True, text=True, timeout=10,
                )
            finally:
                os.close(master)
                os.close(terminal)
            return run, (Path(home) / "commands").read_text()

    def test_first_issuance_requires_email_before_proxy_changes(self):
        run, commands = self.run_rollout()
        self.assertNotEqual(run.returncode, 0)
        self.assertIn("ACME_EMAIL", run.stderr)
        self.assertNotIn("tee ", commands)
        self.assertNotIn("certbot certonly", commands)

    def test_only_current_sellers_start(self):
        run, commands = self.run_rollout(email="ops@example.org", active="node")
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertIn("--email ops@example.org", commands)
        self.assertIn("compose stop python", commands)
        self.assertIn("compose up -d --no-deps --wait node", commands)
        self.assertNotIn("--wait python", commands)

    def test_existing_certificate_and_no_sellers(self):
        run, commands = self.run_rollout(existing=True)
        self.assertEqual(run.returncode, 0, run.stderr)
        self.assertNotIn("certbot certonly", commands)
        self.assertIn("compose stop python", commands)
        self.assertIn("compose stop node", commands)
