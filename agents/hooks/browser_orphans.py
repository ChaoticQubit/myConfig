"""SessionStart hook: end test browsers that a dead Playwright helper left running.

A browser is ended only when all of this is true: Playwright started it with a
throwaway profile, it has no window, it is steered through a pipe, and its
parent process is gone, so nothing can use it again. Prints nothing, exits 0.
"""
import os
import signal
import subprocess

MARKS = ("/playwright_chromiumdev_profile-", " --headless", " --remote-debugging-pipe")


def processes():
    """Return one line for each process: its id, the id of its parent, its command."""
    listed = subprocess.run(["/bin/ps", "-axww", "-o", "pid=,ppid=,command="], capture_output=True, text=True, timeout=5)
    return listed.stdout.splitlines()


def orphans(lines):
    """Return the ids of the test browsers whose parent is gone."""
    found = []
    for line in lines:
        parts = line.split(None, 2)
        if len(parts) == 3 and parts[1] == "1" and all(mark in parts[2] for mark in MARKS):
            found.append(int(parts[0]))
    return found


def end(pids):
    """Ask each browser to stop. It takes its own child processes with it."""
    for pid in pids:
        assert pid > 1
        try:
            os.kill(pid, signal.SIGTERM)
        except (ProcessLookupError, PermissionError):
            pass


if __name__ == "__main__":
    try:
        end(orphans(processes()))
    except (OSError, subprocess.SubprocessError):
        pass
