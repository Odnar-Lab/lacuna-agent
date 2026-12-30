import os
import shlex
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

import support      # noqa: F401  (muss vor lacuna stehen)
from lacuna import plat, shortcuts, winicon


class WinIconTest(unittest.TestCase):
    def test_relaunch_command_runs_from_any_folder(self):
        with mock.patch.object(shortcuts, "launcher", return_value=sys.executable):
            cmd = winicon.relaunch_command()
        self.assertTrue(cmd.endswith(" --app"))
        code = cmd.split(' -c "', 1)[1].rsplit('" --app', 1)[0]
        with tempfile.TemporaryDirectory() as d:
            r = subprocess.run([sys.executable, "-c", code, "--help"], cwd=d, capture_output=True, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)

    def test_quote_in_path_stays_one_argument(self):
        with mock.patch.object(shortcuts, "ROOT", "C:\\Ordner O'Neil"), mock.patch.object(shortcuts, "launcher", return_value="p"):
            cmd = winicon.relaunch_command()
        self.assertEqual(cmd.count('"'), 4)
        compile(cmd.split(' -c "', 1)[1].rsplit('" --app', 1)[0], "x", "exec")

    def test_later_window_gets_icon_too(self):
        if not plat.IS_WIN:
            self.skipTest("nur Windows")
        seen = [[1], [1, 2]]
        with mock.patch.object(winicon, "_windows", side_effect=lambda: seen.pop(0) if len(seen) > 1 else seen[0]), \
                mock.patch.object(winicon, "_set", return_value=True) as set_icon:
            winicon._watch(1.4)
        self.assertEqual([c.args[0] for c in set_icon.call_args_list], [1, 2])

    def test_nothing_happens_elsewhere(self):
        with mock.patch.object(plat, "IS_WIN", False):
            self.assertIsNone(winicon.apply())


if __name__ == "__main__":
    unittest.main()
