#!/usr/bin/env python3
"""
Portable Linux fix for Genshin Impact launched via native Epic Games Launcher v2 (EGLv2).

Fixes:
  1. Launch failure (HoYoKProtect.sys c0000355 / initDriver Failed Error [4,643,0])
     and orphaned HYPHelper wineserver -w deadlocks by patching EGLv2's GE-Proton
     `proton` launcher script cleanly and reversibly.
  2. In-game Epic purchase failure (EOS_NotConfigured / Epic Checkout Error: 14)
     by installing the Windows EOS Overlay (unauthenticated via Legendary) and
     registering HKCU\\Software\\Epic Games\\EOS\\OverlayPath in the game Wine prefix.

Zero external Python dependencies (Python 3.8+ standard library only).
"""

import argparse
import json
import os
import platform
import py_compile
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Dict, List, Optional, Tuple


DEFAULT_ARTIFACT_ID = "41869934302e4b8cafac2d3c0e7c293d"
GENSHIN_NAMESPACE = "879b0d8776ab46a59a129983ba78f0ce"

MARKER_VERSION = "v1"
IMP_START = "# >>> GENSHIN-EPIC-LINUX-FIX v1 (IMPORTS) <<<"
IMP_END = "# <<< GENSHIN-EPIC-LINUX-FIX v1 (IMPORTS) <<<"
METH_START = "    # >>> GENSHIN-EPIC-LINUX-FIX v1 (METHODS) <<<"
METH_END = "    # <<< GENSHIN-EPIC-LINUX-FIX v1 (METHODS) <<<"
RUN_START = "        # >>> GENSHIN-EPIC-LINUX-FIX v1 (RUN) <<<"
RUN_END = "        # <<< GENSHIN-EPIC-LINUX-FIX v1 (RUN) <<<"
WAIT_START = "    # >>> GENSHIN-EPIC-LINUX-FIX v1 (WAITFOREXITANDRUN) <<<"
WAIT_END = "    # <<< GENSHIN-EPIC-LINUX-FIX v1 (WAITFOREXITANDRUN) <<<"

BACKUP_SUFFIX = ".bak-before-genshin-epic-fix"
LEGACY_PROTON_BACKUP_SUFFIX = ".bak-before-hoyo-keepalive"
LEGACY_REG_BACKUP_SUFFIX = ".bak-before-eos-overlay"

LEGENDARY_URLS = {
    "x86_64": [
        "https://github.com/Heroic-Games-Launcher/legendary/releases/latest/download/legendary_linux_x86_64",
        "https://github.com/legendary-gl/legendary/releases/latest/download/legendary_linux_x64",
    ],
    "arm64": [
        "https://github.com/Heroic-Games-Launcher/legendary/releases/latest/download/legendary_linux_arm64",
        "https://github.com/legendary-gl/legendary/releases/latest/download/legendary_linux_arm64",
    ],
}


PROTON_METHODS_BLOCK = f"""{METH_START}
    def _hoyo_running(self, include_launcher_epic=False):
        target_prefix = os.path.normpath(g_compatdata.prefix_dir)
        my_pid = os.getpid()
        my_uid = os.getuid()
        wine_exes = ("wine", "wine64", "wine-preloader", "wine64-preloader")
        if include_launcher_epic:
            hoyo_re = re.compile(
                r'(?:^|[\\\\/"\\s])(launcher_epic|hysafemode|hyp|hypworker|hyupdater|genshinimpact|yuanshen)\\.exe(?:$|["\\s])'
            )
        else:
            hoyo_re = re.compile(
                r'(?:^|[\\\\/"\\s])(hysafemode|hyp|hypworker|hyupdater|genshinimpact|yuanshen)\\.exe(?:$|["\\s])'
            )
        try:
            proc_entries = os.listdir("/proc")
        except OSError:
            return False

        for entry in proc_entries:
            if not entry.isdigit():
                continue
            pid = int(entry)
            if pid == my_pid:
                continue
            proc_dir = "/proc/" + entry
            try:
                if os.stat(proc_dir).st_uid != my_uid:
                    continue
                exe_base = os.path.basename(os.readlink(proc_dir + "/exe"))
                if exe_base not in wine_exes:
                    continue
                wp_match = False
                with open(proc_dir + "/environ", "rb") as ef:
                    for env_entry in ef.read().split(b"\\x00"):
                        if env_entry.startswith(b"WINEPREFIX="):
                            wp = env_entry[len(b"WINEPREFIX="):].decode("utf-8", errors="ignore")
                            wp_match = (os.path.normpath(wp) == target_prefix)
                            break
                if not wp_match:
                    continue
                with open(proc_dir + "/cmdline", "rb") as cf:
                    raw_cmd = cf.read()
            except OSError:
                continue
            if not raw_cmd:
                continue

            cmdline = raw_cmd.decode("utf-8", errors="ignore").replace("\\x00", " ").lower()
            if hoyo_re.search(cmdline):
                return True
        return False

    def _reap_stale_hoyo_wineserver(self, wait_timeout=3.0, wait_if_active=False):
        ws_wait = subprocess.Popen(
            [g_proton.wineserver_bin, "-w"],
            env=self.env,
            stderr=self.log_file,
            stdout=self.log_file,
        )
        try:
            try:
                ws_wait.wait(timeout=wait_timeout)
                return
            except subprocess.TimeoutExpired:
                pass

            if not self._hoyo_running(include_launcher_epic=True):
                time.sleep(0.5)
                if ws_wait.poll() is None and not self._hoyo_running(include_launcher_epic=True):
                    subprocess.call(
                        [g_proton.wineserver_bin, "-k"],
                        env=self.env,
                        stderr=self.log_file,
                        stdout=self.log_file,
                    )
                    try:
                        ws_wait.wait(timeout=5)
                    except subprocess.TimeoutExpired:
                        pass
            elif wait_if_active:
                ws_wait.wait()
        finally:
            if ws_wait.poll() is None:
                ws_wait.terminate()
                try:
                    ws_wait.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    ws_wait.kill()
                    ws_wait.wait()

    def _run_hoyo_epic_with_steam_keepalive(self, adverb, argv):
        self.env.setdefault("WINE_DISABLE_VULKAN_OPWR", "1")
        temp_dir = os.path.join(g_compatdata.prefix_dir, "drive_c", "windows", "temp")
        os.makedirs(temp_dir, exist_ok=True)
        vbs_path = os.path.join(temp_dir, "egl_steam_keepalive.vbs")
        run_flag = os.path.join(temp_dir, "egl_steam_keepalive.run")

        vbs_content = (
            'Set fso = CreateObject("Scripting.FileSystemObject")\\r\\n'
            'Do While fso.FileExists("C:\\\\windows\\\\temp\\\\egl_steam_keepalive.run")\\r\\n'
            '    WScript.Sleep 500\\r\\n'
            'Loop\\r\\n'
        )
        with open(vbs_path, "wb") as f:
            f.write(vbs_content.encode("ascii"))
        with open(run_flag, "wb"):
            pass

        stop_requested = False

        def _handle_stop(_signum, _frame):
            nonlocal stop_requested
            stop_requested = True

        prev_sigterm = signal.signal(signal.SIGTERM, _handle_stop)
        prev_sigint = signal.signal(signal.SIGINT, _handle_stop)
        keepalive_proc = None
        rc = 0
        try:
            keepalive_proc = subprocess.Popen(
                adverb + argv + [
                    "c:\\\\windows\\\\system32\\\\wscript.exe",
                    "//B",
                    "c:\\\\windows\\\\temp\\\\egl_steam_keepalive.vbs",
                ],
                env=self.env,
                stderr=self.log_file,
                stdout=self.log_file,
            )
            time.sleep(0.5)
            extra = getattr(self, "cmdlineappend", [])
            rc = self.run_proc(adverb + argv + sys.argv[2:] + extra)

            empty_streak = 0
            while not stop_requested and keepalive_proc.poll() is None:
                if self._hoyo_running():
                    empty_streak = 0
                else:
                    empty_streak += 1
                    if empty_streak >= 6:
                        break
                time.sleep(1.0)
        finally:
            try:
                os.remove(run_flag)
            except OSError:
                pass
            if keepalive_proc is not None:
                try:
                    keepalive_proc.wait(timeout=4)
                except subprocess.TimeoutExpired:
                    keepalive_proc.terminate()
                    try:
                        keepalive_proc.wait(timeout=2)
                    except subprocess.TimeoutExpired:
                        keepalive_proc.kill()
                        keepalive_proc.wait()
            if not self._hoyo_running(include_launcher_epic=True):
                self._reap_stale_hoyo_wineserver(wait_timeout=3.0, wait_if_active=False)
            signal.signal(signal.SIGTERM, prev_sigterm)
            signal.signal(signal.SIGINT, prev_sigint)
        return rc
{METH_END}"""


def info(msg: str) -> None:
    print(f"[INFO] {msg}")


def ok(msg: str) -> None:
    print(f"[ OK ] {msg}")


def warn(msg: str) -> None:
    print(f"[WARN] {msg}", file=sys.stderr)


def err(msg: str) -> None:
    print(f"[ERR ] {msg}", file=sys.stderr)


def atomic_write_text(path: Path, text: str, mode: Optional[int] = None) -> None:
    parent = path.parent
    parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=f".{path.name}.tmp.", dir=str(parent))
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
        if mode is not None:
            os.chmod(tmp_path, mode)
        elif path.exists():
            os.chmod(tmp_path, stat.S_IMODE(path.stat().st_mode))
        os.replace(tmp_path, path)
    finally:
        if tmp_path.exists():
            try:
                tmp_path.unlink()
            except OSError:
                pass


def detect_eglv2_dir(explicit: Optional[str]) -> Optional[Path]:
    if explicit:
        return Path(explicit).expanduser().resolve()
    candidates: List[Path] = []
    xdg_data = os.environ.get("XDG_DATA_HOME", "").strip()
    if xdg_data:
        candidates.append(Path(xdg_data).expanduser() / "com.epicgames.eglv2")
    home = Path.home()
    candidates.append(home / ".local" / "share" / "com.epicgames.eglv2")
    candidates.append(home / ".var" / "app" / "com.epicgames.eglv2" / "data" / "com.epicgames.eglv2")
    for c in candidates:
        if c.is_dir():
            return c.resolve()
    return candidates[0].resolve()


def detect_genshin_artifact_id(eglv2_dir: Path) -> Tuple[str, Optional[Path]]:
    jsonl_path = eglv2_dir / "installations.jsonl"
    if jsonl_path.is_file():
        matched_artifact = None
        matched_game_dir = None
        try:
            with jsonl_path.open("r", encoding="utf-8", errors="ignore") as f:
                for line in f:
                    line = line.strip()
                    if not line:
                        continue
                    try:
                        rec = json.loads(line)
                    except json.JSONDecodeError:
                        continue
                    if not isinstance(rec, dict):
                        continue
                    ns = str(rec.get("namespace", "")).strip().lower()
                    exe = str(rec.get("launchExecutable", "")).replace("\\", "/").rsplit("/", 1)[-1].lower()
                    art = str(rec.get("artifactId", "")).strip()
                    if art and (exe == "launcher_epic.exe" or ns == GENSHIN_NAMESPACE):
                        matched_artifact = art
                        gdir = rec.get("dir")
                        if gdir:
                            matched_game_dir = Path(str(gdir))
        except OSError:
            pass
        if matched_artifact:
            return matched_artifact, matched_game_dir
    return DEFAULT_ARTIFACT_ID, None


def detect_proton_scripts(eglv2_dir: Path, explicit_protons: Optional[List[str]]) -> List[Path]:
    found: List[Path] = []
    seen = set()
    if explicit_protons:
        for item in explicit_protons:
            p = Path(item).expanduser().resolve()
            cand = (p / "proton") if p.is_dir() else p
            if cand.is_file() and cand not in seen:
                found.append(cand)
                seen.add(cand)
        return found

    runtime_root = eglv2_dir / "compat" / "runtime"
    if runtime_root.is_dir():
        for entry in sorted(runtime_root.iterdir()):
            if not entry.is_dir():
                continue
            cand = (entry / "proton").resolve()
            if cand.is_file() and cand not in seen:
                try:
                    head = cand.read_text(encoding="utf-8", errors="ignore")[:512]
                except OSError:
                    continue
                if "Session" in head or "python" in head.lower():
                    found.append(cand)
                    seen.add(cand)
                else:
                    found.append(cand)
                    seen.add(cand)
    return found


def is_valid_overlay_dir(path: Path) -> bool:
    return (
        path.is_dir()
        and (path / "EOSOVH-Win64-Shipping.dll").is_file()
        and (path / "EOSOverlayRenderer-Win64-Shipping.exe").is_file()
    )


def find_existing_overlay_dir(eglv2_dir: Path, explicit_overlay: Optional[str]) -> Optional[Path]:
    if explicit_overlay:
        p = Path(explicit_overlay).expanduser().resolve()
        return p if is_valid_overlay_dir(p) else None

    home = Path.home()
    candidates = [
        eglv2_dir / "tools" / "eos_overlay",
        home / ".config" / "heroic" / "tools" / "eos_overlay",
        home / ".var" / "app" / "com.heroicgameslauncher.hgl" / "config" / "heroic" / "tools" / "eos_overlay",
    ]
    for c in candidates:
        if is_valid_overlay_dir(c):
            return c.resolve()
    return None


def find_existing_legendary(eglv2_dir: Path) -> Optional[Path]:
    which_leg = shutil.which("legendary")
    if which_leg:
        return Path(which_leg).resolve()

    home = Path.home()
    candidates = [
        eglv2_dir / "tools" / "legendary",
        Path("/usr/lib/heroic-games-launcher/app.asar.unpacked/build/bin/x64/linux/legendary"),
        Path("/opt/Heroic/resources/app.asar.unpacked/build/bin/x64/linux/legendary"),
        home / ".local/share/flatpak/app/com.heroicgameslauncher.hgl/current/active/files/bin/legendary",
        Path("/var/lib/flatpak/app/com.heroicgameslauncher.hgl/current/active/files/bin/legendary"),
    ]
    for c in candidates:
        if c.is_file() and os.access(c, os.X_OK):
            return c.resolve()
    return None


def download_legendary(dest_path: Path, dry_run: bool = False) -> Path:
    machine = platform.machine().lower()
    if machine in ("x86_64", "amd64"):
        urls = LEGENDARY_URLS["x86_64"]
    elif machine in ("aarch64", "arm64"):
        urls = LEGENDARY_URLS["arm64"]
    else:
        raise RuntimeError(f"Unsupported CPU architecture for prebuilt Legendary binary: {machine}")

    if dry_run:
        info(f"[dry-run] Would download standalone Legendary binary ({machine}) to {dest_path}")
        return dest_path

    dest_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = dest_path.with_suffix(".part")
    last_err: Optional[Exception] = None

    for url in urls:
        info(f"Downloading standalone Legendary CLI: {url}")
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "genshin-epic-linux-fix/1.0"})
            with urllib.request.urlopen(req, timeout=60) as resp, tmp_path.open("wb") as out:
                shutil.copyfileobj(resp, out)
            if tmp_path.stat().st_size < 100_000:
                raise RuntimeError("Downloaded Legendary binary looks unexpectedly small")
            os.chmod(tmp_path, 0o755)
            os.replace(tmp_path, dest_path)
            ok(f"Downloaded Legendary CLI to {dest_path}")
            return dest_path
        except (urllib.error.URLError, urllib.error.HTTPError, OSError, RuntimeError) as exc:
            last_err = exc
            if tmp_path.exists():
                try:
                    tmp_path.unlink()
                except OSError:
                    pass

    raise RuntimeError(f"Failed to download Legendary CLI: {last_err}")


def install_eos_overlay(eglv2_dir: Path, target_dir: Path, dry_run: bool = False) -> Path:
    legendary_bin = find_existing_legendary(eglv2_dir)
    if legendary_bin is None:
        legendary_bin = download_legendary(eglv2_dir / "tools" / "legendary", dry_run=dry_run)
    else:
        info(f"Using Legendary CLI: {legendary_bin}")

    cfg_dir = eglv2_dir / "tools" / "legendary_cfg"
    if dry_run:
        info(f"[dry-run] Would run: LEGENDARY_CONFIG_PATH={cfg_dir} {legendary_bin} -y eos-overlay install --path {target_dir}")
        return target_dir

    cfg_dir.mkdir(parents=True, exist_ok=True)
    target_dir.parent.mkdir(parents=True, exist_ok=True)
    env = os.environ.copy()
    env["LEGENDARY_CONFIG_PATH"] = str(cfg_dir)

    info(f"Installing Windows EOS Overlay into {target_dir} (~247 MB download, no Epic login required)...")
    res = subprocess.run(
        [str(legendary_bin), "-y", "eos-overlay", "install", "--path", str(target_dir)],
        env=env,
        check=False,
    )
    if res.returncode != 0:
        raise RuntimeError(f"legendary eos-overlay install failed with exit code {res.returncode}")

    if not is_valid_overlay_dir(target_dir):
        raise RuntimeError(f"EOS Overlay install completed, but required DLL/EXE files were not found in {target_dir}")

    ok(f"EOS Overlay installed at {target_dir}")
    return target_dir.resolve()


def list_prefix_processes(prefix_dir: Path) -> List[Tuple[int, str, str, str]]:
    """Return list of (pid, exe_base, comm, cmdline) for Wine processes using prefix_dir."""
    norm_pfx = os.path.normpath(str(prefix_dir))
    my_uid = os.getuid()
    results: List[Tuple[int, str, str, str]] = []
    try:
        entries = os.listdir("/proc")
    except OSError:
        return results

    for entry in entries:
        if not entry.isdigit():
            continue
        pid = int(entry)
        pdir = f"/proc/{entry}"
        try:
            if os.stat(pdir).st_uid != my_uid:
                continue
            with open(pdir + "/environ", "rb") as ef:
                wp_match = False
                for kv in ef.read().split(b"\x00"):
                    if kv.startswith(b"WINEPREFIX="):
                        wp = kv[len(b"WINEPREFIX="):].decode("utf-8", errors="ignore")
                        wp_match = (os.path.normpath(wp) == norm_pfx)
                        break
                if not wp_match:
                    continue
            try:
                exe_base = os.path.basename(os.readlink(pdir + "/exe"))
            except OSError:
                exe_base = ""
            try:
                with open(pdir + "/comm", "r", encoding="utf-8", errors="ignore") as cf:
                    comm = cf.read().strip()
            except OSError:
                comm = ""
            try:
                with open(pdir + "/cmdline", "rb") as cmdf:
                    cmdline = cmdf.read().decode("utf-8", errors="ignore").replace("\x00", " ").strip()
            except OSError:
                cmdline = ""
            results.append((pid, exe_base, comm, cmdline))
        except OSError:
            continue
    return results


def has_active_hoyo_process(procs: List[Tuple[int, str, str, str]]) -> bool:
    wine_exes = ("wine", "wine64", "wine-preloader", "wine64-preloader")
    active_re = re.compile(
        r'(?:^|[\\/"\s])(launcher_epic|hysafemode|hyp|hypworker|hyupdater|genshinimpact|yuanshen)\.exe(?:$|["\s])'
    )
    for _pid, exe_base, _comm, cmdline in procs:
        if exe_base in wine_exes and active_re.search(cmdline.lower()):
            return True
    return False


def ensure_prefix_quiescent(prefix_dir: Path, proton_scripts: List[Path], dry_run: bool = False) -> None:
    procs = list_prefix_processes(prefix_dir)
    if not procs:
        return

    if has_active_hoyo_process(procs):
        raise RuntimeError(
            "Genshin Impact / HoYoPlay / launcher_epic.exe is currently running in this prefix. "
            "Please close the game and launcher completely before editing the Wine registry."
        )

    ws_bin: Optional[Path] = None
    for pscript in proton_scripts:
        cand = pscript.parent / "files" / "bin" / "wineserver"
        if cand.is_file() and os.access(cand, os.X_OK):
            ws_bin = cand
            break

    if dry_run:
        info(f"[dry-run] Would stop {len(procs)} idle/orphaned Wine process(es) in {prefix_dir} before editing user.reg")
        return

    if ws_bin is not None:
        warn(f"Stopping {len(procs)} idle/orphaned Wine process(es) in prefix before editing user.reg...")
        env = os.environ.copy()
        env["WINEPREFIX"] = str(prefix_dir)
        subprocess.run([str(ws_bin), "-k"], env=env, check=False, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        time.sleep(1.5)
        procs = list_prefix_processes(prefix_dir)

    if procs:
        raise RuntimeError(
            f"Prefix {prefix_dir} still has running Wine/Proton processes ({[p[0] for p in procs]}). "
            "Close them and re-run."
        )


def _reg_escape(val: str) -> str:
    return val.replace("\\", "\\\\").replace('"', '\\"')


def _reg_unescape(val: str) -> str:
    out: List[str] = []
    i = 0
    while i < len(val):
        if val[i] == "\\" and i + 1 < len(val):
            out.append(val[i + 1])
            i += 2
        else:
            out.append(val[i])
            i += 1
    return "".join(out)


def read_user_reg_overlay_path(user_reg: Path) -> Optional[str]:
    if not user_reg.is_file():
        return None
    sec_re = re.compile(r"^\[Software\\\\Epic Games\\\\EOS\](?:\s+\d+)?\s*$", re.IGNORECASE)
    any_sec_re = re.compile(r"^\[")
    key_re = re.compile(r'^"OverlayPath"="(.*)"\s*$', re.IGNORECASE)
    in_sec = False
    for line in user_reg.read_text(encoding="utf-8", errors="ignore").splitlines():
        if any_sec_re.match(line):
            in_sec = bool(sec_re.match(line))
            continue
        if in_sec:
            m = key_re.match(line)
            if m:
                return _reg_unescape(m.group(1))
    return None


def set_user_reg_overlay_path(user_reg: Path, overlay_dir: Path, dry_run: bool = False) -> bool:
    """Set HKCU\\Software\\Epic Games\\EOS\\OverlayPath cleanly in user.reg. Returns True if changed."""
    desired_win = "Z:" + overlay_dir.resolve().as_posix()
    current = read_user_reg_overlay_path(user_reg)
    if current == desired_win:
        info(f"user.reg already has OverlayPath={desired_win}")
        return False

    if dry_run:
        info(f"[dry-run] Would set OverlayPath=\"{desired_win}\" in {user_reg}")
        return True

    bak_path = user_reg.with_name(user_reg.name + BACKUP_SUFFIX)
    legacy_bak = user_reg.with_name(user_reg.name + LEGACY_REG_BACKUP_SUFFIX)
    if not bak_path.exists() and not legacy_bak.exists():
        shutil.copy2(user_reg, bak_path)
        info(f"Created registry backup: {bak_path}")

    lines = user_reg.read_text(encoding="utf-8", errors="ignore").splitlines(keepends=True)
    sec_re = re.compile(r"^\[Software\\\\Epic Games\\\\EOS\](?:\s+\d+)?\r?\n?$", re.IGNORECASE)
    any_sec_re = re.compile(r"^\[")
    key_re = re.compile(r'^"OverlayPath"=.*$', re.IGNORECASE)
    escaped_val = _reg_escape(desired_win)
    new_key_line = f'"OverlayPath"="{escaped_val}"\n'

    sec_start: Optional[int] = None
    sec_end = len(lines)
    for idx, line in enumerate(lines):
        if any_sec_re.match(line):
            if sec_start is not None:
                sec_end = idx
                break
            if sec_re.match(line):
                sec_start = idx

    if sec_start is not None:
        replaced = False
        new_sec: List[str] = []
        for idx in range(sec_start, sec_end):
            line = lines[idx]
            if idx > sec_start and key_re.match(line.rstrip("\r\n")):
                if not replaced:
                    new_sec.append(new_key_line)
                    replaced = True
            else:
                new_sec.append(line)
        if not replaced:
            insert_at = 1
            if insert_at < len(new_sec) and new_sec[insert_at].startswith("#time="):
                insert_at = 2
            new_sec.insert(insert_at, new_key_line)
        updated_lines = lines[:sec_start] + new_sec + lines[sec_end:]
    else:
        unix_ts = int(time.time())
        filetime = int((time.time() + 11644473600) * 10_000_000)
        suffix: List[str] = []
        if lines and not lines[-1].endswith("\n"):
            suffix.append("\n")
        if lines and lines[-1].strip() != "":
            suffix.append("\n")
        suffix.extend([
            f"[Software\\\\Epic Games\\\\EOS] {unix_ts}\n",
            f"#time={filetime:x}\n",
            new_key_line,
        ])
        updated_lines = lines + suffix

    atomic_write_text(user_reg, "".join(updated_lines))
    ok(f"Enabled EOS Overlay in {user_reg} -> OverlayPath={desired_win}")
    return True


def remove_user_reg_overlay_path(user_reg: Path, dry_run: bool = False) -> bool:
    if not user_reg.is_file():
        return False
    current = read_user_reg_overlay_path(user_reg)
    if current is None:
        return False
    if dry_run:
        info(f"[dry-run] Would remove OverlayPath from {user_reg}")
        return True

    lines = user_reg.read_text(encoding="utf-8", errors="ignore").splitlines(keepends=True)
    sec_re = re.compile(r"^\[Software\\\\Epic Games\\\\EOS\](?:\s+\d+)?\r?\n?$", re.IGNORECASE)
    any_sec_re = re.compile(r"^\[")
    key_re = re.compile(r'^"OverlayPath"=.*$', re.IGNORECASE)

    out_lines: List[str] = []
    i = 0
    while i < len(lines):
        if sec_re.match(lines[i]):
            j = i + 1
            while j < len(lines) and not any_sec_re.match(lines[j]):
                j += 1
            body = [ln for ln in lines[i + 1 : j] if not key_re.match(ln.rstrip("\r\n"))]
            non_meta = [ln for ln in body if ln.strip() and not ln.startswith("#time=")]
            if non_meta:
                out_lines.append(lines[i])
                out_lines.extend(body)
            else:
                # Section is now empty; omit section and avoid extra trailing blank line
                if out_lines and out_lines[-1].strip() == "":
                    out_lines.pop()
            i = j
        else:
            out_lines.append(lines[i])
            i += 1

    atomic_write_text(user_reg, "".join(out_lines))
    ok(f"Removed OverlayPath from {user_reg}")
    return True


def strip_marker_block(text: str, start_marker: str, end_marker: str) -> str:
    pattern = re.compile(
        r"^[ \t]*" + re.escape(start_marker.strip()) + r".*?^[ \t]*" + re.escape(end_marker.strip()) + r"\n?",
        re.MULTILINE | re.DOTALL,
    )
    return pattern.sub("", text)


def get_proton_patch_state(proton_path: Path) -> str:
    """Return 'v1', 'legacy', 'unpatched', or 'missing'."""
    if not proton_path.is_file():
        return "missing"
    text = proton_path.read_text(encoding="utf-8", errors="ignore")
    if IMP_START in text and METH_START in text and RUN_START in text and WAIT_START in text:
        return "v1"
    if "_run_hoyo_epic_with_steam_keepalive" in text:
        return "legacy"
    return "unpatched"


def patch_proton_script(proton_path: Path, force: bool = False, dry_run: bool = False) -> str:
    """
    Patch GE-Proton `proton` launcher script.
    Returns one of: 'patched', 'already_patched', 'legacy_present'.
    """
    state = get_proton_patch_state(proton_path)
    if state == "v1" and not force:
        info(f"Proton already patched ({MARKER_VERSION}): {proton_path}")
        return "already_patched"
    if state == "legacy" and not force:
        info(f"Proton already has legacy HoYo keepalive patch: {proton_path} (use --force to upgrade to {MARKER_VERSION})")
        return "legacy_present"

    orig_mode = stat.S_IMODE(proton_path.stat().st_mode)
    bak_path = proton_path.with_name(proton_path.name + BACKUP_SUFFIX)
    legacy_bak = proton_path.with_name(proton_path.name + LEGACY_PROTON_BACKUP_SUFFIX)

    if force and state != "unpatched":
        if bak_path.is_file():
            text = bak_path.read_text(encoding="utf-8")
        elif legacy_bak.is_file():
            text = legacy_bak.read_text(encoding="utf-8")
        elif state == "v1":
            raise RuntimeError(
                f"Cannot --force re-patch {proton_path} cleanly without backup; run --uninstall first or check {proton_path}"
            )
        else:
            raise RuntimeError(
                f"Legacy patch found in {proton_path} with no backup file; refusing to double-patch."
            )
    else:
        text = proton_path.read_text(encoding="utf-8")

    # 1. Import signal cleanly if needed
    has_import_signal = bool(re.search(r"^\s*import\s+signal\b", text, re.MULTILINE))
    if not has_import_signal:
        imp_block = f"{IMP_START}\nimport signal\n{IMP_END}\n"
        anchor_re = re.compile(r"^(import\s+(?:time|sys|os)\s*\n)", re.MULTILINE)
        text, imp_count = anchor_re.subn(r"\1" + imp_block, text, count=1)
        if imp_count != 1:
            raise RuntimeError(f"Could not locate import block in {proton_path}")

    # 2. Insert Session helper methods right before Session.run(self)
    run_def_re = re.compile(r"^([ \t]*def run\(self\):\s*\n)", re.MULTILINE)
    text, def_count = run_def_re.subn(lambda m: PROTON_METHODS_BLOCK + "\n\n" + m.group(1), text, count=1)
    if def_count != 1:
        raise RuntimeError(f"Could not uniquely locate 'def run(self):' in {proton_path}")

    # 3. Wrap Session.run() invocation only for launcher_epic.exe with steam.exe
    run_call_re = re.compile(
        r"^([ \t]*)rc = self\.run_proc\((adverb \+ argv \+ sys\.argv\[2:\](?: \+ self\.cmdlineappend)?)\)\s*\n",
        re.MULTILINE,
    )

    def _replace_run_call(m: re.Match) -> str:
        indent = m.group(1)
        call_expr = m.group(2)
        return (
            f"{RUN_START}\n"
            f"{indent}target_exe_base = sys.argv[2].replace('\\\\', '/').rsplit('/', 1)[-1].lower() if len(sys.argv) >= 3 else ''\n"
            f"{indent}hoyo_epic_keepalive = (\n"
            f"{indent}    not umu_without_steam\n"
            f"{indent}    and target_exe_base == 'launcher_epic.exe'\n"
            f"{indent}    and len(argv) > 0\n"
            f"{indent}    and argv[-1].lower().endswith('steam.exe')\n"
            f"{indent})\n"
            f"{indent}if hoyo_epic_keepalive:\n"
            f"{indent}    rc = self._run_hoyo_epic_with_steam_keepalive(adverb, argv)\n"
            f"{indent}else:\n"
            f"{indent}    rc = self.run_proc({call_expr})\n"
            f"{RUN_END}\n"
        )

    text, call_count = run_call_re.subn(_replace_run_call, text, count=1)
    if call_count != 1:
        raise RuntimeError(f"Could not uniquely locate 'rc = self.run_proc(...)' inside Session.run in {proton_path}")

    # 4. Wrap waitforexitandrun wineserver -w to reap stale wedged wineservers for launcher_epic.exe
    wait_re = re.compile(
        r'^([ \t]*)elif sys\.argv\[1\] == ["\']waitforexitandrun["\']:\s*\n'
        r'(?:[ \t]*#.*\n)*'
        r'([ \t]*)g_session\.run_proc\(\[g_proton\.wineserver_bin,\s*["\']-w["\']\]\)\s*\n',
        re.MULTILINE,
    )

    def _replace_wait(m: re.Match) -> str:
        elif_indent = m.group(1)
        body_indent = m.group(2)
        return (
            f"{elif_indent}elif sys.argv[1] == \"waitforexitandrun\":\n"
            f"{body_indent}# >>> GENSHIN-EPIC-LINUX-FIX {MARKER_VERSION} (WAITFOREXITANDRUN) <<<\n"
            f"{body_indent}_hoyo_target_exe = sys.argv[2].replace('\\\\', '/').rsplit('/', 1)[-1].lower() if len(sys.argv) >= 3 else ''\n"
            f"{body_indent}if _hoyo_target_exe == 'launcher_epic.exe':\n"
            f"{body_indent}    _hoyo_run_flag = os.path.join(g_compatdata.prefix_dir, 'drive_c', 'windows', 'temp', 'egl_steam_keepalive.run')\n"
            f"{body_indent}    _hoyo_ws_timeout = 8.0 if os.path.exists(_hoyo_run_flag) else 3.0\n"
            f"{body_indent}    g_session._reap_stale_hoyo_wineserver(wait_timeout=_hoyo_ws_timeout, wait_if_active=True)\n"
            f"{body_indent}else:\n"
            f"{body_indent}    g_session.run_proc([g_proton.wineserver_bin, \"-w\"])\n"
            f"{body_indent}# <<< GENSHIN-EPIC-LINUX-FIX {MARKER_VERSION} (WAITFOREXITANDRUN) <<<\n"
        )

    text, wait_count = wait_re.subn(_replace_wait, text, count=1)
    if wait_count != 1:
        raise RuntimeError(f"Could not uniquely locate 'waitforexitandrun' wineserver -w block in {proton_path}")

    if dry_run:
        with tempfile.NamedTemporaryFile("w", encoding="utf-8", suffix=".py", delete=True) as tf:
            tf.write(text)
            tf.flush()
            py_compile.compile(tf.name, doraise=True)
        info(f"[dry-run] Validated patched Proton syntax; would write {proton_path}")
        return "patched"

    if not bak_path.exists() and not legacy_bak.exists():
        shutil.copy2(proton_path, bak_path)
        info(f"Created Proton backup: {bak_path}")

    fd, tmp_name = tempfile.mkstemp(prefix=f".{proton_path.name}.tmp.", dir=str(proton_path.parent))
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
        py_compile.compile(str(tmp_path), doraise=True)
        os.chmod(tmp_path, orig_mode)
        os.replace(tmp_path, proton_path)
    finally:
        if tmp_path.exists():
            try:
                tmp_path.unlink()
            except OSError:
                pass

    ok(f"Patched Proton runtime: {proton_path}")
    return "patched"


def unpatch_proton_script(proton_path: Path, dry_run: bool = False) -> bool:
    bak_path = proton_path.with_name(proton_path.name + BACKUP_SUFFIX)
    legacy_bak = proton_path.with_name(proton_path.name + LEGACY_PROTON_BACKUP_SUFFIX)
    state = get_proton_patch_state(proton_path)

    if state == "unpatched" and not bak_path.exists() and not legacy_bak.exists():
        return False

    if bak_path.is_file():
        if dry_run:
            info(f"[dry-run] Would restore {proton_path} from {bak_path}")
            return True
        orig_mode = stat.S_IMODE(bak_path.stat().st_mode)
        shutil.copy2(bak_path, proton_path)
        os.chmod(proton_path, orig_mode)
        bak_path.unlink()
        ok(f"Restored original Proton from backup: {proton_path}")
        return True

    if state == "legacy" and legacy_bak.is_file():
        if dry_run:
            info(f"[dry-run] Would restore {proton_path} from {legacy_bak}")
            return True
        orig_mode = stat.S_IMODE(legacy_bak.stat().st_mode)
        shutil.copy2(legacy_bak, proton_path)
        os.chmod(proton_path, orig_mode)
        legacy_bak.unlink()
        ok(f"Restored original Proton from legacy backup: {proton_path}")
        return True

    if state == "v1":
        if dry_run:
            info(f"[dry-run] Would strip {MARKER_VERSION} markers from {proton_path}")
            return True
        text = proton_path.read_text(encoding="utf-8")
        text = strip_marker_block(text, IMP_START, IMP_END)
        text = strip_marker_block(text, METH_START, METH_END)
        # Restore RUN block line
        run_block_re = re.compile(
            r"^[ \t]*" + re.escape(RUN_START.strip()) + r".*?^[ \t]*" + re.escape(RUN_END.strip()) + r"\n?",
            re.MULTILINE | re.DOTALL,
        )
        text = run_block_re.sub(
            "        rc = self.run_proc(adverb + argv + sys.argv[2:] + self.cmdlineappend)\n",
            text,
            count=1,
        )
        wait_block_re = re.compile(
            r"^[ \t]*" + re.escape(WAIT_START.strip()) + r".*?^[ \t]*" + re.escape(WAIT_END.strip()) + r"\n?",
            re.MULTILINE | re.DOTALL,
        )
        text = wait_block_re.sub(
            '        #wait for wineserver to shut down\n        g_session.run_proc([g_proton.wineserver_bin, "-w"])\n',
            text,
            count=1,
        )
        atomic_write_text(proton_path, text)
        py_compile.compile(str(proton_path), doraise=True)
        ok(f"Stripped patch markers from {proton_path}")
        return True

    warn(f"Cannot safely uninstall {state} patch from {proton_path} (no backup found).")
    return False


def clear_stale_hyp_exception_count(prefix_dir: Path, dry_run: bool = False) -> None:
    exc_file = (
        prefix_dir
        / "drive_c"
        / "users"
        / "steamuser"
        / "AppData"
        / "Roaming"
        / "Cognosphere"
        / "HYP"
        / "standalone"
        / "1_3"
        / "hk4e_global"
        / "8fANlj5K7I"
        / "crash"
        / ".HYP.exe.exception_count"
    )
    if exc_file.is_file():
        if dry_run:
            info(f"[dry-run] Would remove stale crash counter: {exc_file}")
        else:
            exc_file.unlink()
            info(f"Cleared stale HoYoPlay crash counter: {exc_file}")


def cmd_status(
    eglv2_dir: Path,
    artifact_id: str,
    game_dir: Optional[Path],
    prefix_dir: Path,
    proton_scripts: List[Path],
    overlay_dir: Optional[Path],
) -> int:
    print("=== Genshin Impact (EGLv2) Linux Fix Status ===")
    print(f"EGLv2 dir    : {eglv2_dir} ({'exists' if eglv2_dir.is_dir() else 'MISSING'})")
    print(f"Artifact ID  : {artifact_id}")
    if game_dir:
        print(f"Game dir     : {game_dir}")
    print(f"Wine prefix  : {prefix_dir} ({'exists' if prefix_dir.is_dir() else 'not created yet'})")

    if not proton_scripts:
        print("Proton script: [MISSING] None found under compat/runtime")
    else:
        for p in proton_scripts:
            st = get_proton_patch_state(p)
            label = {
                "v1": f"[OK] Patched ({MARKER_VERSION})",
                "legacy": "[OK] Patched (legacy manual keepalive)",
                "unpatched": "[MISSING] Not patched",
                "missing": "[MISSING] File missing",
            }[st]
            print(f"Proton script: {label} -> {p}")

    existing_ovl = overlay_dir if (overlay_dir and is_valid_overlay_dir(overlay_dir)) else find_existing_overlay_dir(eglv2_dir, None)
    if existing_ovl:
        print(f"EOS Overlay  : [OK] Installed at {existing_ovl}")
    else:
        print("EOS Overlay  : [MISSING] Not installed yet")

    user_reg = prefix_dir / "user.reg"
    reg_ovl = read_user_reg_overlay_path(user_reg)
    if reg_ovl:
        linux_target = Path("/" + reg_ovl[2:].lstrip("/")) if reg_ovl.lower().startswith("z:/") else None
        if linux_target and is_valid_overlay_dir(linux_target):
            print(f"Prefix reg   : [OK] OverlayPath={reg_ovl}")
        else:
            print(f"Prefix reg   : [WARN] OverlayPath={reg_ovl} (target folder invalid/missing on disk)")
    else:
        print(f"Prefix reg   : [MISSING] OverlayPath not set in {user_reg}")

    if prefix_dir.is_dir():
        procs = list_prefix_processes(prefix_dir)
        print(f"Prefix procs : {len(procs)} running")
    return 0


def parse_args(argv: Optional[List[str]] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Fix Genshin Impact launch & Epic in-game payments in native Linux Epic Games Launcher v2."
    )
    parser.add_argument("--status", action="store_true", help="Inspect current installation and patch status only.")
    parser.add_argument("--uninstall", action="store_true", help="Revert Proton patch and remove OverlayPath from user.reg.")
    parser.add_argument(
        "--purge-overlay",
        action="store_true",
        help="With --uninstall, also delete downloaded EOS Overlay and Legendary under <eglv2-dir>/tools/.",
    )
    parser.add_argument("--eglv2-dir", help="Path to Epic Games Launcher v2 data directory.")
    parser.add_argument("--prefix", help="Path to Genshin Impact Wine prefix (the pfx/ folder).")
    parser.add_argument(
        "--proton",
        action="append",
        help="Path to a GE-Proton directory or its `proton` script (can be specified multiple times).",
    )
    parser.add_argument("--overlay-dir", help="Directory containing (or to install) Windows EOS Overlay.")
    parser.add_argument("--skip-overlay", action="store_true", help="Only apply/manage the Proton launch fix.")
    parser.add_argument("--skip-proton", action="store_true", help="Only apply/manage the EOS Overlay payment fix.")
    parser.add_argument("--reinstall-overlay", action="store_true", help="Force fresh EOS Overlay download/install.")
    parser.add_argument("--force", action="store_true", help="Re-apply Proton patch from backup cleanly.")
    parser.add_argument("--dry-run", action="store_true", help="Show what would be changed without modifying files.")
    return parser.parse_args(argv)


def main(argv: Optional[List[str]] = None) -> int:
    args = parse_args(argv)
    if sys.platform != "linux":
        err("This script is intended for Linux systems running Epic Games Launcher v2.")
        return 1

    eglv2_dir = detect_eglv2_dir(args.eglv2_dir)
    if eglv2_dir is None or (not eglv2_dir.is_dir() and not args.prefix and not args.proton):
        err(f"Epic Games Launcher v2 data directory not found ({eglv2_dir}).")
        err("Run EGLv2 at least once or pass --eglv2-dir /path/to/com.epicgames.eglv2.")
        return 1

    artifact_id, game_dir = detect_genshin_artifact_id(eglv2_dir)
    prefix_dir = (
        Path(args.prefix).expanduser().resolve()
        if args.prefix
        else (eglv2_dir / "compat" / "compatdata" / artifact_id / "pfx").resolve()
    )
    proton_scripts = detect_proton_scripts(eglv2_dir, args.proton)
    explicit_overlay = Path(args.overlay_dir).expanduser().resolve() if args.overlay_dir else None

    if args.status:
        return cmd_status(eglv2_dir, artifact_id, game_dir, prefix_dir, proton_scripts, explicit_overlay)

    if args.uninstall:
        info("Reverting Genshin Impact EGLv2 Linux fixes...")
        if not args.skip_proton:
            for pscript in proton_scripts:
                unpatch_proton_script(pscript, dry_run=args.dry_run)
        if not args.skip_overlay and prefix_dir.is_dir():
            ensure_prefix_quiescent(prefix_dir, proton_scripts, dry_run=args.dry_run)
            remove_user_reg_overlay_path(prefix_dir / "user.reg", dry_run=args.dry_run)
        if args.purge_overlay:
            for sub in ("eos_overlay", "legendary", "legendary_cfg"):
                target = eglv2_dir / "tools" / sub
                if target.exists():
                    if args.dry_run:
                        info(f"[dry-run] Would delete {target}")
                    else:
                        if target.is_dir():
                            shutil.rmtree(target)
                        else:
                            target.unlink()
                        ok(f"Deleted {target}")
        ok("Uninstall finished.")
        return 0

    # Apply mode
    if not args.skip_proton:
        if not proton_scripts:
            warn(f"No Proton runtime scripts found under {eglv2_dir / 'compat' / 'runtime'}.")
            warn("Launch or install Genshin Impact once in EGLv2 to download GE-Proton, then re-run this script.")
        else:
            for pscript in proton_scripts:
                patch_proton_script(pscript, force=args.force, dry_run=args.dry_run)

    if not args.skip_overlay:
        target_overlay = explicit_overlay if explicit_overlay else (eglv2_dir / "tools" / "eos_overlay").resolve()
        usable_overlay: Optional[Path] = None
        if not args.reinstall_overlay:
            usable_overlay = find_existing_overlay_dir(eglv2_dir, args.overlay_dir)
            if usable_overlay:
                info(f"Reusing existing Windows EOS Overlay: {usable_overlay}")

        if usable_overlay is None:
            usable_overlay = install_eos_overlay(eglv2_dir, target_overlay, dry_run=args.dry_run)

        user_reg = prefix_dir / "user.reg"
        if not user_reg.is_file():
            warn(f"Wine prefix does not exist yet: {prefix_dir}")
            warn("Launch Genshin Impact once in Epic Games Launcher v2 (so Proton creates pfx/), then re-run this script to finish payment setup.")
            return 0

        ensure_prefix_quiescent(prefix_dir, proton_scripts, dry_run=args.dry_run)
        set_user_reg_overlay_path(user_reg, usable_overlay, dry_run=args.dry_run)
        clear_stale_hyp_exception_count(prefix_dir, dry_run=args.dry_run)

    ok("All applicable fixes applied cleanly. You can now launch Genshin Impact from Epic Games Launcher v2.")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        print("\nInterrupted.", file=sys.stderr)
        sys.exit(130)
    except Exception as exc:
        err(str(exc))
        sys.exit(1)
