"""The generated maps match the code: docs/CODEMAP.md, country_data/README.md, scripts/README.md and
config/README.md are rewritten by scripts/reports/codemap.py, and this fails when they are out of date
(a file, function, command or docstring changed and the maps were not regenerated).

Run: ../venv/bin/python -m unittest discover -s tests -t .   (from the repository root)
"""
import subprocess
import sys
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]


class MapsTest(unittest.TestCase):
    def test_maps_are_current(self):
        r = subprocess.run([sys.executable, str(REPO / "scripts" / "reports" / "codemap.py"), "--check"],
                           capture_output=True, text=True, cwd=REPO)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)


if __name__ == "__main__":
    unittest.main()
