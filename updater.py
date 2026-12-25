"""Self-updater for Voice Memo via public GitHub Releases (no token needed)."""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
from typing import Any, Callable
import urllib.error
import urllib.request

REPO_SLUG = "MulphanN1/voice-memo"
LATEST_API_URL = f"https://api.github.com/repos/{REPO_SLUG}/releases/latest"
RELEASES_WEB_URL = f"https://github.com/{REPO_SLUG}/releases/latest"
CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
UPDATE_DIR = Path(tempfile.gettempdir()) / "VoiceMemoUpdate"


def parse_version(tag: str) -> tuple[int, ...]:
    cleaned = tag.strip().lstrip("vV")
    nums = re.findall(r"\d+", cleaned)
    return tuple(int(n) for n in nums[:4]) if nums else (0,)


def is_newer(remote_tag: str, current_version: str) -> bool:
    r = parse_version(remote_tag)
    c = parse_version(current_version)
    max_len = max(len(r), len(c))
    r = r + (0,) * (max_len - len(r))
    c = c + (0,) * (max_len - len(c))
    return r > c


def _make_request(url: str, current_version: str, accept: str = "application/vnd.github+json") -> urllib.request.Request:
    return urllib.request.Request(
        url,
        headers={
            "User-Agent": f"VoiceMemo/{current_version} (+https://github.com/{REPO_SLUG})",
            "Accept": accept,
        },
    )


def check_latest_release(current_version: str, timeout: float = 8.0) -> dict[str, Any]:
    """Query GitHub latest release. Returns structured status dict (never raises)."""
    try:
        req = _make_request(LATEST_API_URL, current_version)
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            return {"ok": False, "has_update": False, "error": "Релизов пока нет"}
        return {"ok": False, "has_update": False, "error": f"GitHub HTTP {exc.code}"}
    except Exception as exc:
        return {"ok": False, "has_update": False, "error": f"Нет связи с GitHub: {exc}"}

    tag = str(data.get("tag_name") or "").strip()
    if not tag:
        return {"ok": False, "has_update": False, "error": "Пустой тег релиза"}

    assets = data.get("assets") or []
    exe_asset = None
    sums_asset = None
    for a in assets:
        name = str(a.get("name") or "")
        low = name.lower()
        if low.endswith(".exe") and "voicememo" in low:
            exe_asset = a
        elif low == "sha256sums.txt":
            sums_asset = a

    newer = is_newer(tag, current_version)
    return {
        "ok": True,
        "has_update": newer,
        "tag": tag,
        "version": tag.lstrip("vV"),
        "current_version": current_version,
        "html_url": str(data.get("html_url") or RELEASES_WEB_URL),
        "notes": str(data.get("body") or "").strip(),
        "exe_name": str(exe_asset.get("name") or "") if exe_asset else "",
        "exe_url": str(exe_asset.get("browser_download_url") or "") if exe_asset else "",
        "exe_size": int(exe_asset.get("size") or 0) if exe_asset else 0,
        "sums_url": str(sums_asset.get("browser_download_url") or "") if sums_asset else "",
        "is_frozen": bool(getattr(sys, "frozen", False)),
        "error": "",
    }


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest().lower()


def _parse_expected_sha(sums_text: str, filename: str) -> str:
    target = filename.strip().lower()
    for line in sums_text.splitlines():
        parts = line.strip().split()
        if len(parts) >= 2 and parts[-1].strip("*").lower() == target:
            cand = parts[0].strip().lower()
            if len(cand) == 64 and all(ch in "0123456789abcdef" for ch in cand):
                return cand
    return ""


def download_and_verify(
    release_info: dict[str, Any],
    current_version: str,
    on_progress: Callable[[int], None] | None = None,
) -> Path:
    """Download new portable EXE + SHA256SUMS.txt and verify integrity strictly."""
    exe_url = str(release_info.get("exe_url") or "")
    exe_name = str(release_info.get("exe_name") or "VoiceMemo-new.exe")
    sums_url = str(release_info.get("sums_url") or "")
    if not exe_url:
        raise RuntimeError("В релизе не найден EXE-файл")

    UPDATE_DIR.mkdir(parents=True, exist_ok=True)
    new_exe = UPDATE_DIR / f"update_{release_info.get('version', 'new')}.exe"
    tmp_exe = new_exe.with_suffix(".part")

    total = int(release_info.get("exe_size") or 0)
    downloaded = 0
    req = _make_request(exe_url, current_version, accept="application/octet-stream")
    with urllib.request.urlopen(req, timeout=60) as resp, tmp_exe.open("wb") as out:
        if total <= 0:
            cl = resp.headers.get("Content-Length")
            if cl and cl.isdigit():
                total = int(cl)
        while True:
            chunk = resp.read(128 * 1024)
            if not chunk:
                break
            out.write(chunk)
            downloaded += len(chunk)
            if on_progress and total > 0:
                on_progress(min(99, int(downloaded * 100 / total)))

    if tmp_exe.stat().st_size < 1_000_000:
        tmp_exe.unlink(missing_ok=True)
        raise RuntimeError("Скачанный файл подозрительно мал — обновление отменено")

    if sums_url:
        req_s = _make_request(sums_url, current_version, accept="text/plain")
        with urllib.request.urlopen(req_s, timeout=20) as resp:
            sums_text = resp.read().decode("utf-8", errors="replace")
        expected = _parse_expected_sha(sums_text, exe_name)
        if not expected:
            tmp_exe.unlink(missing_ok=True)
            raise RuntimeError(f"В SHA256SUMS.txt нет хеша для {exe_name}")
        actual = _sha256_file(tmp_exe)
        if actual != expected:
            tmp_exe.unlink(missing_ok=True)
            raise RuntimeError("Контрольная сумма SHA-256 не совпала — файл отклонён")

    os.replace(tmp_exe, new_exe)
    if on_progress:
        on_progress(100)
    return new_exe


def launch_self_replace_and_exit(new_exe: Path) -> None:
    """Spawn a detached Windows updater script that waits for our PID to exit, swaps EXE, relaunches."""
    if not getattr(sys, "frozen", False):
        raise RuntimeError("Самозамена доступна только в EXE-сборке")

    target_exe = Path(sys.executable).resolve()
    backup_exe = target_exe.with_suffix(".exe.old")
    pid = os.getpid()
    cmd_path = UPDATE_DIR / "apply_update.cmd"

    script = (
        "@echo off\r\n"
        "chcp 65001 >nul\r\n"
        "setlocal\r\n"
        f'set "TARGET={target_exe}"\r\n'
        f'set "NEWFILE={new_exe}"\r\n'
        f'set "BACKUP={backup_exe}"\r\n'
        f'set "PID={pid}"\r\n'
        ":waitloop\r\n"
        'tasklist /FI "PID eq %PID%" 2>nul | find "%PID%" >nul\r\n'
        "if not errorlevel 1 (\r\n"
        "  timeout /t 1 /nobreak >nul\r\n"
        "  goto waitloop\r\n"
        ")\r\n"
        "timeout /t 1 /nobreak >nul\r\n"
        'if exist "%BACKUP%" del /f /q "%BACKUP%" >nul 2>&1\r\n'
        "set /a TRIES=0\r\n"
        ":swaploop\r\n"
        'move /y "%TARGET%" "%BACKUP%" >nul 2>&1\r\n'
        "if errorlevel 1 (\r\n"
        "  set /a TRIES+=1\r\n"
        "  if %TRIES% lss 12 (\r\n"
        "    timeout /t 1 /nobreak >nul\r\n"
        "    goto swaploop\r\n"
        "  )\r\n"
        "  exit /b 1\r\n"
        ")\r\n"
        'move /y "%NEWFILE%" "%TARGET%" >nul 2>&1\r\n'
        "if errorlevel 1 (\r\n"
        '  move /y "%BACKUP%" "%TARGET%" >nul 2>&1\r\n'
        "  exit /b 1\r\n"
        ")\r\n"
        'start "" "%TARGET%"\r\n'
        "timeout /t 2 /nobreak >nul\r\n"
        'del /f /q "%BACKUP%" >nul 2>&1\r\n'
        'del /f /q "%~f0" >nul 2>&1\r\n'
    )
    cmd_path.write_bytes(script.encode("utf-8"))
    subprocess.Popen(
        ["cmd.exe", "/c", str(cmd_path)],
        creationflags=CREATE_NO_WINDOW | getattr(subprocess, "DETACHED_PROCESS", 0),
        close_fds=True,
    )
