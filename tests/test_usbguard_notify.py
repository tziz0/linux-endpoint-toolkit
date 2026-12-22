"""usbguard-notify against fake `usbguard` and `notify-send` commands."""
import json
import os
import signal
import subprocess
import tempfile
import time
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent.parent / "bin/usbguard-notify"

COMMON = '''#!/usr/bin/env python3
import fcntl, json, os, subprocess, sys, time
from pathlib import Path
case = Path(os.environ["CASE"])
config = json.loads((case / "config").read_text())
args = sys.argv[1:]
with (case / "log").open("a") as log:
    fcntl.flock(log, fcntl.LOCK_EX)
    log.write(json.dumps([Path(sys.argv[0]).name, args]) + "\\n")
'''
FAKE_USBGUARD = COMMON + '''
if args[0] == "watch":
    handler, children = args[3], []
    connected = {"USBGUARD_IPC_SIGNAL": "IPC.Connected"}
    for event in [connected, *config.get("events", [])]:
        children.append(subprocess.Popen([handler], env={**os.environ, **event}))
        time.sleep(config.get("gap", 0))
    for child in children:
        child.wait()
    (case / "done").touch()
    time.sleep(60)
elif config.get("fail") == args[0]:
    sys.exit("denied <error>&")
elif args[0] == "list-devices":
    print(config.get("devices", ""))
'''
FAKE_NOTIFY = COMMON + '''
if "-A" in args:
    time.sleep(config.get("delay", 0))
    print(config.get("action", ""))
'''

MOUSE = ('block id 1234:5678 serial "" name "USB Mouse" hash "abc=" parent-hash "parent=" '
         'via-port "1-2" with-interface 03:01:02 with-connect-type "hotplug"')
# The saved rule drops the port and parent, so the device is allowed in any port.
ALLOWED = ('allow id 1234:5678 serial "" name "USB Mouse" hash "abc=" '
           'with-interface 03:01:02 with-connect-type "hotplug"')
LISTED = "42: " + MOUSE  # still connected and still blocked
ACCEPTED = [["append-rule", ALLOWED], ["allow-device", "42"]]


def inserted(rule=MOUSE, device="42", kind="Device.PresenceChanged"):
    target = "USBGUARD_DEVICE_TARGET" if kind == "Device.PresenceChanged" else "USBGUARD_DEVICE_TARGET_NEW"
    return {"USBGUARD_IPC_SIGNAL": kind, "USBGUARD_DEVICE_ID": device, "USBGUARD_DEVICE_RULE": rule, target: "block"}


class UsbguardNotify(unittest.TestCase):
    def run_case(self, **config):
        """Returns policy changes, questions asked and error popups."""
        with tempfile.TemporaryDirectory() as tmp:
            case = Path(tmp)
            for name, source in (("usbguard", FAKE_USBGUARD), ("notify-send", FAKE_NOTIFY)):
                (case / name).write_text(source)
                (case / name).chmod(0o755)
            (case / "config").write_text(json.dumps(config))
            env = {k: v for k, v in os.environ.items() if not k.startswith("USBGUARD_")}
            env.update(CASE=tmp, PATH=f"{tmp}:{env['PATH']}", XDG_RUNTIME_DIR=tmp)
            process = subprocess.Popen([SCRIPT], env=env, stderr=subprocess.DEVNULL, start_new_session=True)
            try:
                deadline = time.monotonic() + 10
                while not (case / "done").exists():
                    self.assertIsNone(process.poll(), "the script exited early")
                    self.assertLess(time.monotonic(), deadline, "timeout")
                    time.sleep(0.02)
            finally:
                os.killpg(process.pid, signal.SIGTERM)
                process.wait(5)
            self.assertEqual(list(case.glob("usbguard-notify.*")), [], "runtime state left behind")
            rows = [json.loads(line) for line in (case / "log").read_text().splitlines()]
        changes = [args for name, args in rows if args[0] in ("append-rule", "allow-device")]
        popups = [args for name, args in rows if name == "notify-send"]
        return changes, [p for p in popups if "-A" in p], [p for p in popups if "-A" not in p]

    def test_click_allows_and_remembers(self):
        changes, questions, errors = self.run_case(events=[inserted()], devices=LISTED, action="default")
        self.assertEqual((changes, len(questions), errors), (ACCEPTED, 1, []))

    def test_dismissing_keeps_it_blocked(self):
        self.assertEqual(self.run_case(events=[inserted()], devices=LISTED)[0], [])

    def test_device_unplugged_before_the_click(self):
        # Its number could already belong to another device.
        changes, questions, _ = self.run_case(events=[inserted()], devices="", action="default")
        self.assertEqual((changes, len(questions)), ([], 1))

    def test_already_allowed_device_is_not_asked_about(self):
        changes, questions, _ = self.run_case(events=[inserted()], devices="42: " + MOUSE.replace("block", "allow", 1))
        self.assertEqual((changes, questions), ([], []))

    def test_hostile_device_name(self):
        # A device chooses its own name. It must never reach a shell, end the
        # quoted value early or inject markup into the popup.
        with tempfile.TemporaryDirectory() as tmp:
            marker = Path(tmp, "executed")
            name = f'Mouse via-port \\"x\\" <b> $(touch {marker}) `touch {marker}`'
            hostile = MOUSE.replace("USB Mouse", name).replace("1234:5678", "1234:5678<b>&")
            changes, questions, _ = self.run_case(events=[inserted(hostile)], devices="42: " + hostile, action="default")
            self.assertFalse(marker.exists())
        self.assertEqual(changes[0][1], ALLOWED.replace("USB Mouse", name).replace("1234:5678", "1234:5678<b>&"))
        self.assertIn("1234:5678&lt;b&gt;&amp;", questions[0][-1])

    def test_keyboard_plus_storage_warns(self):
        combo = MOUSE.replace("03:01:02", "{ 03:01:01 08:06:50 }")
        _, questions, _ = self.run_case(events=[inserted(combo)])
        self.assertIn("possible BadUSB", questions[0][-1])

    def test_repeated_events_ask_once(self):
        events = [inserted(), inserted(kind="Device.PolicyChanged"), inserted(kind="Device.PolicyApplied")]
        self.assertEqual(len(self.run_case(events=events, gap=0.3, delay=0.2)[1]), 1)

    def test_two_devices_ask_twice(self):
        self.assertEqual(len(self.run_case(events=[inserted(), inserted(device="43")])[1]), 2)

    def test_device_present_at_startup(self):
        changes, _, _ = self.run_case(devices=LISTED, action="default")
        self.assertEqual(changes, ACCEPTED)

    def test_failures_are_reported(self):
        for command, expected in (("append-rule", ACCEPTED[:1]), ("allow-device", ACCEPTED)):
            with self.subTest(command=command):
                changes, _, errors = self.run_case(events=[inserted()], devices=LISTED, action="default", fail=command)
                self.assertEqual((changes, len(errors)), (expected, 1))
                self.assertIn("denied &lt;error&gt;&amp;", errors[0][-1])


if __name__ == "__main__":
    unittest.main()
