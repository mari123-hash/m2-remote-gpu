#!/bin/bash
# Double-click is unverified on hardware. If Gatekeeper blocks it,
# right-click > Open. Do not disable security.
set -o pipefail
finish() {
    echo "Log: $log"
    read -r -p "Press Enter to close" || true
    exit "$1"
}

cd "$(dirname "$0")" || exit 1
if [[ ! -f src/m2rg/server.py && ! -f tools/lan_triangle.py ]]; then
    cd .. || exit 1
fi
log="$PWD/m2rg-mac-log.txt"
if [[ -d "$HOME/Desktop" && -w "$HOME/Desktop" ]]; then
    log="$HOME/Desktop/m2rg-mac-log.txt"
fi
echo "========== M2 REMOTE GPU - MAC RECEIVER =========="
if [[ -f VERSION.txt ]]; then cat VERSION.txt; else echo "version unknown (dev tree)"; fi
date
for device in en0 en1 en2; do
    if ip=$(ipconfig getifaddr "$device" 2>/dev/null); then
        echo "Mac LAN IP ($device): $ip"
    fi
done
echo "Windows uses 192.168.1.10 by default. If different, put this Mac's LAN IP"
echo "on one line in m2rg-host.txt next to START-Windows.bat in the extracted Windows root."
if ! command -v python3 >/dev/null; then
    echo "Python 3 is required."
    finish 1
fi
if python3 -c 'import socket
with socket.socket() as s:
    s.settimeout(1)
    raise SystemExit(s.connect_ex(("127.0.0.1", 47610)) != 0)'; then
    echo "Port 47610 is in use. Stop the old receiver with Ctrl+C in its window first."
    finish 1
fi
echo "Preview: http://127.0.0.1:47611/  Leave this window open. Ctrl+C to stop."
trap 'echo "Receiver stopped."; finish 130' INT
export PYTHONUNBUFFERED=1
python3 tools/lan_triangle.py serve --renderer vulkan --width 1280 --height 1024 --window 2>&1 | tee "$log"
finish "$?"
