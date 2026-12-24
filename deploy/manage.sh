#!/bin/bash
# Account jobs for you to run on the server:
#
#   sudo /opt/playscore/app/deploy/manage.sh test-email you@example.com
#   sudo /opt/playscore/app/deploy/manage.sh set-role you@example.com admin
set -euo pipefail

[ "$(id -u)" = 0 ] || { echo "Run this with sudo." >&2; exit 1; }
# Runs as the site's own user, with the same settings as the site.
exec systemd-run --quiet --pipe --wait --collect \
  -p User=playscore -p StateDirectory=playscore -p StateDirectoryMode=0700 -p UMask=0077 \
  -p WorkingDirectory=/opt/playscore/app -p EnvironmentFile=/etc/playscore.env \
  -p Environment=PYTHONDONTWRITEBYTECODE=1 \
  /opt/playscore/venv/bin/flask --app web.app accounts "$@"
