#!/bin/bash
# Sets up a fresh Ubuntu 24.04 server for the site. Safe to run again, for
# example to change the address:
#
#   curl -fsSL https://raw.githubusercontent.com/whyelias/nfl-play-scorer/master/deploy/setup.sh | sudo bash -s -- <address>
#
# <address> is the server's name, such as playscores.eastus.cloudapp.azure.com.
# HTTPS is set up for it automatically.
set -euo pipefail

REPO=https://github.com/whyelias/nfl-play-scorer.git
ROOT=/opt/playscore

main() {
  local address=${1:-}
  if ! [[ $address =~ ^[a-z0-9-]+(\.[a-z0-9-]+)+$ ]] || [[ $address =~ ^[0-9.]+$ ]]; then
    echo "Give the server's DNS name in lowercase, not its IP address or a URL." >&2
    echo "Example: ... | sudo bash -s -- playscores.eastus.cloudapp.azure.com" >&2
    exit 1
  fi
  [ "$(id -u)" = 0 ] || { echo "Run this with sudo." >&2; exit 1; }
  export DEBIAN_FRONTEND=noninteractive

  echo "== Swap space (the server has 1 GiB of memory)"
  if [ -z "$(swapon --show)" ]; then
    fallocate -l 1G /swapfile && chmod 600 /swapfile && mkswap -q /swapfile && swapon /swapfile
    grep -q '^/swapfile' /etc/fstab || echo '/swapfile none swap sw 0 0' >> /etc/fstab
  fi

  echo "== Packages"
  apt-get update -q
  apt-get install -qy git curl python3-venv gnupg debian-keyring debian-archive-keyring apt-transport-https
  curl -1sLf https://dl.cloudsmith.io/public/caddy/stable/gpg.key |
    gpg --dearmor --yes -o /usr/share/keyrings/caddy-stable-archive-keyring.gpg
  curl -1sLf https://dl.cloudsmith.io/public/caddy/stable/debian.deb.txt > /etc/apt/sources.list.d/caddy-stable.list
  chmod o+r /usr/share/keyrings/caddy-stable-archive-keyring.gpg /etc/apt/sources.list.d/caddy-stable.list
  apt-get update -q
  apt-get install -qy caddy

  echo "== The site"
  id playscore &>/dev/null || useradd --system --no-create-home --shell /usr/sbin/nologin playscore
  mkdir -p "$ROOT/data"
  [ -d "$ROOT/app/.git" ] || git clone -q --depth 1 --branch master "$REPO" "$ROOT/app"
  [ -x "$ROOT/venv/bin/pip" ] || python3 -m venv "$ROOT/venv"
  "$ROOT/venv/bin/pip" install -q --disable-pip-version-check -r "$ROOT/app/web/requirements.txt"
  cp "$ROOT"/app/deploy/playscore{,-update}.service "$ROOT/app/deploy/playscore-update.timer" /etc/systemd/system/
  systemctl daemon-reload
  systemctl enable -q playscore playscore-update.timer
  systemctl restart playscore
  systemctl start playscore-update.service   # fetch the scores now
  systemctl start playscore-update.timer

  echo "== Web server for $address"
  sed "s/SITE_ADDRESS/$address/" "$ROOT/app/deploy/Caddyfile" > /etc/caddy/Caddyfile
  systemctl enable -q caddy
  systemctl restart caddy

  curl -fsS --retry 10 --retry-delay 1 --retry-all-errors -o /dev/null http://127.0.0.1:8000/healthz
  echo
  echo "Done. Open https://$address (the certificate can take a minute the first time)."
  echo "If it doesn't load, check that ports 80 and 443 are open in Azure, then: sudo journalctl -u caddy -n 30"
}
main "$@"
