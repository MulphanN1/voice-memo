"""Self-updater for Voice Memo via public GitHub Releases (no token needed)."""

from __future__ import annotations

import ctypes
from ctypes import wintypes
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
CREATE_NEW_PROCESS_GROUP = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
UPDATE_DIR = Path(tempfile.gettempdir()) / "VoiceMemoUpdate"
UPDATE_LOG_PATH = UPDATE_DIR / "update.log"
_PROCESS_QUERY_LIMITED_INFORMATION = 0x1000


_VERSION_RE = re.compile(r"^[vV]?(\d+(?:\.\d+){0,3})(?:([-+])(.*))?$")


def _parse_version_full(tag: str) -> tuple[tuple[int, ...], bool, str]:
    m = _VERSION_RE.match(tag.strip())
    if not m:
        return (0,), False, ""
    nums = tuple(int(n) for n in m.group(1).split("."))
    sep = m.group(2)
    rest = (m.group(3) or "").strip()
    is_prerelease = sep == "-"
    return nums, is_prerelease, rest if is_prerelease else ""


def _prerelease_key(pre: str) -> tuple[tuple[int, int | str], ...]:
    parts: list[tuple[int, int | str]] = []
    for tok in re.split(r"[.-]", pre):
        if not tok:
            continue
        if tok.isdigit():
            parts.append((0, int(tok)))
        else:
            parts.append((1, tok.lower()))
    return tuple(parts)


def parse_version(tag: str) -> tuple[int, ...]:
    nums, _, _ = _parse_version_full(tag)
    return nums


def is_newer(remote_tag: str, current_version: str) -> bool:
    r_nums, r_pre, r_pre_str = _parse_version_full(remote_tag)
    c_nums, c_pre, c_pre_str = _parse_version_full(current_version)
    max_len = max(len(r_nums), len(c_nums))
    r_pad = r_nums + (0,) * (max_len - len(r_nums))
    c_pad = c_nums + (0,) * (max_len - len(c_nums))
    if r_pad != c_pad:
        return r_pad > c_pad
    if r_pre != c_pre:
        return c_pre and not r_pre
    if r_pre and c_pre:
        return _prerelease_key(r_pre_str) > _prerelease_key(c_pre_str)
    return False


def cleanup_old_backups() -> None:
    """Silently remove leftover .exe.old backup after a successful self-update."""
    if not getattr(sys, "frozen", False):
        return
    try:
        target_exe = Path(sys.executable).resolve()
        backup_exe = target_exe.with_suffix(".exe.old")
        if backup_exe.is_file():
            backup_exe.unlink(missing_ok=True)
    except OSError:
        pass


def _make_request(
    url: str,
    current_version: str,
    accept: str = "application/vnd.github+json",
    method: str = "GET",
) -> urllib.request.Request:
    return urllib.request.Request(
        url,
        method=method,
        headers={
            "User-Agent": f"VoiceMemo/{current_version} (+https://github.com/{REPO_SLUG})",
            "Accept": accept,
        },
    )


def _resolve_latest_tag_redirect(current_version: str, timeout: float = 8.0) -> str:
    """Rate-limit-free fallback (useful behind shared VPN IPs): reads /releases/latest redirect."""
    req = _make_request(RELEASES_WEB_URL, current_version, accept="text/html", method="HEAD")
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        final_url = resp.geturl() or ""
    m = re.search(r"/releases/tag/([^/?#]+)", final_url)
    return m.group(1) if m else ""


def _build_release_from_tag(tag: str, current_version: str) -> dict[str, Any]:
    raw_tag = tag.strip()
    ver = raw_tag.lstrip("vV")
    tag_with_v = raw_tag if raw_tag.lower().startswith("v") else f"v{raw_tag}"
    exe_name = f"VoiceMemo-{tag_with_v}-Windows-x64.exe"
    base = f"https://github.com/{REPO_SLUG}/releases/download/{raw_tag}"
    return {
        "ok": True,
        "source": "redirect_fallback",
        "has_update": is_newer(raw_tag, current_version),
        "tag": raw_tag,
        "version": ver,
        "current_version": current_version,
        "html_url": f"https://github.com/{REPO_SLUG}/releases/tag/{raw_tag}",
        "notes": "",
        "exe_name": exe_name,
        "exe_url": f"{base}/{exe_name}",
        "exe_size": 0,
        "sums_url": f"{base}/SHA256SUMS.txt",
        "is_frozen": bool(getattr(sys, "frozen", False)),
        "error": "",
    }


def check_latest_release(current_version: str, timeout: float = 8.0) -> dict[str, Any]:
    """Query GitHub latest release (with HTML redirect fallback on API 403/429). Never raises."""
    api_error = ""
    try:
        req = _make_request(LATEST_API_URL, current_version)
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            return {"ok": False, "has_update": False, "error": "Релизов пока нет"}
        api_error = f"GitHub HTTP {exc.code}"
        data = None
    except Exception as exc:
        api_error = f"Нет связи с GitHub: {exc}"
        data = None

    if data is None:
        try:
            tag = _resolve_latest_tag_redirect(current_version, timeout=timeout)
            if tag:
                return _build_release_from_tag(tag, current_version)
        except Exception:
            pass
        return {"ok": False, "has_update": False, "error": api_error}

    tag = str(data.get("tag_name") or "").strip()
    if not tag:
        return {"ok": False, "has_update": False, "error": "Пустой тег релиза"}

    assets = data.get("assets") or []
    exe_asset = None
    sums_asset = None
    for a in assets:
        name = str(a.get("name") or "")
        low = name.lower()
        if exe_asset is None and low.endswith(".exe") and "voicememo" in low:
            exe_asset = a
        elif sums_asset is None and low == "sha256sums.txt":
            sums_asset = a

    newer = is_newer(tag, current_version)
    return {
        "ok": True,
        "source": "github_api",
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
    safe_ver = re.sub(r"[^0-9A-Za-z._-]", "", str(release_info.get("version") or "new")) or "new"
    new_exe = UPDATE_DIR / f"update_{safe_ver}.exe"
    tmp_exe = new_exe.with_suffix(".part")

    if not sums_url:
        tmp_exe.unlink(missing_ok=True)
        raise RuntimeError("В релизе отсутствует SHA256SUMS.txt — обновление отменено")

    total = int(release_info.get("exe_size") or 0)
    downloaded = 0
    try:
        req = _make_request(exe_url, current_version, accept="application/octet-stream")
        with urllib.request.urlopen(req, timeout=90) as resp, tmp_exe.open("wb") as out:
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
            raise RuntimeError("Скачанный файл подозрительно мал — обновление отменено")

        req_s = _make_request(sums_url, current_version, accept="text/plain")
        with urllib.request.urlopen(req_s, timeout=20) as resp:
            sums_text = resp.read().decode("utf-8", errors="replace")
        expected = _parse_expected_sha(sums_text, exe_name)
        if not expected:
            raise RuntimeError(f"В SHA256SUMS.txt нет хеша для {exe_name}")
        actual = _sha256_file(tmp_exe)
        if actual != expected:
            raise RuntimeError("Контрольная сумма SHA-256 не совпала — файл отклонён")

        os.replace(tmp_exe, new_exe)
    except Exception:
        tmp_exe.unlink(missing_ok=True)
        raise
    if on_progress:
        on_progress(100)
    return new_exe


def _get_process_image_path(pid: int) -> str:
    if os.name != "nt" or pid <= 0:
        return ""
    try:
        k32 = ctypes.windll.kernel32
        h = k32.OpenProcess(_PROCESS_QUERY_LIMITED_INFORMATION, False, int(pid))
        if not h:
            return ""
        try:
            buf = ctypes.create_unicode_buffer(1024)
            size = wintypes.DWORD(len(buf))
            if k32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(size)):
                return buf.value
            return ""
        finally:
            k32.CloseHandle(h)
    except Exception:
        return ""


def _get_matching_parent_pid(current_exe: Path) -> int:
    """Return parent PID only if it is the exact same EXE (PyInstaller --onefile bootloader)."""
    if os.name != "nt":
        return 0
    try:
        ppid = os.getppid()
        if ppid <= 0 or ppid == os.getpid():
            return 0
        parent_path = _get_process_image_path(ppid)
        if parent_path and os.path.normcase(os.path.abspath(parent_path)) == os.path.normcase(str(current_exe)):
            return ppid
    except Exception:
        pass
    return 0


_PS_SELF_REPLACE = r"""param(
    [Parameter(Mandatory = $true)]
    [string]$JobPath
)

$ErrorActionPreference = 'Stop'
$job = Get-Content -LiteralPath $JobPath -Raw -Encoding UTF8 | ConvertFrom-Json
$logPath = [string]$job.log_path

function Write-Log([string]$msg) {
    try {
        $ts = Get-Date -Format 'yyyy-MM-dd HH:mm:ss'
        Add-Content -LiteralPath $logPath -Value "[$ts] $msg" -Encoding UTF8
    } catch {}
}

function Show-UpdateError([string]$msg) {
    if (-not $job.show_error_popup) { return }
    try {
        $ws = New-Object -ComObject WScript.Shell
        $null = $ws.Popup("Voice Memo update failed:`n$msg`n`nLog: $logPath", 0, "Voice Memo - Update Error", 16)
    } catch {}
}

function Wait-ExitSafe([int]$targetPid, [string]$expectedExe, [int]$timeoutSec) {
    if ($targetPid -le 0) { return }
    if ($expectedExe) {
        try {
            $gp = Get-Process -Id $targetPid -ErrorAction Stop
            if ($gp.Path -and ($gp.Path.ToLowerInvariant() -ne $expectedExe.ToLowerInvariant())) {
                Write-Log "Skip PID $targetPid (path mismatch: $($gp.Path))"
                return
            }
        } catch { return }
    }
    $deadline = (Get-Date).AddSeconds($timeoutSec)
    while ((Get-Date) -lt $deadline) {
        if (-not (Get-Process -Id $targetPid -ErrorAction SilentlyContinue)) { return }
        Start-Sleep -Milliseconds 300
    }
}

try {
    $curExe = [string]$job.target_exe
    $newFile = [string]$job.new_file
    $appDir = [System.IO.Path]::GetDirectoryName($curExe)
    $curName = [System.IO.Path]::GetFileName($curExe)
    $bakName = "$curName.old"
    $bakExe = "$curExe.old"

    Write-Log "=== Update started: $curExe ==="
    Wait-ExitSafe ([int]$job.pid) "" 20
    if ([int]$job.parent_pid -gt 0) {
        Wait-ExitSafe ([int]$job.parent_pid) $curExe 10
    }
    Start-Sleep -Milliseconds 600

    $swapped = $false
    $lastErr = ""
    for ($try = 1; $try -le 25; $try++) {
        try {
            if (Test-Path -LiteralPath $bakExe) { Remove-Item -LiteralPath $bakExe -Force -ErrorAction SilentlyContinue }
            if (Test-Path -LiteralPath $curExe) {
                Rename-Item -LiteralPath $curExe -NewName $bakName -Force -ErrorAction Stop
                $swapped = $true
            }
            $lastErr = ""
            break
        } catch {
            $lastErr = $_.Exception.Message
            Write-Log "rename attempt $try failed: $lastErr"
            Start-Sleep -Milliseconds 1000
        }
    }
    if ($lastErr) { throw "Failed to rename running EXE: $lastErr" }

    try {
        try {
            Move-Item -LiteralPath $newFile -Destination $curExe -Force -ErrorAction Stop
        } catch {
            Copy-Item -LiteralPath $newFile -Destination $curExe -Force -ErrorAction Stop
            Remove-Item -LiteralPath $newFile -Force -ErrorAction SilentlyContinue
        }
        if (-not (Test-Path -LiteralPath $curExe)) { throw "New EXE missing after swap" }
        Write-Log "swap succeeded"
    } catch {
        Write-Log "swap failed, rolling back: $($_.Exception.Message)"
        if ($swapped -and (Test-Path -LiteralPath $bakExe)) {
            if (Test-Path -LiteralPath $curExe) {
                try {
                    Remove-Item -LiteralPath $curExe -Force -ErrorAction Stop
                } catch {
                    Write-Log "rollback failed to remove partial EXE: $($_.Exception.Message)"
                }
            }
            try {
                Rename-Item -LiteralPath $bakExe -NewName $curName -Force -ErrorAction Stop
                Write-Log "rollback succeeded"
            } catch {
                Write-Log "rollback failed to restore backup EXE: $($_.Exception.Message)"
            }
        }
        throw
    }

    if ($job.relaunch) {
        Start-Process -FilePath $curExe -WorkingDirectory $appDir | Out-Null
    }
    Start-Sleep -Milliseconds 2000
    if (Test-Path -LiteralPath $bakExe) { Remove-Item -LiteralPath $bakExe -Force -ErrorAction SilentlyContinue }
    Write-Log "=== Update completed ==="
    exit 0
} catch {
    Write-Log "FATAL: $($_.Exception.Message)"
    Show-UpdateError $_.Exception.Message
    exit 1
} finally {
    if ($JobPath -and (Test-Path -LiteralPath $JobPath)) {
        Remove-Item -LiteralPath $JobPath -Force -ErrorAction SilentlyContinue
    }
}
"""


def write_update_job_and_script(
    *,
    target_exe: Path,
    new_file: Path,
    pid: int,
    parent_pid: int = 0,
    relaunch: bool = True,
    show_error_popup: bool = True,
    script_dir: Path | None = None,
    log_path: Path | None = None,
) -> tuple[Path, Path]:
    base = script_dir or UPDATE_DIR
    base.mkdir(parents=True, exist_ok=True)
    ps1_path = base / "apply_update.ps1"
    job_path = base / "update_job.json"
    job = {
        "target_exe": str(target_exe.resolve()),
        "new_file": str(new_file.resolve()),
        "pid": int(pid),
        "parent_pid": int(parent_pid),
        "log_path": str((log_path or UPDATE_LOG_PATH).resolve()),
        "relaunch": bool(relaunch),
        "show_error_popup": bool(show_error_popup),
    }
    job_path.write_text(json.dumps(job, ensure_ascii=False, indent=2), encoding="utf-8")
    ps1_path.write_text(_PS_SELF_REPLACE, encoding="utf-8-sig")
    return ps1_path, job_path


def launch_self_replace_and_exit(new_exe: Path) -> None:
    """Spawn a detached PowerShell updater that waits for PID + bootloader, swaps EXE atomically, relaunches."""
    if not getattr(sys, "frozen", False):
        raise RuntimeError("Самозамена доступна только в EXE-сборке")

    target_exe = Path(sys.executable).resolve()
    ps1_path, job_path = write_update_job_and_script(
        target_exe=target_exe,
        new_file=new_exe,
        pid=os.getpid(),
        parent_pid=_get_matching_parent_pid(target_exe),
        relaunch=True,
        show_error_popup=True,
    )
    subprocess.Popen(
        [
            "powershell.exe",
            "-NoProfile",
            "-ExecutionPolicy",
            "Bypass",
            "-WindowStyle",
            "Hidden",
            "-File",
            str(ps1_path),
            "-JobPath",
            str(job_path),
        ],
        creationflags=CREATE_NO_WINDOW | CREATE_NEW_PROCESS_GROUP,
        close_fds=True,
    )
