"""Build portable Windows x64 EXE, ZIP bundle, and SHA256SUMS."""

from __future__ import annotations

import hashlib
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import zipfile

ROOT = Path(__file__).resolve().parent
VERSION = (ROOT / "VERSION").read_text(encoding="utf-8").strip()
DIST = ROOT / "dist"
BUILD = ROOT / "build"
EXE_NAME = f"VoiceMemo-v{VERSION}-Windows-x64"
ZIP_NAME = f"VoiceMemo-v{VERSION}-Windows-x64.zip"


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _check_version_sync() -> None:
    app_text = (ROOT / "app.py").read_text(encoding="utf-8")
    m = re.search(r'^APP_VERSION\s*=\s*["\']([^"\']+)["\']', app_text, re.MULTILINE)
    if not m:
        raise RuntimeError("APP_VERSION not found in app.py")
    app_ver = m.group(1).strip()
    if app_ver != VERSION:
        raise RuntimeError(
            f"Version mismatch: VERSION={VERSION!r} vs app.py APP_VERSION={app_ver!r}"
        )


def main() -> None:
    _check_version_sync()
    if BUILD.exists():
        shutil.rmtree(BUILD)
    if DIST.exists():
        shutil.rmtree(DIST)
    DIST.mkdir(parents=True, exist_ok=True)

    icon_path = ROOT / "assets" / "voice_memo.ico"
    if not icon_path.exists():
        subprocess.run([sys.executable, str(ROOT / "scripts" / "build_icon.py")], check=True)

    cmd = [
        sys.executable,
        "-m",
        "PyInstaller",
        "--noconfirm",
        "--clean",
        "--onefile",
        "--windowed",
        "--name",
        EXE_NAME,
        "--icon",
        str(icon_path),
        "--add-data",
        f"{ROOT / 'assets'}{os.pathsep}assets",
        "--hidden-import",
        "sounddevice",
        "--hidden-import",
        "soundfile",
        "--collect-all",
        "sounddevice",
        "--collect-all",
        "soundfile",
        "--collect-data",
        "_sounddevice_data",
        "--collect-data",
        "_soundfile_data",
        str(ROOT / "app.py"),
    ]
    print("Running:", " ".join(cmd))
    subprocess.run(cmd, cwd=str(ROOT), check=True)

    exe_path = DIST / f"{EXE_NAME}.exe"
    if not exe_path.is_file():
        raise RuntimeError(f"Expected EXE missing: {exe_path}")

    zip_path = DIST / ZIP_NAME
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        zf.write(exe_path, arcname="VoiceMemo/VoiceMemo.exe")
        zf.write(ROOT / "README.md", arcname="VoiceMemo/README.md")
        zf.write(ROOT / "LICENSE", arcname="VoiceMemo/LICENSE")
        plugin_dir = ROOT / "antigravity-plugin"
        if plugin_dir.is_dir():
            for p in plugin_dir.rglob("*"):
                if (
                    p.is_file()
                    and "__pycache__" not in p.parts
                    and p.suffix.lower() not in (".pyc", ".pyo")
                ):
                    rel = p.relative_to(ROOT).as_posix()
                    zf.write(p, arcname=f"VoiceMemo/{rel}")

    sums = DIST / "SHA256SUMS.txt"
    lines = [
        f"{sha256_file(exe_path)}  {exe_path.name}",
        f"{sha256_file(zip_path)}  {zip_path.name}",
    ]
    sums.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("Built artifacts:")
    for line in lines:
        print(" ", line)


if __name__ == "__main__":
    main()
