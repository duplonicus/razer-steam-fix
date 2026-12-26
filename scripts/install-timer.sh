#!/usr/bin/env bash
# WSL: rebuild Steam's old-style appinfo.vdf whenever Steam deletes or outdates it, so
# Razer's automatic scan (every 12 h) always finds your Steam games.
# Only runs while WSL is running. On plain Windows use install-task.ps1 instead.
#
#   scripts/install-timer.sh              install, or update after moving this folder
#   scripts/install-timer.sh --uninstall  remove it
set -euo pipefail
units="${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user"

if [ "${1:-}" = "--uninstall" ]; then
  systemctl --user disable --now razer-steam-fix.timer || true
  rm -f "${units:?}/razer-steam-fix.timer" "${units:?}/razer-steam-fix.service"
  systemctl --user daemon-reload
  echo "Removed. Delete appinfo.vdf from Steam's appcache folder to undo the rest."
  exit 0
fi

src="$(cd "$(dirname "$0")/../src" && pwd)"
python="$(command -v python3)"
# Found once here and written into the unit, so the timer never has to call Windows.
appcache="$("$python" "$src/winpaths.py" appcache)"

# systemd reads % and $ as its own; doubling them makes them plain text.
esc() { printf '%s' "$1" | sed -e 's/%/%%/g' -e 's/\$/$$/g'; }

mkdir -p "$units"
cat > "$units/razer-steam-fix.service" <<EOF
[Unit]
Description=Rebuild legacy Steam appinfo.vdf for Razer's game scanner

[Service]
Type=oneshot
ExecStart="$(esc "$python")" "$(esc "$src/steam_appinfo_legacy.py")" --if-needed "$(esc "$appcache")"
EOF
cat > "$units/razer-steam-fix.timer" <<EOF
[Unit]
Description=Check the legacy Steam appinfo.vdf every 2 minutes

[Timer]
OnBootSec=1min
OnUnitActiveSec=2min

[Install]
WantedBy=timers.target
EOF
systemctl --user daemon-reload
systemctl --user enable --now razer-steam-fix.timer
systemctl --user start razer-steam-fix.service  # stops here, loudly, if the script can't run
echo "Installed for $appcache"
echo "Check it with: systemctl --user status razer-steam-fix.timer razer-steam-fix.service"
