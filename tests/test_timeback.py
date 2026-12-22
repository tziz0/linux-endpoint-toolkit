"""timeback against a scratch tree laid out like snapper's."""
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent.parent / "bin/timeback"


class Timeback(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        for number, text in ((1, "first"), (2, "second"), (10, "tenth")):
            home = self.root / f".snapshots/{number}/snapshot/user"
            home.mkdir(parents=True)
            (home / "note.txt").write_text(text)
            (home.parents[1] / "info.xml").touch()
        self.note = self.root / "user/note.txt"
        self.note.parent.mkdir()
        self.note.write_text("tenth")

    def run_it(self, *args):
        return subprocess.run([SCRIPT, *map(str, args)], text=True, capture_output=True,
                              env={**os.environ, "TIMEBACK_ROOT": str(self.root)})

    def test_lists_newest_first(self):
        lines = self.run_it(self.note).stdout.splitlines()
        self.assertEqual([line.split()[0] for line in lines], ["10", "2", "1"])
        self.assertIn("same as now", lines[0])
        self.assertIn("differs", lines[1])

    def test_never_overwrites(self):
        self.assertEqual(self.run_it(self.note, 1).returncode, 0)
        self.assertEqual(self.note.read_text(), "tenth")
        copy = self.note.with_name("note.txt.timeback-1")
        self.assertEqual(copy.read_text(), "first")
        copy.write_text("edited")
        self.assertEqual(self.run_it(self.note, 1).returncode, 1)
        self.assertEqual(copy.read_text(), "edited")

    def test_deleted_file_returns_to_its_place(self):
        self.note.unlink()
        self.assertEqual(self.run_it(self.note, 2).returncode, 0)
        self.assertEqual(self.note.read_text(), "second")
        self.assertEqual(list(self.note.parent.glob(".timeback.*")), [], "staging folder left behind")

    def test_refuses_bad_input(self):
        for args, code in ((("/etc/passwd",), 2), ((self.note, "../1"), 2), ((self.note, 99), 1), ((), 2),
                           ((self.root / "user/never-existed",), 1)):
            with self.subTest(args=args):
                self.assertEqual(self.run_it(*args).returncode, code)


if __name__ == "__main__":
    unittest.main()
