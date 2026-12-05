"""
test_meridian_paths.py
──────────────────────
Contract for where audit artefacts go, so mock runs can never overwrite the committed
research results in outputs/.

Run:  python3 -m unittest test_meridian_paths -v
"""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import meridian_paths as mp


class TestOutputDir(unittest.TestCase):
    def setUp(self):
        patcher = mock.patch.dict(os.environ)
        patcher.start()
        self.addCleanup(patcher.stop)
        os.environ.pop(mp.ENV_VAR, None)

    def test_real_backends_write_to_outputs(self):
        for backend in (None, "openrouter", "ollama"):
            self.assertEqual(mp.output_dir(backend), mp.RESULTS_DIR)

    def test_mock_backend_is_isolated(self):
        self.assertEqual(mp.output_dir("mock"), mp.MOCK_DIR)
        self.assertNotEqual(mp.MOCK_DIR, mp.RESULTS_DIR)

    def test_env_override_wins_even_for_mock(self):
        with tempfile.TemporaryDirectory() as d:
            target = Path(d) / "scratch"
            os.environ[mp.ENV_VAR] = str(target)
            self.assertEqual(mp.output_dir("mock"), target)
            self.assertEqual(mp.output_dir("openrouter"), target)
            self.assertTrue(target.is_dir())          # created on demand


if __name__ == "__main__":
    unittest.main()
