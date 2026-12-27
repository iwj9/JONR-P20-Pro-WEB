"""Zip dist/JONR-P20-Pro into the release archive with strict safety checks."""
from __future__ import annotations

import fnmatch
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
FORBIDDEN = ("config.json", ".xc_session.json", ".xc_session.pkl", ".channel_map.json", "*.log")
REQUIRED = ("JONR-P20-Pro.exe", "_internal/web/index.html", "재설정(로그인).bat")


def _forbidden(rel: str) -> bool:
    name = rel.rsplit("/", 1)[-1]
    return any(fnmatch.fnmatch(name, pat) for pat in FORBIDDEN)


def build_portable_zip(
    src: Path,
    out: Path,
    min_files: int = 20,
    min_bytes: int = 5_000_000,
    required: tuple[str, ...] = REQUIRED,
) -> Path:
    src = Path(src)
    out = Path(out)
    if not src.is_dir():
        raise SystemExit(f"{src} 폴더가 없습니다. 먼저 build.py를 실행하세요.")
    if out.exists():
        out.unlink()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        for path in sorted(src.rglob("*")):
            if not path.is_file():
                continue
            rel = path.relative_to(src).as_posix()
            if _forbidden(rel):
                print(f"[package] 제외(민감/로그): {rel}")
                continue
            zf.write(path, rel)

    with zipfile.ZipFile(out) as zf:
        names = zf.namelist()
    missing = [r for r in required if r not in names]
    if missing:
        raise SystemExit(f"ZIP에 필수 파일이 없습니다: {missing}")
    leaked = [n for n in names if _forbidden(n)]
    if leaked:
        raise SystemExit(f"ZIP에 민감 파일이 포함되었습니다: {leaked}")
    if len(names) < min_files:
        raise SystemExit(f"ZIP 파일 수가 너무 적습니다: {len(names)}")
    if out.stat().st_size < min_bytes:
        raise SystemExit(f"ZIP 크기가 너무 작습니다: {out.stat().st_size} bytes")
    print(f"[package] {out.name}: {len(names)} files, {out.stat().st_size / 1e6:.1f} MB")
    return out


if __name__ == "__main__":
    build_portable_zip(ROOT / "dist" / "JONR-P20-Pro", ROOT / "JONR-P20-Pro-portable.zip")
    sys.exit(0)
