"""Runs the pure-JS panel model tests (Model.js) under node, if node is installed."""
import shutil
import subprocess
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent


@unittest.skipUnless(shutil.which("node"), "node not installed")
class ModelJs(unittest.TestCase):
    def test_model(self):
        r = subprocess.run(["node", str(HERE / "model_test.js")], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("model_test: ok", r.stdout)


if __name__ == "__main__":
    unittest.main()
