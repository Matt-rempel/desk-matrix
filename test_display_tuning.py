"""display-tuning.sh against a throwaway boot partition and /etc; nothing here needs a Pi."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

SCRIPT = Path(__file__).with_name("display-tuning.sh")
CMDLINE = "console=serial0,115200 console=tty1 root=PARTUUID=abcd-02 rootfstype=ext4 fsck.repair=yes rootwait\n"
CORE_ARGS = "isolcpus=domain,managed_irq,3 nohz_full=3 rcu_nocbs=3 irqaffinity=0,1,2"
OVERRIDE = ("[Service]\nExecStart=\nExecStart=/opt/flightboard/.venv/bin/python /opt/flightboard/flightboard.py "
            "--panel-scale 2 --mapping adafruit-hat --software-pulse --gpio-slowdown 2\n")


class DisplayTuningTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.boot = self.root / "boot"
        self.etc = self.root / "etc"
        self.override = self.etc / "systemd/system/flightboard.service.d/override.conf"
        self.override.parent.mkdir(parents=True)
        self.boot.mkdir()
        (self.boot / "cmdline.txt").write_text(CMDLINE)
        (self.boot / "config.txt").write_text("# comment\ndtparam=audio=on\ncamera_auto_detect=1\n")
        self.override.write_text(OVERRIDE)
        (self.root / "isolated").write_text("\n")
        (self.root / "modules").write_text("snd_bcm2835 24576 0 - Live 0x0\n")

    def run_script(self, *args, cores="4"):
        env = {**os.environ, "DESK_MATRIX_BOOT_DIR": str(self.boot), "DESK_MATRIX_ETC_DIR": str(self.etc),
               "DESK_MATRIX_ISOLATED_FILE": str(self.root / "isolated"),
               "DESK_MATRIX_MODULES_FILE": str(self.root / "modules"),
               "DESK_MATRIX_SUDO": "", "DESK_MATRIX_SYSTEMCTL": "", "DESK_MATRIX_CORES": cores}
        return subprocess.run(["sh", str(SCRIPT), *args], env=env, capture_output=True, text=True)

    def cmdline(self):
        return (self.boot / "cmdline.txt").read_text()

    def test_reserve_core_appends_once_on_one_line_and_release_restores(self):
        self.assertEqual(self.run_script("reserve-core").returncode, 0)
        self.assertEqual(self.cmdline(), CMDLINE.rstrip("\n") + " " + CORE_ARGS + "\n")
        again = self.run_script("reserve-core")
        self.assertIn("already reserved", again.stdout)
        self.assertEqual(self.cmdline().count("isolcpus="), 1)
        self.assertEqual((self.boot / "cmdline.txt.desk-matrix.bak").read_text(), CMDLINE)
        self.assertIn("after a reboot", self.run_script("status").stdout)
        self.assertEqual(self.run_script("release-core").returncode, 0)
        self.assertEqual(self.cmdline(), CMDLINE)

    def test_reserve_core_replaces_an_older_isolcpus_setting(self):
        (self.boot / "cmdline.txt").write_text(CMDLINE.rstrip("\n") + " isolcpus=3\n")
        self.assertEqual(self.run_script("reserve-core").returncode, 0)
        self.assertEqual(self.cmdline(), CMDLINE.rstrip("\n") + " " + CORE_ARGS + "\n")

    def test_reserve_core_refuses_small_pis_and_missing_boot_files(self):
        result = self.run_script("reserve-core", cores="1")
        self.assertEqual(result.returncode, 1)
        self.assertEqual(self.cmdline(), CMDLINE)
        (self.boot / "cmdline.txt").unlink()
        self.assertEqual(self.run_script("reserve-core").returncode, 1)

    def test_hardware_pulse_requires_confirming_the_jumper(self):
        result = self.run_script("hardware-pulse")
        self.assertEqual(result.returncode, 2)
        self.assertIn("GPIO4 and GPIO18", result.stderr)
        self.assertEqual(self.override.read_text(), OVERRIDE)
        self.assertIn("dtparam=audio=on", (self.boot / "config.txt").read_text())

    def test_hardware_pulse_switches_mapping_and_audio_then_software_pulse_reverts(self):
        self.assertEqual(self.run_script("hardware-pulse", "--jumper-soldered").returncode, 0)
        override = self.override.read_text()
        self.assertIn("--mapping adafruit-hat-pwm --gpio-slowdown 2\n", override)
        self.assertNotIn("--software-pulse", override)
        self.assertEqual(override.count("ExecStart="), 2)
        config = (self.boot / "config.txt").read_text().splitlines()
        self.assertIn("#dtparam=audio=on", config)
        self.assertIn("dtparam=audio=off", config)
        self.assertIn("camera_auto_detect=1", config)
        self.assertEqual((self.etc / "modprobe.d/desk-matrix-audio.conf").read_text(), "blacklist snd_bcm2835\n")
        self.assertIn("still loaded", self.run_script("status").stdout)
        (self.root / "modules").write_text("")
        self.assertIn("Pulse timing: hardware", self.run_script("status").stdout)
        self.assertEqual(self.run_script("hardware-pulse", "--jumper-soldered").returncode, 0)
        self.assertEqual(self.override.read_text(), override)
        self.assertEqual((self.boot / "config.txt").read_text().count("dtparam=audio=off"), 1)

        self.assertEqual(self.run_script("software-pulse").returncode, 0)
        self.assertEqual(self.override.read_text(), OVERRIDE.replace(
            "--mapping adafruit-hat --software-pulse --gpio-slowdown 2", "--mapping adafruit-hat --gpio-slowdown 2 --software-pulse"))

    def test_pulse_changes_refuse_without_a_bonnet_override(self):
        self.override.write_text("[Service]\nExecStart=\nExecStart=/x/python /x/flightboard.py --mapping regular\n")
        self.assertEqual(self.run_script("hardware-pulse", "--jumper-soldered").returncode, 1)
        self.override.unlink()
        result = self.run_script("hardware-pulse", "--jumper-soldered")
        self.assertEqual(result.returncode, 1)
        self.assertIn("dtparam=audio=on", (self.boot / "config.txt").read_text())
        self.assertIn("shared with Linux", self.run_script("status").stdout)

    def test_status_reports_a_reserved_core_and_unknown_commands_fail(self):
        (self.root / "isolated").write_text("3\n")
        self.assertIn("reserved for the display", self.run_script("status").stdout)
        self.assertEqual(self.run_script("reboot").returncode, 2)
        self.assertEqual(self.run_script().returncode, 2)


if __name__ == "__main__":
    unittest.main()
