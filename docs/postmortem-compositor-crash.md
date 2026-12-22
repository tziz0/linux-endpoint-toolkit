# Postmortem: a compositor that crashed on every exit

**Software:** gamescope, a compositor that runs one full-screen app inside its own
nested Wayland session<br>
**Impact:** a core dump on every exit, and 30 to 158 seconds to close an app<br>
**Result:** about 1.1 seconds to close, with no core dump in the tests after the fix

There were two separate crashes and one unrelated delay.

## Bug 1: SIGABRT on every exit

**Evidence.** `coredumpctl` had a SIGABRT for each exit. The backtrace ended in
Xlib's I/O error handler, called from `XCloseDisplay`, called from the destructor
of a static object in a Vulkan layer.

**Cause.** An order-of-shutdown problem:

1. The compositor stopped its nested X server.
2. The process then ran its static destructors.
3. One of them closed a connection to that X server, which was already gone.
4. Xlib treats a lost connection as fatal, and its handler called `abort()`.

**Fix.** Upstream had already fixed it. The change first shipped in 3.16.29 and I
was on 3.16.25, so I upgraded to 3.16.30. No local patch.

## Bug 2: SIGSEGV during teardown

**Evidence.** The abort was gone, but closing the window while the app was still
running still gave a SIGSEGV in the compositor's SDL backend thread. A plain SIGTERM
to the compositor did the same. It also happened once after the app had exited
normally, so it was a race and not tied to one way of closing.

**Cause (inferred).** The disassembly at the crash address loads a global pointer and
makes a virtual call through it. The likely explanation is that shutdown had already
cleared that pointer while window events were still arriving. There were no debug
symbols for this build, and no upstream fix at the time, so I could not confirm it.

**Workaround.** Never let that teardown run. Ask the app's own processes to stop with
SIGTERM, use SIGKILL after 5 seconds, and once the app has gone, kill the compositor
directly. By then it holds nothing worth saving.

## Why closing was slow

A separate problem in the same place. One background helper of the app never exited
and ignored SIGTERM. The compositor waited for it, until a watchdog that ran every 40
seconds ended both. Killing the compositor as soon as the app is gone removes that
wait.

## Checking it

| Path | Before | After both changes |
|---|---|---|
| App exits by itself | SIGABRT, 90 to 158 s in tests | about 1.1 s, no core dump |
| Window closed while the app runs | SIGSEGV | about 1.1 s, no core dump |

This was one app and a handful of closes on one laptop. It shows that these crashes
stopped, not that the compositor cannot crash. A later release, 3.17.0, brought a
different crash in another component, which needed its own fix.

## What I took from it

- **Read the core dump before changing settings.** The backtrace named the library
  and the call.
- **Look upstream first.** The first fix was an upgrade.
- **Test every way of closing, not just the one that was reported.** That is how the
  second bug turned out to be a general race.
- **Say what is confirmed, what is inferred, and what is only a workaround.**
