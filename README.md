[Русская версия](README.ru.md)

# genshin-epic-linux-fix

A standalone, zero-dependency Python 3 fix for **Genshin Impact** running through the native Linux **Epic Games Launcher v2 (EGLv2)** (`AppImage` / desktop build).

It solves both major issues preventing Genshin Impact from working end-to-end under EGLv2 on Linux (including Arch/CachyOS, SteamOS, Fedora, Ubuntu, etc.):

1. **Game launch failure (`HoYoKProtect.sys` `c0000355` / `initDriver Failed: Error [4,643,0]`) & launcher deadlocks**
   - On Wine/Proton, Genshin's anti-cheat driver (`HoYoKProtect.sys`) expects Proton's `steam.exe` process to be alive when `GenshinImpact.exe` starts.
   - EGLv2 launches HoYoPlay (`launcher_epic.exe`), which spawns `HYSafeMode.exe` → `HYP.exe` and exits within ~3 seconds. Proton tears down `steam.exe` as soon as `launcher_epic.exe` returns — so clicking **Play** in HoYoPlay later fails driver initialization.
   - Additionally, if `HYP.exe` ever crashes during startup leaving an orphaned `HYPHelper` child process, subsequent EGLv2 launches block indefinitely inside `proton waitforexitandrun` (`wineserver -w`).
   - **Fix**: Patches EGLv2's `GE-Proton` `proton` script (only activating for `launcher_epic.exe`) to hold `steam.exe` alive cleanly via `wscript.exe` for the lifetime of `HYP.exe` / `GenshinImpact.exe`, ensures `WINE_DISABLE_VULKAN_OPWR=1`, excludes `HYPHelper` from keepalive tracking, and automatically reaps orphaned-only wedged `wineserver` instances.

2. **In-game Epic payment failure (`EOS_NotConfigured` / `Epic Checkout Error: 14`)**
   - Native Linux EGLv2 does not currently install or register the Windows **Epic Online Services (EOS) Overlay** inside Proton prefixes.
   - Without `EOSOVH-Win64-Shipping.dll`, Genshin logs in to Epic and shows local store prices, but clicking any purchase fails with `EOS_NotConfigured`.
   - **Fix**: Reuses an existing Windows EOS Overlay installation (if present, e.g., from Heroic) or downloads the official Windows EOS Overlay (~247 MB) using standalone [Legendary](https://github.com/Heroic-Games-Launcher/legendary) **without requiring an Epic login**, and registers `HKCU\Software\Epic Games\EOS\OverlayPath` in the game's `user.reg`.

---

## Requirements

- Linux with **Epic Games Launcher v2** installed and **Genshin Impact** downloaded (or launch attempted at least once so EGLv2 downloads GE-Proton and creates the Wine prefix).
- **Python 3.8+** (standard library only; no `pip` packages needed).
- `curl` or `wget` for one-line execution (optional if cloning the repo).

> **Important:** Close Genshin Impact and HoYoPlay completely before running the script.

---

## Quick Start

Run directly with a single command:

```bash
curl -fsSL https://raw.githubusercontent.com/bromhobit/genshin-epic-linux-fix/main/fix_genshin_epic.py | python3 -
```

Or clone and run locally:

```bash
git clone https://github.com/bromhobit/genshin-epic-linux-fix.git
cd genshin-epic-linux-fix
./fix_genshin_epic.py
```

Check current status without modifying anything:

```bash
python3 fix_genshin_epic.py --status
```

---

## CLI Options

| Flag | Description |
| --- | --- |
| `--status` | Show detected EGLv2 paths, Proton patch state, EOS Overlay state, and running prefix processes. |
| `--dry-run` | Print planned actions and validate Python syntax without writing any files. |
| `--uninstall` | Restore original `proton` from backup and remove `OverlayPath` from `user.reg`. |
| `--purge-overlay` | Combine with `--uninstall` to also delete downloaded overlay & Legendary files under `<eglv2-dir>/tools/`. |
| `--eglv2-dir PATH` | Custom `com.epicgames.eglv2` data directory (auto-detected by default). |
| `--prefix PATH` | Custom Genshin Wine prefix path (`.../pfx`). |
| `--proton PATH` | Target a specific GE-Proton directory or `proton` file (repeatable). |
| `--overlay-dir PATH` | Custom Windows EOS Overlay directory. |
| `--skip-proton` | Only install/enable EOS Overlay (payments). |
| `--skip-overlay` | Only patch Proton (game launch & deadlock recovery). |
| `--reinstall-overlay` | Force re-downloading Windows EOS Overlay. |
| `--force` | Re-apply the Proton patch cleanly from its backup. |

---

## Good to Know

- **If EGLv2 updates or downloads a new GE-Proton version**, just re-run the script so the new `proton` script gets patched too.
- **Backups are created automatically** (`proton.bak-before-genshin-epic-fix`, `user.reg.bak-before-genshin-epic-fix`), and the patched `proton` file is syntax-verified with `py_compile` before replacing the original atomically.
- **Payment card security**: No card numbers or CVVs are stored locally on disk by EOS Overlay; checkout renders Epic's official HTTPS payment page in the overlay browser.

---

## Disclaimer

This tool is an independent community workaround and is not affiliated with HoYoverse / Cognosphere, Epic Games, or GloriousEggroll. Provided under the [MIT License](LICENSE).
