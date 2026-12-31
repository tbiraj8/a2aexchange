"""Exercise the installer without opening SSH connections or using AWS."""

import hashlib
import os
from pathlib import Path
import subprocess
import tarfile
import tempfile
import unittest

import yaml

SCRIPT = Path(__file__).resolve().parents[1] / "lab/connect.sh"


class LabConnectTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        root = Path(directory.name)
        self.log = root / "ssh.log"
        self.package = root / "release archive.tar.gz"
        self.remote = root / "exchange"
        self.remote.mkdir()
        with tarfile.open(self.package, "w:gz") as archive:
            archive.add("compose.release.yaml", arcname="compose.yaml")
            image = root / "exchange.tar"
            image.write_bytes(b"test image")
            archive.add(image, arcname="exchange.tar")
        key = root / "tests/fixtures/answers.json"
        key.parent.mkdir(parents=True)
        key.write_bytes(Path("tests/fixtures/answers.json").read_bytes())
        key_hash = hashlib.sha256(key.read_bytes()).hexdigest()
        digest = hashlib.sha256(self.package.read_bytes()).hexdigest()
        Path(str(self.package) + ".sha256").write_text(f"{digest}  a2aexchange.tar.gz\n{key_hash}  tests/fixtures/answers.json\n")
        self.env = {
            "PATH": f"{root}:{os.environ['PATH']}",
            "HOST": "192.0.2.1",
            "SSH_KEY": "unused",
            "LOG": str(self.log),
            "REMOTE": str(self.remote),
            "EXCHANGE_PACKAGE": str(self.package),
        }
        for name, script in {
            "git": "echo source",
            "ssh": r"""
echo "$*" >> "$LOG"
case "$*" in
  *test\ -f\ exchange/.owner-created*) exit 1 ;;
  *"tar -xzf -"*)
    cd "$REMOTE" || exit 1
    command_line="$*"
    args=${command_line#*tar -xzf - }
    tar -xzf - ${args%% &&*} ;;
  *"tar xf -") cd "$REMOTE" && tar xf - ;;
  *tar*) cat >/dev/null ;;
esac
""",
        }.items():
            command = root / name
            command.write_text("#!/bin/sh\n" + script + "\n")
            command.chmod(0o700)

    def connect(self):
        return subprocess.run(
            ["bash", str(SCRIPT)], env=self.env, capture_output=True, text=True
        )

    def test_retry_from_source_uses_sandbox_for_owner_provisioning(self):
        for archive, compose in [(str(self.package), "compose.yaml"), ("", "compose.sandbox.yaml")]:
            self.env["EXCHANGE_PACKAGE"] = archive
            result = self.connect()
            self.assertEqual(result.returncode, 0, result.stderr)
            provision = self.log.read_text().splitlines()[-1]
            self.assertIn(f"docker compose -f {compose} exec -T gateway", provision)

    def test_package_installs_every_compose_fixture(self):
        result = self.connect()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual((self.remote / "exchange.tar").read_bytes(), b"test image")
        compose = (self.remote / "compose.yaml").read_text()
        services = yaml.safe_load(compose)["services"]
        mount, = services["gateway"]["volumes"]
        self.assertTrue(mount["read_only"])
        self.assertFalse(mount["bind"]["create_host_path"])
        self.assertNotIn("volumes", services["worker"])
        source = mount["source"]
        self.assertEqual((self.remote / source).read_bytes(), Path(source).read_bytes())

    def test_corrupt_key_never_reaches_remote_extraction(self):
        (self.package.parent / "tests/fixtures/answers.json").write_bytes(b"changed")
        result = self.connect()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("checksum mismatch", result.stderr)
        self.assertNotIn("tar xf", self.log.read_text())

    def test_corrupt_archive_never_reaches_remote_extraction(self):
        self.package.write_bytes(b"changed")
        result = self.connect()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("checksum mismatch", result.stderr)
        self.assertNotIn("tar -xzf", self.log.read_text())
