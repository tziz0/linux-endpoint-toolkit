"""captive with every network command replaced by a stub.

The part under test needs uid 0. Run as root (CI does), or unprivileged through
a user namespace:  unshare -r python3 tests/test_captive.py
"""
import os
import signal
import subprocess
import tempfile
import time
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent.parent / "bin/captive"
STUBS = {
    "ip": 'cat "$CASE/route"',
    "nmcli": 'echo "DHCP4.OPTION[1]:$(cat "$CASE/dhcp")"',
    "resolvectl": 'echo "$*" >>"$CASE/calls"',
    "curl": 'cat "$CASE/http"',
    "sleep": "exec /usr/bin/sleep 0.05",
}
DNS_SET = ["dns wlan0 10.0.0.1 10.0.0.2", "domain wlan0 ~.", "flush-caches"]


@unittest.skipUnless(os.geteuid() == 0, "needs uid 0; see the module docstring")
class Captive(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.case = Path(tmp.name)
        for name, body in STUBS.items():
            stub = self.case / name
            stub.write_text(f"#!/bin/bash\n{body}\n")
            stub.chmod(0o755)
        self.put(route="default via 10.0.0.1 dev wlan0", dhcp="domain_name_servers = 10.0.0.1 10.0.0.2", http="302")
        (self.case / "calls").touch()

    def put(self, **files):
        for name, text in files.items():
            (self.case / name).write_text(text + "\n")

    def calls(self):
        return (self.case / "calls").read_text().splitlines()

    def start(self):
        env = {**os.environ, "CASE": str(self.case), "PATH": f"{self.case}:{os.environ['PATH']}"}
        process = subprocess.Popen([SCRIPT], env=env, text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        self.addCleanup(lambda: process.poll() is None and process.kill())
        return process

    def wait_for_dns(self):
        deadline = time.monotonic() + 5
        while self.calls() != DNS_SET:
            self.assertLess(time.monotonic(), deadline, self.calls())
            time.sleep(0.02)

    def test_reverts_once_online(self):
        process = self.start()
        self.wait_for_dns()
        self.put(http="204")
        self.assertIn("back on the normal DNS", process.communicate(timeout=5)[0])
        self.assertEqual(process.returncode, 0)
        self.assertEqual(self.calls(), [*DNS_SET, "revert wlan0"])

    def test_reverts_when_stopped(self):
        for sig in (signal.SIGTERM, signal.SIGHUP):
            with self.subTest(sig=sig):
                (self.case / "calls").write_text("")
                process = self.start()
                self.wait_for_dns()
                process.send_signal(sig)
                process.communicate(timeout=5)
                self.assertEqual(self.calls()[-1], "revert wlan0")

    def test_reverts_when_the_network_changes(self):
        process = self.start()
        self.wait_for_dns()
        self.put(route="default via 192.0.2.1 dev wlan0")
        self.assertIn("network changed", process.communicate(timeout=5)[0])
        self.assertEqual(self.calls()[-1], "revert wlan0")

    def test_no_dhcp_dns_changes_nothing(self):
        self.put(dhcp="ip_address = 10.0.0.5")
        process = self.start()
        self.assertIn("nothing changed", process.communicate(timeout=5)[0])
        self.assertEqual((process.returncode, self.calls()), (1, []))


if __name__ == "__main__":
    unittest.main()
