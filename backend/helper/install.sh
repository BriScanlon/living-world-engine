#!/bin/sh
# A Living World Engine helper machine on Linux (epic #137, #140): installs it as a systemd service.
#
#   curl -fsSL @ENGINE@/api/agents/install.sh | sudo sh -s -- --join CODE [--name NAME] [--workers N]
#
# The join code comes from the engine's Machines page. Run again (without --join) to update to the engine's code.
# Options: --engine URL (default @ENGINE@), --prefix DIR (/opt/lwe-helper), --no-deps (don't install Python or
# tippecanoe with the package manager), --no-service (no systemd service: prints how to run it), --battlemap (also
# render battle maps, #159: Blender, its textures and models, about 650 MB; the helper runs the battle-map worker on
# port 8095, or --battlemap-port N, and the engine adds it to the battle-map farm).
# Uninstall: curl -fsSL @ENGINE@/api/agents/uninstall.sh | sudo sh
set -eu

ENGINE="@ENGINE@"
PREFIX=/opt/lwe-helper
JOIN=""
NAME="$(hostname)"
WORKERS=""
SERVICE=1
DEPS=1
BATTLEMAP=0
BATTLEMAP_PORT=""
# Blender for battle maps: the version the worker is made for, checked against blender.org's published sha256
BLENDER_VERSION=4.2.5
BLENDER_SHA256=cd28ab8164d88237c0c45a188ef7e4974bcb8c651de15fcbc3635166e584e4b3
BLENDER_URL="https://download.blender.org/release/Blender4.2/blender-$BLENDER_VERSION-linux-x64.tar.xz"
while [ $# -gt 0 ]; do
  case "$1" in
    --join) JOIN="$2"; shift 2 ;;
    --name) NAME="$2"; shift 2 ;;
    --workers) WORKERS="$2"; shift 2 ;;
    --engine) ENGINE="$2"; shift 2 ;;
    --prefix) PREFIX="$2"; shift 2 ;;
    --no-service) SERVICE=0; shift ;;
    --no-deps) DEPS=0; shift ;;
    --battlemap) BATTLEMAP=1; shift ;;
    --battlemap-port) BATTLEMAP=1; BATTLEMAP_PORT="$2"; shift 2 ;;
    *) echo "Unknown option: $1" >&2; exit 2 ;;
  esac
done
say() { printf '\033[1m==> %s\033[0m\n' "$*"; }

[ "$(id -u)" -eq 0 ] || { echo "Run it as root (sudo sh)." >&2; exit 1; }
if [ -z "$JOIN" ] && [ ! -f "$PREFIX/helper.json" ]; then
  echo "Give a join code from the engine's Machines page: --join CODE" >&2; exit 1
fi

if [ "$DEPS" = 1 ]; then
  say "Python and tippecanoe"
  if command -v apt-get >/dev/null 2>&1; then
    export DEBIAN_FRONTEND=noninteractive
    apt-get update -qq
    apt-get install -y -qq python3 python3-venv curl ca-certificates >/dev/null
    apt-get install -y -qq tippecanoe >/dev/null 2>&1 || echo "   (no tippecanoe package here: the engine makes this machine's map tiles)"
  elif command -v dnf >/dev/null 2>&1; then
    dnf install -y -q python3 curl >/dev/null || true
  fi
fi
PY=""
for p in python3.13 python3.12 python3.11 python3; do
  if command -v "$p" >/dev/null 2>&1 && "$p" -c 'import sys, venv; sys.exit(sys.version_info < (3, 11))' 2>/dev/null; then
    PY=$(command -v "$p"); break
  fi
done
[ -n "$PY" ] || { echo "Needs Python 3.11 or newer, with venv." >&2; exit 1; }

say "The helper's user and folder ($PREFIX)"
id lwe-helper >/dev/null 2>&1 || useradd --system --home-dir "$PREFIX" --shell /usr/sbin/nologin lwe-helper
mkdir -p "$PREFIX"

say "The engine's code, from $ENGINE"
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
curl -fsSL "$ENGINE/api/agents/package.tar.gz" -o "$tmp/app.tar.gz"
rm -rf "$PREFIX/app.new"
mkdir -p "$PREFIX/app.new"
tar -xzf "$tmp/app.tar.gz" -C "$PREFIX/app.new"

say "Python packages (a minute or two the first time)"
[ -x "$PREFIX/venv/bin/python" ] || "$PY" -m venv "$PREFIX/venv"
"$PREFIX/venv/bin/python" -m pip install -q --disable-pip-version-check --upgrade pip
"$PREFIX/venv/bin/python" -m pip install -q --disable-pip-version-check -r "$PREFIX/app.new/requirements-helper.txt"
if [ "$BATTLEMAP" = 1 ]; then
  say "Battle maps: Blender $BLENDER_VERSION and what it needs"
  if [ "$DEPS" = 1 ] && command -v apt-get >/dev/null 2>&1; then
    apt-get install -y -qq xz-utils libxi6 libxxf86vm1 libxfixes3 libxrender1 libxkbcommon0 libsm6 libice6       libgl1 libegl1 >/dev/null
  fi
  if [ "$(cat "$PREFIX/blender/.version" 2>/dev/null)" != "$BLENDER_VERSION" ]; then
    curl -fsSL "$BLENDER_URL" -o "$tmp/blender.tar.xz"
    echo "$BLENDER_SHA256  $tmp/blender.tar.xz" | sha256sum -c - >/dev/null       || { echo "Blender's download doesn't match its checksum." >&2; exit 1; }
    rm -rf "$PREFIX/blender"
    mkdir -p "$PREFIX/blender"
    tar -xJf "$tmp/blender.tar.xz" --strip-components=1 -C "$PREFIX/blender"
    rm -f "$tmp/blender.tar.xz"
    echo "$BLENDER_VERSION" > "$PREFIX/blender/.version"
  fi
  "$PREFIX/venv/bin/python" -m pip install -q --disable-pip-version-check -r "$PREFIX/app.new/battlemap/requirements.txt"
  say "Battle maps: textures and models from Poly Haven (CC0, about 260 MB the first time)"
  BATTLEMAP_ASSETS="$PREFIX/battlemap-assets" "$PREFIX/venv/bin/python" "$PREFIX/app.new/battlemap/scripts/fetch_assets.py" >/dev/null
  mkdir -p "$PREFIX/battlemap-work"
fi
rm -rf "$PREFIX/app"
mv "$PREFIX/app.new" "$PREFIX/app"
chown -R lwe-helper: "$PREFIX"

as_helper() {
  if command -v runuser >/dev/null 2>&1; then runuser -u lwe-helper -- "$@"; else su -s /bin/sh lwe-helper -c "$*"; fi
}
if [ -n "$JOIN" ]; then
  say "Joining as $NAME"
  (cd "$PREFIX/app" && as_helper env LWE_HELPER_CONFIG="$PREFIX/helper.json" \
    "$PREFIX/venv/bin/python" -m helper --engine "$ENGINE" --join "$JOIN" --name "$NAME" --join-only)
fi

if [ "$BATTLEMAP" = 1 ]; then
  say "Battle maps: the worker's settings (its own key)"
  as_helper env LWE_HELPER_CONFIG="$PREFIX/helper.json" PREFIX="$PREFIX" PORT="$BATTLEMAP_PORT"     "$PREFIX/venv/bin/python" -c '
import json, os, secrets
p = os.environ["LWE_HELPER_CONFIG"]; pre = os.environ["PREFIX"]
c = json.load(open(p))
c.update(battlemap_blender=pre + "/blender/blender", battlemap_assets=pre + "/battlemap-assets",
         battlemap_work=pre + "/battlemap-work", battlemap_key=c.get("battlemap_key") or secrets.token_urlsafe(24))
if os.environ.get("PORT"):
    c["battlemap_port"] = int(os.environ["PORT"])
open(p, "w").write(json.dumps(c, indent=1))'
fi

# helper.launch runs the helper and updates it to the engine's code when that changes (#144)
RUN="$PREFIX/venv/bin/python -m helper.launch${WORKERS:+ --workers $WORKERS}"
if [ "$SERVICE" = 1 ] && command -v systemctl >/dev/null 2>&1 && [ -d /run/systemd/system ]; then
  say "The lwe-helper service"
  cat > /etc/systemd/system/lwe-helper.service <<EOF
[Unit]
Description=Living World Engine helper machine
After=network-online.target
Wants=network-online.target

[Service]
User=lwe-helper
WorkingDirectory=$PREFIX/app
Environment=LWE_HELPER_CONFIG=$PREFIX/helper.json
ExecStart=$RUN
Nice=10
IOSchedulingClass=idle
Restart=always
RestartSec=15

[Install]
WantedBy=multi-user.target
EOF
  systemctl daemon-reload
  systemctl enable -q lwe-helper
  systemctl restart lwe-helper
  say "Done: helping $ENGINE (journalctl -u lwe-helper -f to watch)"
else
  say "Installed. Start it with:"
  echo "   cd $PREFIX/app && sudo -u lwe-helper env LWE_HELPER_CONFIG=$PREFIX/helper.json $RUN"
fi
