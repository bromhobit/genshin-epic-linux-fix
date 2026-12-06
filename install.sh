#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
RAW_URL="https://raw.githubusercontent.com/bromhobit/genshin-epic-linux-fix/main/fix_genshin_epic.py"

if ! command -v python3 >/dev/null 2>&1; then
    echo "Error: python3 is required." >&2
    exit 1
fi

if [[ -f "${SCRIPT_DIR}/fix_genshin_epic.py" ]]; then
    exec python3 "${SCRIPT_DIR}/fix_genshin_epic.py" "$@"
fi

if command -v curl >/dev/null 2>&1; then
    exec python3 - "$@" < <(curl -fsSL "$RAW_URL")
elif command -v wget >/dev/null 2>&1; then
    exec python3 - "$@" < <(wget -qO- "$RAW_URL")
else
    echo "Error: curl or wget is required to fetch fix_genshin_epic.py." >&2
    exit 1
fi
