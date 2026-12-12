#!/bin/sh
# Removes a Living World Engine helper machine installed by install.sh (service, user, /opt/lwe-helper).
#   curl -fsSL @ENGINE@/api/agents/uninstall.sh | sudo sh
# Remove it from the engine's Machines page too.
set -eu
PREFIX="${1:-/opt/lwe-helper}"
[ "$(id -u)" -eq 0 ] || { echo "Run it as root (sudo sh)." >&2; exit 1; }
if command -v systemctl >/dev/null 2>&1 && [ -f /etc/systemd/system/lwe-helper.service ]; then
  systemctl disable -q --now lwe-helper || true
  rm -f /etc/systemd/system/lwe-helper.service
  systemctl daemon-reload
fi
rm -rf "$PREFIX"
id lwe-helper >/dev/null 2>&1 && userdel lwe-helper || true
echo "Removed. Remove this machine from the engine's Machines page as well."
