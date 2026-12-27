"""Frozen path resolution and packaging safety tests."""
from __future__ import annotations

import importlib
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

import package
from jonr_app import config


class TestFrozenPaths(unittest.TestCase):
    def test_frozen_uses_exe_dir_and_meipass(self):
        try:
            with mock.patch.object(sys, "frozen", True, create=True), \
                    mock.patch.object(sys, "_MEIPASS", r"C:\app\_internal", create=True), \
                    mock.patch.object(sys, "executable", r"C:\app\JONR-P20-Pro.exe"):
                importlib.reload(config)
                self.assertTrue(config.FROZEN)
                self.assertEqual(config.USER_DIR, Path(r"C:\app\JONR-P20-Pro.exe").resolve().parent)
                self.assertEqual(config.WEB_DIR, Path(r"C:\app\_internal") / "web")
        finally:
            importlib.reload(config)
        self.assertFalse(config.FROZEN)


class TestPackageZip(unittest.TestCase):
    def _make_tree(self, root: Path):
        (root / "_internal" / "web").mkdir(parents=True)
        (root / "_internal" / "web" / "index.html").write_text("<html></html>")
        (root / "JONR-P20-Pro.exe").write_bytes(b"MZ" + b"0" * 100)
        (root / "재설정(로그인).bat").write_text("@echo off")

    def test_excludes_secrets_and_validates(self):
        with tempfile.TemporaryDirectory() as d:
            src = Path(d) / "src"
            self._make_tree(src)
            (src / "config.json").write_text("{}")
            (src / ".xc_session.json").write_text("{}")
            out = Path(d) / "o.zip"
            package.build_portable_zip(src, out, min_files=1, min_bytes=1)
            with zipfile.ZipFile(out) as zf:
                names = zf.namelist()
            self.assertIn("JONR-P20-Pro.exe", names)
            self.assertNotIn("config.json", names)
            self.assertNotIn(".xc_session.json", names)

    def test_rejects_missing_required(self):
        with tempfile.TemporaryDirectory() as d:
            src = Path(d) / "src"
            src.mkdir()
            (src / "a.txt").write_text("x")
            with self.assertRaises(SystemExit):
                package.build_portable_zip(src, Path(d) / "o.zip", min_files=1, min_bytes=1)

    def test_rejects_tiny_zip(self):
        with tempfile.TemporaryDirectory() as d:
            src = Path(d) / "src"
            self._make_tree(src)
            with self.assertRaises(SystemExit):
                package.build_portable_zip(src, Path(d) / "o.zip", min_files=1, min_bytes=10_000_000)


if __name__ == "__main__":
    unittest.main()
