"""Tests for browser_orphans.py: the choice on made-up process lists, the ending on real processes."""
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

HERE = Path(__file__).parent
sys.path.insert(0, str(HERE))
import browser_orphans

CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
PROFILE = "--user-data-dir=/var/folders/x/T/playwright_chromiumdev_profile-Ab12"


def line(pid, ppid, command):
    return "%5d %5d %s" % (pid, ppid, command)


class Choice(unittest.TestCase):
    def test_a_test_browser_without_a_parent_is_an_orphan(self):
        rows = [line(10, 1, CHROME + " --headless " + PROFILE + " --remote-debugging-pipe")]
        self.assertEqual(browser_orphans.orphans(rows), [10])

    def test_a_browser_whose_helper_lives_is_kept(self):
        rows = [line(9, 1, "node playwright-mcp"), line(10, 9, CHROME + " --headless " + PROFILE + " --remote-debugging-pipe")]
        self.assertEqual(browser_orphans.orphans(rows), [])

    def test_the_browser_of_the_owner_is_kept(self):
        rows = [
            line(10, 1, CHROME),
            line(11, 1, CHROME + " --user-data-dir=/Users/me/profile --remote-debugging-port=9222"),
            line(12, 1, CHROME + " " + PROFILE),
            line(13, 1, "vim notes about --remote-debugging-pipe " + PROFILE),
        ]
        self.assertEqual(browser_orphans.orphans(rows), [])

    def test_lines_that_are_not_processes_are_skipped(self):
        self.assertEqual(browser_orphans.orphans(["", "PID PPID COMMAND", "7 1"]), [])


class Ending(unittest.TestCase):
    def test_ends_the_orphan_and_nothing_else(self):
        with tempfile.TemporaryDirectory() as folder:
            fake = Path(folder) / "Google Chrome"
            fake.write_text("#!/bin/sh\nwhile :; do sleep 1; done\n")
            fake.chmod(0o755)
            wanted = ["--headless", "--user-data-dir=%s/playwright_chromiumdev_profile-T" % folder, "--remote-debugging-pipe"]
            launch = "import subprocess,sys; print(subprocess.Popen(sys.argv[1:], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True).pid)"
            orphan = int(subprocess.check_output([sys.executable, "-c", launch, str(fake), *wanted]))
            child = subprocess.Popen([str(fake), *wanted])
            try:
                time.sleep(0.5)
                found = browser_orphans.orphans(browser_orphans.processes())
                self.assertIn(orphan, found)
                self.assertNotIn(child.pid, found)
                browser_orphans.end([orphan])
                time.sleep(0.5)
                self.assertRaises(ProcessLookupError, os.kill, orphan, 0)
                self.assertIsNone(child.poll())
            finally:
                child.kill()
                child.wait()
                try:
                    os.kill(orphan, 9)
                except ProcessLookupError:
                    pass


if __name__ == "__main__":
    unittest.main()
