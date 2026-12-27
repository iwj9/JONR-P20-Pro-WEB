"""Build the Windows portable (onedir) executable with PyInstaller.

Usage (cmd.exe):  python build.py
Result:           dist/JONR-P20-Pro/JONR-P20-Pro.exe (+ _internal/, bat, README)
"""
from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
NAME = "JONR-P20-Pro"
TMP = ROOT / "dist_tmp"
OUT = ROOT / "dist" / NAME

EXCLUDES = [
    "tkinter", "_tkinter", "unittest", "pytest",
    "PIL.ImageTk", "PIL.ImageQt",
    "matplotlib", "numpy", "scipy", "PyQt5", "PySide6",
]
HIDDEN = [
    "flask", "miio", "PIL", "PIL.Image", "Crypto", "Crypto.Cipher.ARC4",
    "colorama", "requests",
]


def main() -> int:
    for p in (TMP, OUT, ROOT / "build"):
        shutil.rmtree(p, ignore_errors=True)
    OUT.parent.mkdir(parents=True, exist_ok=True)

    cmd = [
        sys.executable, "-m", "PyInstaller",
        "--noconfirm", "--clean", "--onedir", "--console",
        "--name", NAME,
        "--distpath", str(TMP),
        "--workpath", str(ROOT / "build" / "_work"),
        "--specpath", str(ROOT / "build" / "_spec"),
        "--add-data", f"{ROOT / 'web'};web",
        "--collect-all", "miio",
    ]
    for h in HIDDEN:
        cmd += ["--hidden-import", h]
    for e in EXCLUDES:
        cmd += ["--exclude-module", e]
    cmd.append(str(ROOT / "server.py"))
    print("[build]", " ".join(cmd))
    subprocess.run(cmd, check=True, cwd=ROOT)

    shutil.copytree(TMP / NAME, OUT)
    shutil.rmtree(TMP, ignore_errors=True)

    bat = OUT / "재설정(로그인).bat"
    bat.write_bytes(
        b'@echo off\r\nchcp 65001 >nul\r\ncd /d "%~dp0"\r\n"%~dp0JONR-P20-Pro.exe" --setup\r\n'
    )
    shutil.copy2(ROOT / "README.md", OUT / "README.md")

    exe = OUT / f"{NAME}.exe"
    assert exe.is_file() and exe.stat().st_size >= 1_000_000, "exe missing or too small"
    assert (OUT / "_internal" / "web" / "index.html").is_file(), "web/index.html not bundled"
    print(f"[build] OK: {exe} ({exe.stat().st_size / 1e6:.1f} MB)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
