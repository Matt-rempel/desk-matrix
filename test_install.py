"""The installer must not follow links placed in the service account's folder."""
import os
from pathlib import Path
import re
import subprocess
import tempfile
import unittest

INSTALLER = (Path(__file__).parent / "install.sh").read_text()
HELPERS = re.search(r"^as_service\(\) \{.*?^sudo -v$", INSTALLER, re.S | re.M)[0].removesuffix("sudo -v")
STATE_STEPS = re.search(r"^printf '%s\\n' \"\$dns_name\" \| write_state_file.*?^fi\n(?=sudo -u flightboard test)",
                        INSTALLER, re.S | re.M)[0]


class StateFileTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)
        self.state = self.root / "state"
        self.state.mkdir()
        (self.root / "bin").mkdir()
        # Run everything as the current user, and record ownership changes.
        for name, body in (("sudo", 'if [ "$1" = -u ]; then shift 2; fi\nexec "$@"\n'),
                           ("chown", f'echo "$@" >> "{self.root}/chown.log"\n')):
            path = self.root / "bin" / name
            path.write_text("#!/bin/sh\n" + body)
            path.chmod(0o755)

    def install(self):
        env = {**os.environ, "PATH": f"{self.root / 'bin'}:{os.environ['PATH']}"}
        script = f'set -eu\nSTATE_DIR="{self.state}"\ndns_name=pi.example.ts.net\n{HELPERS}\n{STATE_STEPS}'
        subprocess.run(["sh", "-c", script], check=True, env=env)

    def test_fresh_install_writes_private_key_and_host(self):
        self.install()
        self.assertRegex((self.state / "web-token").read_text(), r"\A[0-9a-f]{64}\n\Z")
        self.assertEqual((self.state / "web-token").stat().st_mode & 0o777, 0o600)
        self.assertEqual((self.state / "public-host").read_text(), "pi.example.ts.net\n")
        self.assertEqual(sorted(p.name for p in self.state.iterdir()), ["public-host", "web-token"])

    def test_reinstall_keeps_the_pairing_key(self):
        (self.state / "web-token").write_text("a" * 64 + "\n")
        self.install()
        self.assertEqual((self.state / "web-token").read_text(), "a" * 64 + "\n")

    def test_links_are_replaced_and_their_targets_untouched(self):
        target = self.root / "root-file"
        target.write_text("private\n")
        target.chmod(0o640)
        for name in ("web-token", "public-host"):
            (self.state / name).symlink_to(target)
        self.install()
        self.assertEqual(target.read_text(), "private\n")
        self.assertEqual(target.stat().st_mode & 0o777, 0o640)
        for name in ("web-token", "public-host"):
            self.assertFalse((self.state / name).is_symlink())
        self.assertTrue((self.root / "chown.log").read_text().startswith("-h "))


if __name__ == "__main__":
    unittest.main()
