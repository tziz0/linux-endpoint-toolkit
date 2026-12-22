# Linux endpoint toolkit

[![CI](https://github.com/tziz0/linux-endpoint-toolkit/actions/workflows/ci.yml/badge.svg)](https://github.com/tziz0/linux-endpoint-toolkit/actions/workflows/ci.yml)

Three small Bash tools for problems I had on my own Linux laptop, and a write-up
of a crash I traced to its cause.

| Tool | Problem it solves |
|---|---|
| [`usbguard-notify`](bin/usbguard-notify) | USBGuard blocks new USB devices silently, so a blocked mouse looks broken |
| [`captive`](bin/captive) | Hotel and café Wi-Fi login pages never load when DNS is encrypted |
| [`timeback`](bin/timeback) | Getting one file back from a snapshot means digging through numbered folders |

**Write-up:** [a compositor that crashed on every exit](docs/postmortem-compositor-crash.md)

## `usbguard-notify`

A systemd user service that shows a popup for each device
[USBGuard](https://usbguard.github.io/) blocks. A click allows the device for
good; ignoring the popup leaves it blocked.

- A device chooses its own name, so the name is treated as hostile input. It is
  parsed without being evaluated and escaped before it is shown.
- A device that says it is a keyboard *and* something else gets a warning, since
  that is how a BadUSB stick looks.
- Before saving a rule it checks that the same device is still connected and
  blocked. USBGuard reuses device numbers.

```bash
install -Dm755 bin/usbguard-notify ~/.local/bin/usbguard-notify
install -Dm644 systemd/usbguard-notify.service ~/.config/systemd/user/usbguard-notify.service
systemctl --user enable --now usbguard-notify
```

Needs USBGuard running, permission for your user to manage it
(`usbguard add-user`), and a notification daemon.

## `captive`

Gives the Wi-Fi link the network's own DNS server, opens a page for the login
screen to intercept, and puts the normal DNS back when the internet answers, the
network changes, the terminal closes, or five minutes pass. Nothing is written to
disk, so a reboot also clears it. DNS is not encrypted or filtered while it runs.

Needs NetworkManager and systemd-resolved. **Tested only against simulated
networks so far, not on a real login page.**

## `timeback`

```console
$ timeback ~/notes.txt
   412  2026-05-02 14:00  1840 bytes, differs
   411  2026-05-02 13:00  1712 bytes, differs
$ timeback ~/notes.txt 411
restored /home/user/notes.txt.timeback-411
```

Reads [snapper](http://snapper.io/) snapshots of `/home`. It never overwrites: a
file that still exists gets the old version next to it.

## Tests

```bash
python3 tests/test_timeback.py
python3 tests/test_usbguard_notify.py
unshare -r python3 tests/test_captive.py    # needs uid 0, real or in a namespace
```

The tests replace `usbguard`, `resolvectl`, `nmcli` and the rest with fakes, so
they change nothing on the machine. CI also runs ShellCheck and a secret scan.

---

Taken from my own machine, with settings specific to it removed. Built with the
help of AI coding assistants. MIT license.
