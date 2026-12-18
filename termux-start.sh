#!/data/data/com.termux/files/usr/bin/bash
# Enter Debian proot and start StackDeck from the repository directory.
set -euo pipefail
DISTRO="${STACKDECK_DISTRO:-debian}"
REPO_DIR="${STACKDECK_REPO_DIR:-$HOME/StackDeck}"
proot-distro login "$DISTRO" -- bash -lc "cd '$REPO_DIR' && python3 stackdeck.py"
